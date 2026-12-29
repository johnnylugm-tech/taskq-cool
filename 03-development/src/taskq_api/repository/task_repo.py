"""Task queries and keyset pagination. [FR-01]

Citations: 01-requirements/SRS.md#L106-L118; 02-architecture/SAD.md#L256-L260
"""

from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, or_, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from taskq_api.errors import ConflictError, NotReadyError
from taskq_api.models.domain import LEASE_SECONDS, Task, TaskStatus
from taskq_api.repository.lease_repo import database_now
from taskq_api.repository.orm import TaskResultRow, TaskRow, TaskTagRow


def _to_domain(row: TaskRow) -> Task:
    return Task(
        id=row.id,
        name=row.name,
        command=row.command,
        status=TaskStatus(row.status),
        created_at=row.created_at,
    )


def _to_row(task: Task) -> TaskRow:
    return TaskRow(
        id=task.id,
        name=task.name,
        command=task.command,
        status=task.status.value,
        created_at=task.created_at,
    )


class TaskRepository:
    """Task persistence bound to one session. [FR-01]

    Citations: 02-architecture/SAD.md#L133
    """

    def __init__(self, session: Session) -> None:
        """Bind to the unit of work's session. [FR-01]

        Citations: 02-architecture/SAD.md#L166
        """
        self._session = session

    def add(self, task: Task) -> None:
        """Insert a task; a duplicate name is a conflict. [FR-01]

        Citations: 01-requirements/SRS.md#L115; 02-architecture/SAD.md#L276
        """
        self._session.add(_to_row(task))
        try:
            self._session.flush()
        except IntegrityError as exc:
            raise ConflictError from exc

    def get(self, task_id: str) -> Task | None:
        """Fetch one task. [FR-01]

        Citations: 01-requirements/SRS.md#L108
        """
        row = self._session.get(TaskRow, task_id)
        return None if row is None else _to_domain(row)

    def list_after(
        self,
        status: TaskStatus | None,
        after: tuple[datetime, str] | None,
        limit: int,
    ) -> list[Task]:
        """Return up to ``limit`` tasks after a ``(created_at, id)`` key. [FR-01]

        Citations: 01-requirements/SRS.md#L109; 01-requirements/SRS.md#L117
        """
        statement = select(TaskRow).order_by(TaskRow.created_at, TaskRow.id)
        if status is not None:
            statement = statement.where(TaskRow.status == status.value)
        if after is not None:
            statement = statement.where(tuple_(TaskRow.created_at, TaskRow.id) > after)
        rows = self._session.scalars(statement.limit(limit))
        return [_to_domain(row) for row in rows]

    def delete(self, task_id: str) -> bool:
        """Remove a task with its results and tag links. [FR-01]

        The task row is locked first. Returns False for an unknown id.

        Citations: 01-requirements/SRS.md#L110; 02-architecture/SAD.md#L243
        """
        locked = select(TaskRow.id).where(TaskRow.id == task_id).with_for_update()
        if self._session.scalar(locked) is None:
            return False
        # Dependents go first so their foreign keys never dangle.
        for dependent in (TaskResultRow, TaskTagRow):
            self._session.execute(delete(dependent).where(dependent.task_id == task_id))
        self._session.execute(delete(TaskRow).where(TaskRow.id == task_id))
        return True

    def reserve(self, task_id: str, run_id: str) -> bool:
        """Mark an idle task as queued for ``run_id``. [FR-02]

        One conditional update, so concurrent requests cannot both win. A
        reservation whose lease ran out no longer holds the task.

        Citations: 02-architecture/SAD.md#L239
        """
        return self._transition(
            task_id,
            or_(
                TaskRow.active_run_id.is_(None),
                TaskRow.lease_until < database_now(self._session),
            ),
            status=TaskStatus.PENDING.value,
            active_run_id=run_id,
            lease_until=database_now(self._session) + LEASE_SECONDS,
        )

    def claim(self, task_id: str, run_id: str) -> str | None:
        """Move a reserved task to running and return its command. [FR-02]

        Returns None when the reservation no longer holds.

        Citations: SPEC.md#L97; 02-architecture/SAD.md#L240
        """
        claimed = self._transition(
            task_id,
            TaskRow.active_run_id == run_id,
            TaskRow.status == TaskStatus.PENDING.value,
            status=TaskStatus.RUNNING.value,
            lease_until=database_now(self._session) + LEASE_SECONDS,
        )
        return self._session.get_one(TaskRow, task_id).command if claimed else None

    def finish(self, task_id: str, run_id: str, status: TaskStatus) -> bool:
        """Set the final status and release the reservation. [FR-02]

        Citations: SPEC.md#L97; 02-architecture/SAD.md#L240
        """
        return self._transition(
            task_id,
            TaskRow.active_run_id == run_id,
            status=status.value,
            active_run_id=None,
            lease_until=None,
        )

    def release(self, task_id: str, run_id: str) -> None:
        """Interrupt a run whose reservation may exist. [FR-02] [FR-08]

        The reservation may still be committing, which an update alone
        would not see, so the row is locked first. It is not waited for: a
        writer whose connection broke can keep it for hours. Raises
        ``NotReadyError`` then, to be tried again.

        Citations: 02-architecture/SAD.md#L239; 02-architecture/SAD.md#L250
        """
        row = select(TaskRow.id).where(TaskRow.id == task_id)
        if self._session.scalar(row.with_for_update(skip_locked=True)) is not None:
            self.finish(task_id, run_id, TaskStatus.INTERRUPTED)
        elif self._session.scalar(row) is not None:
            raise NotReadyError

    def _transition(self, task_id: str, *conditions, **values) -> bool:
        statement = update(TaskRow).where(TaskRow.id == task_id, *conditions)
        result = self._session.execute(statement.values(**values))
        # An UPDATE yields a cursor result, which the signature does not say.
        return cast("CursorResult[Any]", result).rowcount == 1

    def count_by_status(self) -> dict[str, int]:
        """Count tasks per stored status; absent statuses are omitted. [FR-09]

        Citations: SPEC.md#L158
        """
        statement = select(TaskRow.status, func.count()).group_by(TaskRow.status)
        return {status: count for status, count in self._session.execute(statement)}

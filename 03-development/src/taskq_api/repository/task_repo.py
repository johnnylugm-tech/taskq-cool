"""Task queries and keyset pagination. [FR-01]

Citations: 01-requirements/SRS.md#L106-L118; 02-architecture/SAD.md#L241-L244
"""

from datetime import datetime

from sqlalchemy import delete, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from taskq_api.errors import ConflictError
from taskq_api.models.domain import Task, TaskStatus
from taskq_api.repository.orm import TaskResultRow, TaskRow, TaskTagRow


def _to_domain(row: TaskRow) -> Task:
    return Task(
        id=row.id,
        name=row.name,
        command=row.command,
        status=TaskStatus(row.status),
        created_at=row.created_at,
    )


class TaskRepository:
    """Task persistence bound to one session. [FR-01]

    Citations: 02-architecture/SAD.md#L123
    """

    def __init__(self, session: Session) -> None:
        """Bind to the unit of work's session. [FR-01]

        Citations: 02-architecture/SAD.md#L154
        """
        self._session = session

    def add(self, task: Task) -> None:
        """Insert a task; a duplicate name is a conflict. [FR-01]

        Citations: 01-requirements/SRS.md#L115; 02-architecture/SAD.md#L260
        """
        self._session.add(
            TaskRow(
                id=task.id,
                name=task.name,
                command=task.command,
                status=task.status.value,
                created_at=task.created_at,
            )
        )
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
            statement = statement.where(
                tuple_(TaskRow.created_at, TaskRow.id) > after
            )
        rows = self._session.scalars(statement.limit(limit))
        return [_to_domain(row) for row in rows]

    def delete(self, task_id: str) -> bool:
        """Remove a task with its results and tag links. [FR-01]

        The task row is locked first. Returns False for an unknown id.

        Citations: 01-requirements/SRS.md#L110; 02-architecture/SAD.md#L228
        """
        locked = select(TaskRow.id).where(TaskRow.id == task_id).with_for_update()
        if self._session.scalar(locked) is None:
            return False
        self._session.execute(
            delete(TaskResultRow).where(TaskResultRow.task_id == task_id)
        )
        self._session.execute(delete(TaskTagRow).where(TaskTagRow.task_id == task_id))
        self._session.execute(delete(TaskRow).where(TaskRow.id == task_id))
        return True

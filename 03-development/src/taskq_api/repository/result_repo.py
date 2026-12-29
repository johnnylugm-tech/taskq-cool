"""Run result persistence. [FR-02]

Citations: SPEC.md#L98-L99; 02-architecture/SAD.md#L135
"""

# pragma: no error-handling - database errors surface at RequestSession.transaction

from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from taskq_api.models.domain import Run
from taskq_api.repository.orm import TaskResultRow


def _to_domain(row: TaskResultRow) -> Run:
    return Run(
        id=row.id,
        task_id=row.task_id,
        exit_code=row.exit_code,
        stdout_tail=row.stdout_tail,
        stderr_tail=row.stderr_tail,
        duration_ms=row.duration_ms,
        finished_at=row.finished_at,
    )


class ResultRepository:
    """``task_results`` access bound to one session. [FR-02]

    Citations: 02-architecture/SAD.md#L135
    """

    def __init__(self, session: Session) -> None:
        """Bind to the unit of work's session. [FR-02]

        Citations: 02-architecture/SAD.md#L166
        """
        self._session = session

    def add(self, run: Run) -> None:
        """Insert one finished run. [FR-02]

        Citations: SPEC.md#L98
        """
        self._session.add(TaskResultRow(**asdict(run)))

    def history(self, task_id: str) -> list[Run]:
        """Return the task's runs, newest first. [FR-02]

        Citations: SPEC.md#L99
        """
        statement = (
            select(TaskResultRow)
            .where(TaskResultRow.task_id == task_id)
            .order_by(TaskResultRow.finished_at.desc(), TaskResultRow.id)
        )
        return [_to_domain(row) for row in self._session.scalars(statement)]

    def durations(self) -> list[int]:
        """Return every run's duration in milliseconds, ascending. [FR-09]

        Citations: SPEC.md#L158
        """
        statement = select(TaskResultRow.duration_ms).order_by(
            TaskResultRow.duration_ms
        )
        return list(self._session.scalars(statement))

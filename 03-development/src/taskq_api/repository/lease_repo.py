"""Renewal of task reservations. [FR-08]

Citations: SPEC.md#L97
"""

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from taskq_api.models.domain import LEASE_SECONDS
from taskq_api.repository.orm import TaskRow


def database_now(session: Session):
    """The database's clock in epoch seconds, shared by every server. [FR-02]

    Citations: SPEC.md#L97
    """
    if session.get_bind().dialect.name == "sqlite":
        return (func.julianday("now") - 2440587.5) * 86400.0
    return func.extract("epoch", func.clock_timestamp())


class LeaseRepository:
    """Leases of the reservations one server holds. [FR-08]

    Citations: SPEC.md#L97
    """

    def __init__(self, session: Session) -> None:
        """Work in ``session``. [FR-08]

        Citations: SPEC.md#L97
        """
        self._session = session

    def renew(self, held: dict[str, str]) -> dict[str, bool | None]:
        """Extend the leases of ``held`` (run id -> task id) at once. [FR-08]

        Never waits for a locked row. True: extended, or the task was deleted
        and nobody can take it over. False: another run holds it. None: the
        row is locked, ask again.

        Citations: SPEC.md#L97
        """
        mine = TaskRow.active_run_id.in_(list(held))
        unlocked = select(TaskRow.id).where(TaskRow.id.in_(held.values()), mine)
        renewed = self._session.scalars(
            update(TaskRow)
            .where(TaskRow.id.in_(unlocked.with_for_update(skip_locked=True)), mine)
            .values(lease_until=database_now(self._session) + LEASE_SECONDS)
            .returning(TaskRow.active_run_id)
            .execution_options(synchronize_session=False)
        )
        answers: dict[str, bool | None] = dict.fromkeys(map(str, renewed), True)
        rest = {run: task for run, task in held.items() if run not in answers}
        if rest:
            answers.update(self._who_holds(rest))
        return answers

    def _who_holds(self, runs: dict[str, str]) -> dict[str, bool | None]:
        """Answers of ``renew`` for runs it could not extend."""
        rows = self._session.execute(
            select(TaskRow.id, TaskRow.active_run_id).where(
                TaskRow.id.in_(runs.values())
            )
        )
        holders = {task: holder for task, holder in rows}
        return {
            run: True
            if task not in holders
            else None
            if holders[task] == run
            else False
            for run, task in runs.items()
        }

"""Accept a run and list run history. [FR-02]

Citations: SPEC.md#L95-L99; 02-architecture/SAD.md#L114; 02-architecture/SAD.md#L226
"""

import asyncio
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager

from taskq_api.errors import ConflictError, NotReadyError
from taskq_api.models.domain import Run, TaskStatus
from taskq_api.repository.session import UnitOfWork
from taskq_api.service.executor import Executor
from taskq_api.service.tasks import get_task


# Opens one transaction on the caller's session.
Transaction = Callable[[], AbstractContextManager[UnitOfWork]]


class _UnconfirmedError(NotReadyError):
    """The commit of a reservation failed; it may have been written all the same."""


def _reserve(transaction: Transaction, task_id: str, run_id: str) -> None:
    committing = False
    try:
        with transaction() as uow:
            if not uow.tasks.reserve(task_id, run_id):
                get_task(uow, task_id)  # an unknown id is not-found, not a conflict
                raise ConflictError
            committing = True
    except NotReadyError as exc:
        if committing:
            raise _UnconfirmedError from exc
        raise


def _interrupt(transaction: Transaction, task_id: str, run_id: str) -> None:
    with transaction() as uow:
        uow.tasks.finish(task_id, run_id, TaskStatus.INTERRUPTED)


def _free(transaction: Transaction, task_id: str, run_id: str) -> None:
    with transaction() as uow:
        uow.tasks.release(task_id, run_id)


async def run_task(transaction: Transaction, executor: Executor, task_id: str) -> str:
    """Reserve the task, commit, then queue it; return the run id. [FR-02] [FR-08]

    A run refused during drain is marked ``interrupted`` before the error. A
    reservation whose commit was not confirmed is released, not run.

    Citations: SPEC.md#L95; SPEC.md#L147; 02-architecture/SAD.md#L226;
    02-architecture/SAD.md#L235
    """
    run_id = str(uuid.uuid4())
    try:
        await asyncio.to_thread(_reserve, transaction, task_id, run_id)
    except _UnconfirmedError:
        try:
            executor.release(task_id, run_id)
        except NotReadyError:
            await asyncio.to_thread(_free, transaction, task_id, run_id)
        raise
    try:
        executor.submit(task_id, run_id)
    except NotReadyError:
        await asyncio.to_thread(_interrupt, transaction, task_id, run_id)
        raise
    return run_id


def list_runs(transaction: Transaction, task_id: str) -> list[Run]:
    """Return a task's runs, newest first, or raise not-found. [FR-02]

    Citations: SPEC.md#L99
    """
    with transaction() as uow:
        get_task(uow, task_id)
        return uow.results.history(task_id)

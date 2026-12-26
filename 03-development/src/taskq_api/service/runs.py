"""Accept a run and list run history. [FR-02]

Citations: SPEC.md#L95-L99; 02-architecture/SAD.md#L114; 02-architecture/SAD.md#L226
"""

import asyncio
import uuid

from taskq_api.errors import ConflictError, NotFoundError
from taskq_api.models.domain import Run
from taskq_api.repository.session import SessionFactory, session_scope
from taskq_api.service.executor import Executor


def _reserve(factory: SessionFactory, task_id: str, run_id: str) -> None:
    with session_scope(factory) as uow:
        if uow.tasks.reserve(task_id, run_id):
            return
        if uow.tasks.get(task_id) is None:
            raise NotFoundError
        raise ConflictError


async def run_task(factory: SessionFactory, executor: Executor, task_id: str) -> str:
    """Reserve the task, commit, then queue it; return the run id. [FR-02]

    Citations: SPEC.md#L95; 02-architecture/SAD.md#L226
    """
    run_id = str(uuid.uuid4())
    await asyncio.to_thread(_reserve, factory, task_id, run_id)
    executor.submit(task_id, run_id)
    return run_id


def list_runs(factory: SessionFactory, task_id: str) -> list[Run]:
    """Return a task's runs, newest first, or raise not-found. [FR-02]

    Citations: SPEC.md#L99
    """
    with session_scope(factory) as uow:
        if uow.tasks.get(task_id) is None:
            raise NotFoundError
        return uow.results.history(task_id)

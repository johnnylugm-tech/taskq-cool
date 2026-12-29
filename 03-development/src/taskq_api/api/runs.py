"""Task execution routes. [FR-02]

Citations: SPEC.md#L95-L99; 02-architecture/SAD.md#L115
"""

# pragma: no error-handling - errors propagate to the handlers in api/problems.py

import asyncio

from fastapi import APIRouter, Request

from taskq_api.api.deps import CurrentSession, requires
from taskq_api.api.schemas import RunAccepted, RunList, TaskId
from taskq_api.models.domain import Scope
from taskq_api.service import runs as service

router = APIRouter(prefix="/v1/tasks", tags=["runs"])


@router.post(
    "/{task_id}/run",
    status_code=202,
    response_model=RunAccepted,
    summary="Run a task",
    description="Queue the task's command. Requires the write scope.",
    dependencies=[requires(Scope.WRITE)],
)
async def run_task(task_id: TaskId, request: Request, session: CurrentSession):
    """Accept a run. [FR-02]

    Citations: SPEC.md#L95
    """
    executor = request.app.state.executor
    run_id = await service.run_task(session.transaction, executor, task_id)
    return RunAccepted(run_id=run_id)


@router.get(
    "/{task_id}/runs",
    response_model=RunList,
    summary="List runs",
    description="Run history, newest first. Requires the read scope.",
    dependencies=[requires(Scope.READ)],
)
async def list_runs(task_id: TaskId, session: CurrentSession):
    """List a task's runs. [FR-02]

    Citations: SPEC.md#L99
    """
    return {
        "items": await asyncio.to_thread(
            service.list_runs, session.transaction, task_id
        )
    }

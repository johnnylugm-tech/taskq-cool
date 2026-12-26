"""Task execution routes. [FR-02]

Citations: SPEC.md#L95-L99; 02-architecture/SAD.md#L110
"""

import asyncio

from fastapi import APIRouter, Request, Security

from taskq_api.api.deps import authorize
from taskq_api.api.schemas import RunAccepted, RunList
from taskq_api.service import runs as service

router = APIRouter(prefix="/v1/tasks", tags=["runs"])


@router.post(
    "/{task_id}/run",
    status_code=202,
    response_model=RunAccepted,
    summary="Run a task",
    description="Queue the task's command. Requires the write scope.",
    dependencies=[Security(authorize, scopes=["write"])],
)
async def run_task(task_id: str, request: Request):
    """Accept a run. [FR-02]

    Citations: SPEC.md#L95
    """
    state = request.app.state
    run_id = await service.run_task(state.session_factory, state.executor, task_id)
    return RunAccepted(run_id=run_id)


@router.get(
    "/{task_id}/runs",
    response_model=RunList,
    summary="List runs",
    description="Run history, newest first. Requires the read scope.",
    dependencies=[Security(authorize, scopes=["read"])],
)
async def list_runs(task_id: str, request: Request):
    """List a task's runs. [FR-02]

    Citations: SPEC.md#L99
    """
    factory = request.app.state.session_factory
    return {"items": await asyncio.to_thread(service.list_runs, factory, task_id)}

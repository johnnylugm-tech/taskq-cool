"""Task CRUD routes. [FR-01]

Citations: 01-requirements/SRS.md#L106-L118; 02-architecture/SAD.md#L164-L169
"""

# pragma: no error-handling - errors propagate to the handlers in api/problems.py

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from taskq_api.api.deps import get_uow, requires
from taskq_api.api.schemas import TaskCreate, TaskId, TaskOut, TaskPage
from taskq_api.models.domain import Scope, TaskStatus
from taskq_api.repository.session import UnitOfWork
from taskq_api.service import tasks as service

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
MAX_CURSOR_LENGTH = 512

router = APIRouter(prefix="/v1/tasks", tags=["tasks"])

# "function" scope commits before the response is sent.
Uow = Annotated[UnitOfWork, Depends(get_uow, scope="function")]


@router.post(
    "",
    status_code=201,
    response_model=TaskOut,
    summary="Create a task",
    description="Store a new pending task. Requires the write scope.",
    dependencies=[requires(Scope.WRITE)],
)
async def create_task(body: TaskCreate, uow: Uow):
    """Create a task. [FR-01]

    Citations: 01-requirements/SRS.md#L106-L107
    """
    return await asyncio.to_thread(service.create_task, uow, body.name, body.command)


@router.get(
    "/{task_id}",
    response_model=TaskOut,
    summary="Get a task",
    description="Return all fields of one task. Requires the read scope.",
    dependencies=[requires(Scope.READ)],
)
async def get_task(task_id: TaskId, uow: Uow):
    """Get a task. [FR-01]

    Citations: 01-requirements/SRS.md#L108
    """
    return await asyncio.to_thread(service.get_task, uow, task_id)


@router.get(
    "",
    response_model=TaskPage,
    summary="List tasks",
    description="Cursor-paginated task list. Requires the read scope.",
    dependencies=[requires(Scope.READ)],
)
async def list_tasks(
    uow: Uow,
    status: TaskStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(max_length=MAX_CURSOR_LENGTH)] = None,
):
    """List tasks. [FR-01]

    Citations: 01-requirements/SRS.md#L109; 01-requirements/SRS.md#L117-L118
    """
    return await asyncio.to_thread(service.list_tasks, uow, status, limit, cursor)


@router.delete(
    "/{task_id}",
    status_code=204,
    summary="Delete a task",
    description="Delete a task and its results. Requires the admin scope.",
    dependencies=[requires(Scope.ADMIN)],
)
async def delete_task(task_id: TaskId, uow: Uow) -> None:
    """Delete a task. [FR-01]

    Citations: 01-requirements/SRS.md#L110
    """
    await asyncio.to_thread(service.delete_task, uow, task_id)

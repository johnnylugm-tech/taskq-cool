"""Metrics route. [FR-09]

Citations: SPEC.md#L158; 02-architecture/SAD.md#L112
"""

# pragma: no error-handling - errors propagate to the handlers in api/problems.py

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends

from taskq_api.api.deps import get_uow, requires
from taskq_api.api.schemas import MetricsOut
from taskq_api.models.domain import Scope
from taskq_api.repository.session import UnitOfWork
from taskq_api.service import metrics as service

router = APIRouter(prefix="/v1", tags=["metrics"])


@router.get(
    "/metrics",
    response_model=MetricsOut,
    summary="Get metrics",
    description="Task counts, latency and rejections. Requires the admin scope.",
    dependencies=[requires(Scope.ADMIN)],
)
async def get_metrics(uow: Annotated[UnitOfWork, Depends(get_uow, scope="function")]):
    """Report operational metrics. [FR-09]

    Citations: SPEC.md#L158
    """
    return await asyncio.to_thread(service.collect_metrics, uow)

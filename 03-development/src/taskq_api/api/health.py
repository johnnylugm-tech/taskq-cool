"""Unauthenticated probe routes. [FR-03] [FR-09]

Citations: SPEC.md#L107; SPEC.md#L156-L160
"""

# pragma: no error-handling - errors propagate to the handlers in api/problems.py

import asyncio

from fastapi import APIRouter, Request

from taskq_api.service import health as service

router = APIRouter(tags=["health"])


@router.get("/healthz", summary="Liveness", description="No API key needed.")
async def healthz() -> dict[str, str]:
    """Report that the process is serving. [FR-03] [FR-09]

    Citations: SPEC.md#L107; SPEC.md#L156
    """
    return {"status": "ok"}


@router.get("/readyz", summary="Readiness", description="No API key needed.")
async def readyz(request: Request) -> dict[str, list[str]]:
    """Answer 200 only with a reachable database at head, else 503. [FR-09]

    Citations: SPEC.md#L107; SPEC.md#L157; SPEC.md#L160
    """
    await asyncio.to_thread(service.readiness, request.app.state.session_factory)
    return {"failed_checks": []}

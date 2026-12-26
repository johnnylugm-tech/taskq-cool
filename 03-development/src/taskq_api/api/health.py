"""Unauthenticated probe routes. [FR-03]

Citations: SPEC.md#L107
"""

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/healthz", summary="Liveness", description="No API key needed.")
async def healthz() -> dict[str, str]:
    """Report that the process is serving. [FR-03]

    Citations: SPEC.md#L107
    """
    return {"status": "ok"}


@router.get("/readyz", summary="Readiness", description="No API key needed.")
async def readyz() -> dict[str, str]:
    """Answer without a key; checks no dependency until FR-09. [FR-03]

    Citations: SPEC.md#L107
    """
    return {"status": "ok"}

"""Operational metrics. [FR-09]

Citations: SPEC.md#L158; 02-architecture/SAD.md#L130; 02-architecture/SAD.md#L317
"""

# pragma: no error-handling - database errors surface at RequestSession.transaction

from typing import Any

from taskq_api.models.domain import TaskStatus
from taskq_api.repository.session import UnitOfWork

_PERCENTILES = (50, 95, 99)


def _nearest_rank(ordered: list[int], percent: int) -> int | None:
    """Return the nearest-rank percentile, or None without samples."""
    if not ordered:
        return None
    # Integer ceiling, so no float rounding can move the rank.
    rank = -(-percent * len(ordered) // 100)
    return ordered[rank - 1]


def collect_metrics(uow: UnitOfWork) -> dict[str, Any]:
    """Gather task counts, run latency quantiles and rejections. [FR-09]

    Citations: SPEC.md#L158; 02-architecture/SAD.md#L317
    """
    counts = uow.tasks.count_by_status()
    durations = uow.results.durations()
    return {
        "task_counts": {s.value: counts.get(s.value, 0) for s in TaskStatus},
        "latency_ms": {f"p{p}": _nearest_rank(durations, p) for p in _PERCENTILES},
        "rate_limit_rejections": uow.rates.rejected_total(),
    }

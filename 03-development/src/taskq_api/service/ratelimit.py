"""Token bucket arithmetic. [FR-05]

Citations: SPEC.md#L117-L119; 02-architecture/SAD.md#L127
"""

# pragma: no error-handling - database errors surface at RequestSession.transaction

from datetime import datetime

from taskq_api.repository.session import UnitOfWork


def consume_token(
    uow: UnitOfWork,
    key_id: str,
    *,
    burst: int,
    rate_per_sec: float,
    now: datetime,
) -> float:
    """Take one token; return 0, or the seconds to wait when empty. [FR-05]

    Citations: SPEC.md#L117-L119; 02-architecture/SAD.md#L214-L215
    """
    tokens, updated_at = uow.rates.lock(key_id, burst, now)
    # A caller that waited for the lock may hold an older clock reading.
    refilled_at = max(now, updated_at)
    elapsed = (refilled_at - updated_at).total_seconds()
    available = min(burst, tokens + elapsed * rate_per_sec)
    admitted = available >= 1
    remaining = available - 1 if admitted else available
    uow.rates.save(key_id, remaining, refilled_at, rejected=not admitted)
    return 0 if admitted else (1 - available) / rate_per_sec

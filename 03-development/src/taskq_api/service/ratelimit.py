"""Token bucket arithmetic. [FR-05]

Citations: SPEC.md#L117-L119; 02-architecture/SAD.md#L118
"""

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

    Citations: SPEC.md#L117-L119; 02-architecture/SAD.md#L204-L205
    """
    tokens, updated_at = uow.rates.lock(key_id, burst, now)
    # A caller that waited for the lock may hold an older clock reading.
    latest = max(now, updated_at)
    elapsed = (latest - updated_at).total_seconds()
    tokens = min(burst, tokens + elapsed * rate_per_sec)
    admitted = tokens >= 1
    uow.rates.save(key_id, tokens - int(admitted), latest, rejected=not admitted)
    return 0 if admitted else (1 - tokens) / rate_per_sec

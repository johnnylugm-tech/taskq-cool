"""Environment configuration. [FR-01]

Citations: 02-architecture/SAD.md#L107
"""

# pragma: no error-handling - an invalid setting must stop startup

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Values read from the environment. [FR-01] [FR-02] [FR-05] [FR-06] [FR-08]

    Citations: SPEC.md#L96; SPEC.md#L128; SPEC.md#L294-L295; SPEC.md#L292; SPEC.md#L296-L297;
    02-architecture/SAD.md#L107
    """

    db_url: str
    task_timeout: float
    rate_burst: int
    rate_per_sec: float
    db_pool_size: int
    max_concurrent: int
    drain_timeout: float
    cors_origins: tuple[str, ...] = ()
    log_level: str = "INFO"
    log_format: str = "json"
    host: str = "127.0.0.1"
    port: int = 8000


def _origins(raw: str) -> tuple[str, ...]:
    """Split the comma-separated allow list; empty means no origin."""
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def load_settings() -> Settings:
    """Build settings from ``TASKQ_*`` variables. [FR-01] [FR-02] [FR-05] [FR-06] [FR-08]

    Citations: SPEC.md#L96; SPEC.md#L128; SPEC.md#L294-L295; SPEC.md#L292; SPEC.md#L296-L297;
    02-architecture/SAD.md#L107
    """
    return Settings(
        db_url=os.environ.get("TASKQ_DB_URL", "sqlite:///./taskq.db"),
        task_timeout=float(os.environ.get("TASKQ_TASK_TIMEOUT", "10.0")),
        rate_burst=int(os.environ.get("TASKQ_RATE_BURST", "20")),
        rate_per_sec=float(os.environ.get("TASKQ_RATE_PER_SEC", "5.0")),
        db_pool_size=int(os.environ.get("TASKQ_DB_POOL_SIZE", "5")),
        max_concurrent=int(os.environ.get("TASKQ_MAX_CONCURRENT", "8")),
        drain_timeout=float(os.environ.get("TASKQ_DRAIN_TIMEOUT", "30.0")),
        cors_origins=_origins(os.environ.get("TASKQ_CORS_ORIGINS", "")),
        log_level=os.environ.get("TASKQ_LOG_LEVEL", "INFO").upper(),
        log_format=os.environ.get("TASKQ_LOG_FORMAT", "json").lower(),
        host=os.environ.get("TASKQ_HOST", "127.0.0.1"),
        port=int(os.environ.get("TASKQ_PORT", "8000")),
    )

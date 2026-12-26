"""Environment configuration. [FR-01]

Citations: 02-architecture/SAD.md#L102
"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Values read from the environment. [FR-01] [FR-02] [FR-05]

    Citations: SPEC.md#L96; SPEC.md#L296-L297; 02-architecture/SAD.md#L102
    """

    db_url: str
    task_timeout: float
    rate_burst: int
    rate_per_sec: float


def load_settings() -> Settings:
    """Build settings from ``TASKQ_*`` variables. [FR-01] [FR-02] [FR-05]

    Citations: SPEC.md#L96; SPEC.md#L296-L297; 02-architecture/SAD.md#L102
    """
    return Settings(
        db_url=os.environ.get("TASKQ_DB_URL", "sqlite:///./taskq.db"),
        task_timeout=float(os.environ.get("TASKQ_TASK_TIMEOUT", "10.0")),
        rate_burst=int(os.environ.get("TASKQ_RATE_BURST", "20")),
        rate_per_sec=float(os.environ.get("TASKQ_RATE_PER_SEC", "5.0")),
    )

"""Environment configuration. [FR-01]

Citations: 02-architecture/SAD.md#L102
"""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Values read from the environment. [FR-01]

    Citations: 02-architecture/SAD.md#L102
    """

    db_url: str


def load_settings() -> Settings:
    """Build settings from ``TASKQ_*`` variables. [FR-01]

    Citations: 02-architecture/SAD.md#L102
    """
    return Settings(db_url=os.environ.get("TASKQ_DB_URL", "sqlite:///./taskq.db"))

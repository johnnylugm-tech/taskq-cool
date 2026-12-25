"""Plain data types. [FR-01]

Citations: 02-architecture/SAD.md#L128
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class TaskStatus(str, Enum):
    """Task states, stored as their lower-case value. [FR-01]

    Citations: 02-architecture/SAD.md#L237
    """

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class Task:
    """A task as seen above the repository. [FR-01]

    Citations: 01-requirements/SRS.md#L108
    """

    id: str
    name: str
    command: str
    status: TaskStatus
    created_at: datetime

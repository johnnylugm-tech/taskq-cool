"""Plain data types. [FR-01]

Citations: 02-architecture/SAD.md#L139
"""

# pragma: no error-handling - declarations or pure logic, no I/O to recover

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


# How long a reservation holds without renewal by its server.
LEASE_SECONDS = 30.0


class TaskStatus(str, Enum):
    """Task states, stored as their lower-case value. [FR-01]

    Citations: 02-architecture/SAD.md#L252
    """

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INTERRUPTED = "interrupted"


class Scope(str, Enum):
    """API key scopes, stored as their lower-case value. [FR-03]

    Citations: SPEC.md#L105; 02-architecture/SAD.md#L139
    """

    READ = "read"
    WRITE = "write"
    ADMIN = "admin"


@dataclass(frozen=True)
class ApiKey:
    """A stored API key; only the digest is kept. [FR-03]

    Citations: SPEC.md#L104-L106
    """

    id: str
    key_hash: str
    scope: Scope
    created_at: datetime
    revoked_at: datetime | None = None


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


@dataclass(frozen=True)
class Page:
    """One keyset page; ``next_cursor`` is None on the last one. [FR-01]

    Citations: 01-requirements/SRS.md#L109; 01-requirements/SRS.md#L117
    """

    items: list[Task]
    next_cursor: str | None


@dataclass(frozen=True)
class RunResult:
    """What one command execution produced. [FR-02]

    Citations: SPEC.md#L96-L98
    """

    exit_code: int | None
    stdout_tail: str
    stderr_tail: str
    duration_ms: int
    timed_out: bool


@dataclass(frozen=True)
class Run:
    """A finished run as stored in ``task_results``. [FR-02]

    Citations: SPEC.md#L98
    """

    id: str
    task_id: str
    exit_code: int | None
    stdout_tail: str
    stderr_tail: str
    duration_ms: int
    finished_at: datetime

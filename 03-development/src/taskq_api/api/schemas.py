"""Request and response models. [FR-01]

Citations: 01-requirements/SRS.md#L106; 02-architecture/SAD.md#L108
"""

# pragma: no error-handling - declarations or pure logic, no I/O to recover

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, field_validator

from taskq_api.errors import NotFoundError
from taskq_api.models.domain import TaskStatus
from taskq_api.models.validation import validate_command, validate_text


def _possible_id(value: str) -> str:
    # PostgreSQL text cannot hold NUL, so no task has such an id.
    if "\0" in value:
        raise NotFoundError
    return value


TaskId = Annotated[str, AfterValidator(_possible_id)]


class TaskCreate(BaseModel):
    """Body of ``POST /v1/tasks``. [FR-01]

    Citations: 01-requirements/SRS.md#L106; 01-requirements/SRS.md#L114
    """

    name: str
    command: str

    _check_name = field_validator("name")(validate_text)
    _check_command = field_validator("command")(validate_command)


class TaskOut(BaseModel):
    """All fields of a task. [FR-01]

    Citations: 01-requirements/SRS.md#L108
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    command: str
    status: TaskStatus
    created_at: datetime


class TaskPage(BaseModel):
    """One page of tasks. [FR-01]

    Citations: 01-requirements/SRS.md#L109
    """

    model_config = ConfigDict(from_attributes=True)

    items: list[TaskOut]
    next_cursor: str | None


class RunAccepted(BaseModel):
    """Body of an accepted run. [FR-02]

    Citations: SPEC.md#L95
    """

    run_id: str


class RunOut(BaseModel):
    """One finished run. [FR-02]

    Citations: SPEC.md#L98
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    exit_code: int | None
    stdout_tail: str
    stderr_tail: str
    duration_ms: int
    finished_at: datetime


class RunList(BaseModel):
    """A task's run history. [FR-02]

    Citations: SPEC.md#L99
    """

    items: list[RunOut]


class LatencyOut(BaseModel):
    """Run latency quantiles; null until a run has finished. [FR-09]

    Citations: SPEC.md#L158; 02-architecture/SAD.md#L301
    """

    p50: int | None
    p95: int | None
    p99: int | None


class MetricsOut(BaseModel):
    """Body of ``GET /v1/metrics``. [FR-09]

    Citations: SPEC.md#L158; 02-architecture/SAD.md#L108
    """

    task_counts: dict[TaskStatus, int]
    latency_ms: LatencyOut
    rate_limit_rejections: int

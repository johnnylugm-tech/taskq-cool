"""Task use cases and cursor encoding. [FR-01]

Citations: 01-requirements/SRS.md#L106-L118; 02-architecture/SAD.md#L119
"""

import base64
import json
import uuid
from datetime import datetime, timezone

from taskq_api.errors import NotFoundError, ValidationError
from taskq_api.models.domain import Page, Task, TaskStatus
from taskq_api.repository.session import UnitOfWork


def _encode_cursor(task: Task) -> str:
    payload = json.dumps([task.created_at.isoformat(), task.id])
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        created_at, task_id = json.loads(base64.urlsafe_b64decode(padded))
        instant = datetime.fromisoformat(created_at)
        # SQLite drops the zone; every stored instant is UTC.
        instant = instant.replace(tzinfo=instant.tzinfo or timezone.utc)
        return instant.astimezone(timezone.utc), str(uuid.UUID(str(task_id)))
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValidationError from exc


def create_task(uow: UnitOfWork, name: str, command: str) -> Task:
    """Store a new pending task. [FR-01]

    Citations: 01-requirements/SRS.md#L106-L107
    """
    task = Task(
        id=str(uuid.uuid4()),
        name=name,
        command=command,
        status=TaskStatus.PENDING,
        created_at=datetime.now(timezone.utc),
    )
    uow.tasks.add(task)
    return task


def get_task(uow: UnitOfWork, task_id: str) -> Task:
    """Return a task or raise not-found. [FR-01]

    Citations: 01-requirements/SRS.md#L108; 01-requirements/SRS.md#L116
    """
    task = uow.tasks.get(task_id)
    if task is None:
        raise NotFoundError
    return task


def list_tasks(
    uow: UnitOfWork, status: TaskStatus | None, limit: int, cursor: str | None
) -> Page:
    """Return one page and the cursor of the next, if any. [FR-01]

    Citations: 01-requirements/SRS.md#L109; 01-requirements/SRS.md#L117
    """
    after = None if cursor is None else _decode_cursor(cursor)
    # One extra row tells whether another page follows.
    rows = uow.tasks.list_after(status, after, limit + 1)
    items = rows[:limit]
    next_cursor = _encode_cursor(items[-1]) if len(rows) > limit else None
    return Page(items, next_cursor)


def delete_task(uow: UnitOfWork, task_id: str) -> None:
    """Delete a task and its dependents, or raise not-found. [FR-01]

    Citations: 01-requirements/SRS.md#L110; 01-requirements/SRS.md#L116
    """
    if not uow.tasks.delete(task_id):
        raise NotFoundError

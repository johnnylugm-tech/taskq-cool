"""SQLAlchemy table mappings. [FR-01]

Citations: 02-architecture/SAD.md#L132; 02-architecture/SAD.md#L256-L260
"""

# pragma: no error-handling - declarations or pure logic, no I/O to recover

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base. [FR-01]

    Citations: 02-architecture/SAD.md#L132
    """


class TaskRow(Base):
    """``tasks`` table. [FR-01]

    Citations: 01-requirements/SRS.md#L108
    """

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_created_at_id", "created_at", "id"),
        Index("ix_tasks_status_created_at_id", "status", "created_at", "id"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    command: Mapped[str]
    status: Mapped[str]
    active_run_id: Mapped[str | None]
    lease_until: Mapped[float | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TaskResultRow(Base):
    """``task_results`` table. [FR-01]

    Citations: 01-requirements/SRS.md#L110
    """

    __tablename__ = "task_results"

    id: Mapped[str] = mapped_column(primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), index=True)
    exit_code: Mapped[int | None]
    stdout_tail: Mapped[str]
    stderr_tail: Mapped[str]
    duration_ms: Mapped[int]
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TagRow(Base):
    """``tags`` table. [FR-01]

    Citations: 02-architecture/SAD.md#L143
    """

    __tablename__ = "tags"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)


class TaskTagRow(Base):
    """``task_tags`` link table. [FR-01]

    Citations: 02-architecture/SAD.md#L143
    """

    __tablename__ = "task_tags"

    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"), primary_key=True)
    tag_id: Mapped[int] = mapped_column(ForeignKey("tags.id"), primary_key=True)


class ApiKeyRow(Base):
    """``api_keys`` table; the plaintext key is never stored. [FR-03]

    Citations: SPEC.md#L104; SPEC.md#L106; 02-architecture/SAD.md#L257
    """

    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(primary_key=True)
    key_hash: Mapped[str] = mapped_column(unique=True)
    scope: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RateBucketRow(Base):
    """``rate_buckets`` table, one token bucket per API key. [FR-05]

    Citations: SPEC.md#L119; SPEC.md#L313; 02-architecture/SAD.md#L217
    """

    __tablename__ = "rate_buckets"

    key_id: Mapped[str] = mapped_column(ForeignKey("api_keys.id"), primary_key=True)
    tokens: Mapped[float]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rejected_count: Mapped[int] = mapped_column(default=0)

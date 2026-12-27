"""v1: ``tasks``, ``api_keys`` and ``rate_buckets``. [FR-07]

Citations: SPEC.md#L136; 02-architecture/SAD.md#L131; 02-architecture/SAD.md#L242
"""

# pragma: no error-handling - a failed step must raise so Alembic rolls it back

import sqlalchemy as sa
from alembic import op

revision = "v1"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the initial tables and their indexes. [FR-07]

    Citations: SPEC.md#L136; 02-architecture/SAD.md#L242
    """
    op.create_table(
        "tasks",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("command", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("active_run_id", sa.String),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result_json", sa.Text),
    )
    op.create_index("ix_tasks_created_at_id", "tasks", ["created_at", "id"])
    op.create_index(
        "ix_tasks_status_created_at_id", "tasks", ["status", "created_at", "id"]
    )
    op.create_table(
        "api_keys",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("key_hash", sa.String, nullable=False),
        sa.Column("scope", sa.String, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_api_keys_key_hash", "api_keys", ["key_hash"], unique=True)
    op.create_table(
        "rate_buckets",
        sa.Column("key_id", sa.String, sa.ForeignKey("api_keys.id"), primary_key=True),
        sa.Column("tokens", sa.Float, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rejected_count", sa.Integer, nullable=False),
    )


def downgrade() -> None:
    """Drop the initial tables, referencing table first. [FR-07]

    Citations: SPEC.md#L136
    """
    op.drop_table("rate_buckets")
    op.drop_table("api_keys")
    op.drop_table("tasks")

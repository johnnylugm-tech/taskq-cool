"""v2: tags and unique task names. [FR-07]

Citations: SPEC.md#L137; 02-architecture/SAD.md#L132
"""

# pragma: no error-handling - a failed step must raise so Alembic rolls it back

import sqlalchemy as sa
from alembic import op

revision = "v2"
down_revision = "v1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add ``tags``, ``task_tags`` and the unique name index. [FR-07]

    Citations: SPEC.md#L137
    """
    op.create_table(
        "tags",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String, nullable=False, unique=True),
    )
    op.create_table(
        "task_tags",
        sa.Column("task_id", sa.String, sa.ForeignKey("tasks.id"), primary_key=True),
        sa.Column("tag_id", sa.Integer, sa.ForeignKey("tags.id"), primary_key=True),
    )
    op.create_index("ix_tasks_name", "tasks", ["name"], unique=True)


def downgrade() -> None:
    """Remove what ``upgrade`` added; v1 rows are untouched. [FR-07]

    Citations: SPEC.md#L137
    """
    op.drop_index("ix_tasks_name", table_name="tasks")
    op.drop_table("task_tags")
    op.drop_table("tags")

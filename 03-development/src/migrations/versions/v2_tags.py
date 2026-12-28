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

# A PostgreSQL index entry holds at most 2704 bytes; a valid name can take 4000.
# So names are compared by SHA-256. ``decode`` returns the name's own bytes:
# ``convert_to`` would be plainer but is not immutable, as an index requires.
_UNIQUE_NAME = {
    "sqlite": "name",
    "postgresql": r"sha256(decode(replace(name, '\', '\\'), 'escape'))",
}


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
    unique_name = sa.text(_UNIQUE_NAME[op.get_context().dialect.name])
    op.create_index("ix_tasks_name", "tasks", [unique_name], unique=True)


def downgrade() -> None:
    """Remove what ``upgrade`` added; v1 rows are untouched. [FR-07]

    Citations: SPEC.md#L137
    """
    op.drop_index("ix_tasks_name", table_name="tasks")
    op.drop_table("task_tags")
    op.drop_table("tags")

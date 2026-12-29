"""Add the reservation lease. [FR-07]

Stop every server before upgrading: reservations made before this revision are
marked expired, and an old server does not renew them.

Citations: SPEC.md#L139
"""

# pragma: no error-handling - env.py rolls back a failed revision

import sqlalchemy as sa
from alembic import op

revision = "v4"
down_revision = "v3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add ``tasks.lease_until``; expire what is already held. [FR-07]

    Citations: SPEC.md#L139
    """
    op.add_column("tasks", sa.Column("lease_until", sa.Double))
    op.execute("UPDATE tasks SET lease_until = 0 WHERE active_run_id IS NOT NULL")


def downgrade() -> None:
    """Drop ``tasks.lease_until``. [FR-07]

    Citations: SPEC.md#L139
    """
    op.drop_column("tasks", "lease_until")

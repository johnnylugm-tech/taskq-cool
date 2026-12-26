"""v3: move ``tasks.result_json`` into ``task_results`` and back. [FR-07]

The data moves are set-based SQL, so offline scripts carry them too.

Citations: SPEC.md#L138; SPEC.md#L141; 02-architecture/SAD.md#L244
"""

import sqlalchemy as sa
from alembic import op

revision = "v3"
down_revision = "v2"
branch_labels = None
depends_on = None

_INSERT = (
    "INSERT INTO task_results (id, task_id, exit_code, stdout_tail, "
    "stderr_tail, duration_ms, finished_at) "
)

_SPLIT = {
    "sqlite": _INSERT
    + """
    SELECT json_extract(e.value, '$.id'), t.id,
           json_extract(e.value, '$.exit_code'),
           json_extract(e.value, '$.stdout_tail'),
           json_extract(e.value, '$.stderr_tail'),
           json_extract(e.value, '$.duration_ms'),
           json_extract(e.value, '$.finished_at')
    FROM tasks AS t, json_each(t.result_json) AS e
    """,
    "postgresql": _INSERT
    + """
    SELECT e.r ->> 'id', t.id,
           CAST(e.r ->> 'exit_code' AS INTEGER),
           e.r ->> 'stdout_tail',
           e.r ->> 'stderr_tail',
           CAST(e.r ->> 'duration_ms' AS INTEGER),
           CAST(e.r ->> 'finished_at' AS TIMESTAMP WITH TIME ZONE)
    FROM tasks AS t
    CROSS JOIN LATERAL json_array_elements(CAST(t.result_json AS json)) AS e(r)
    """,
}

# Array and object constructors of each dialect.
_JSON = {
    "sqlite": ("json_group_array", "json_object"),
    "postgresql": ("json_agg", "json_build_object"),
}

# Tasks without results keep a NULL ``result_json``.
_MERGE = """
UPDATE tasks SET result_json = (
    SELECT CAST({array}({object}(
        'id', r.id,
        'exit_code', r.exit_code,
        'stdout_tail', r.stdout_tail,
        'stderr_tail', r.stderr_tail,
        'duration_ms', r.duration_ms,
        'finished_at', r.finished_at
    )) AS TEXT)
    FROM task_results AS r WHERE r.task_id = tasks.id
)
WHERE id IN (SELECT task_id FROM task_results)
"""


def upgrade() -> None:
    """Create ``task_results``, move the data, drop the column. [FR-07]

    Citations: SPEC.md#L138; 02-architecture/SAD.md#L244
    """
    op.create_table(
        "task_results",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("task_id", sa.String, sa.ForeignKey("tasks.id"), nullable=False),
        sa.Column("exit_code", sa.Integer),
        sa.Column("stdout_tail", sa.String, nullable=False),
        sa.Column("stderr_tail", sa.String, nullable=False),
        sa.Column("duration_ms", sa.Integer, nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_task_results_task_id_finished_at",
        "task_results",
        ["task_id", "finished_at"],
    )
    op.execute(_SPLIT[op.get_context().dialect.name])
    op.drop_column("tasks", "result_json")


def downgrade() -> None:
    """Fold every result back into ``result_json``, then drop. [FR-07]

    Citations: SPEC.md#L138; 02-architecture/SAD.md#L244
    """
    op.add_column("tasks", sa.Column("result_json", sa.Text))
    array, obj = _JSON[op.get_context().dialect.name]
    op.execute(_MERGE.format(array=array, object=obj))
    op.drop_table("task_results")

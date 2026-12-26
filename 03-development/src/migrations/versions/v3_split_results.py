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

# Keys of one ``result_json`` object, each also a ``task_results`` column,
# mapped to the PostgreSQL type that its JSON text is cast to (None: text).
_FIELDS = {
    "id": None,
    "exit_code": "INTEGER",
    "stdout_tail": None,
    "stderr_tail": None,
    "duration_ms": "INTEGER",
    "finished_at": "TIMESTAMP WITH TIME ZONE",
}


def _pg_value(key: str, cast: str | None) -> str:
    """Read ``key`` from the PostgreSQL array element. [FR-07]

    Citations: 02-architecture/SAD.md#L244
    """
    text = f"e.r ->> '{key}'"
    return f"CAST({text} AS {cast})" if cast else text


_COLUMNS = ", ".join(_FIELDS)
_SQLITE_VALUES = ", ".join(f"json_extract(e.value, '$.{key}')" for key in _FIELDS)
_PG_VALUES = ", ".join(_pg_value(key, cast) for key, cast in _FIELDS.items())
_PAIRS = ", ".join(f"'{key}', r.{key}" for key in _FIELDS)

# One ``task_results`` row per element of every ``result_json`` array.
_SPLIT = {
    "sqlite": f"""
    INSERT INTO task_results (task_id, {_COLUMNS})
    SELECT t.id, {_SQLITE_VALUES}
    FROM tasks AS t, json_each(t.result_json) AS e
    """,
    "postgresql": f"""
    INSERT INTO task_results (task_id, {_COLUMNS})
    SELECT t.id, {_PG_VALUES}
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
    SELECT CAST({array}({object}({pairs})) AS TEXT)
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
    op.execute(_MERGE.format(array=array, object=obj, pairs=_PAIRS))
    op.drop_table("task_results")

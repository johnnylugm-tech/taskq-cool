"""[FR-07] Schema migration, Alembic v1 -> v2 -> v3 -> v4 (TDD-RED).

Every test runs against its own SQLite file under ``tmp_path``. Rows are
seeded and inspected with ``sqlite3`` so the checks do not depend on the ORM.

Contract GREEN must satisfy:

* ``alembic.ini`` sits at the project root; revision ids are ``v1``, ``v2``,
  ``v3``, ``v4``.
* ``migrations/env.py`` takes the database URL from ``TASKQ_DB_URL`` and runs
  each migration in a transaction, DDL included (SAD 3.4).
* ``tasks.result_json`` holds a JSON array of objects with the keys ``id``,
  ``exit_code``, ``stdout_tail``, ``stderr_tail``, ``duration_ms`` and
  ``finished_at`` (SAD 3.4).
* The v3 data move writes ``task_results`` with ``INSERT`` statements.
* ``python -m taskq_api migrate`` upgrades to head (SAD OI-09).
"""

import ast
import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import event
from sqlalchemy.engine import Engine

from migrations.versions import v1_initial, v2_tags, v3_split_results
from taskq_api import __main__ as cli

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = PROJECT_ROOT / "03-development" / "src"
ALEMBIC_INI = PROJECT_ROOT / "alembic.ini"

V1_TABLES = ["tasks", "api_keys", "rate_buckets"]
V2_TABLES = ["tags", "task_tags"]
ALL_TABLES = V1_TABLES + V2_TABLES + ["task_results"]
STAMP = "2026-01-02 03:04:05.000000"


class Database:
    """One private SQLite file and the Alembic commands aimed at it."""

    def __init__(self, db_file):
        self.db_file = db_file
        self.url = f"sqlite:///{db_file}"

    def upgrade(self, revision):
        command.upgrade(Config(str(ALEMBIC_INI)), revision)

    def downgrade(self, revision):
        command.downgrade(Config(str(ALEMBIC_INI)), revision)

    def query(self, sql, params=()):
        with contextlib.closing(sqlite3.connect(self.db_file)) as conn:
            return conn.execute(sql, params).fetchall()

    def insert(self, table, **values):
        columns = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        with contextlib.closing(sqlite3.connect(self.db_file)) as conn:
            with conn:
                conn.execute(
                    f"INSERT INTO {table} ({columns}) VALUES ({marks})",
                    tuple(values.values()),
                )

    def tables(self):
        rows = self.query("SELECT name FROM sqlite_master WHERE type = 'table'")
        return {name for (name,) in rows if not name.startswith("sqlite_")}

    def columns(self, table):
        return [row[1] for row in self.query(f"PRAGMA table_info({table})")]

    def revision(self):
        """Current revision, or ``"base"`` when none is stamped."""
        if "alembic_version" not in self.tables():
            return "base"
        rows = self.query("SELECT version_num FROM alembic_version")
        return rows[0][0] if rows else "base"

    def rows(self, table):
        """Every row as a column-name mapping, in a stable order."""
        with contextlib.closing(sqlite3.connect(self.db_file)) as conn:
            conn.row_factory = sqlite3.Row
            found = [dict(row) for row in conn.execute(f"SELECT * FROM {table}")]
        return sorted(found, key=repr)


@pytest.fixture
def db(tmp_path, monkeypatch):
    database = Database(tmp_path / "fr07.db")
    monkeypatch.setenv("TASKQ_DB_URL", database.url)
    monkeypatch.chdir(PROJECT_ROOT)
    return database


def _add_task(db, task_id, name, **extra):
    db.insert(
        "tasks",
        id=task_id,
        name=name,
        command="echo hi",
        status="done",
        created_at=STAMP,
        **extra,
    )


def _result(result_id, exit_code=0, stdout_tail="out"):
    return {
        "id": result_id,
        "exit_code": exit_code,
        "stdout_tail": stdout_tail,
        "stderr_tail": "err",
        "duration_ms": 12,
        "finished_at": STAMP,
    }


def _child_env(db_url, home):
    env = os.environ.copy()
    env["TASKQ_DB_URL"] = db_url
    env["TASKQ_HOME"] = str(home)
    env["PYTHONPATH"] = str(SRC_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _run_module(env, *args):
    return subprocess.run(
        [sys.executable, "-m", *args],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _downgrade_from(db, module, from_revision, to_revision):
    """Upgrade to ``from_revision``, downgrade, return the revision left."""
    assert module.revision == from_revision
    assert callable(module.downgrade)
    db.upgrade(from_revision)
    assert db.revision() == from_revision

    db.downgrade(to_revision)

    return db.revision()


def test_fr07_each_revision_downgrade_works(db):
    from_revision = "v1"
    to_revision = "base"

    result_current_revision = _downgrade_from(
        db, v1_initial, from_revision, to_revision
    )

    assert result_current_revision == to_revision  # AC-7.1-revision


def test_fr07_each_revision_downgrade_works_v2(db):
    from_revision = "v2"
    to_revision = "v1"

    result_current_revision = _downgrade_from(
        db, v2_tags, from_revision, to_revision
    )

    assert result_current_revision == to_revision  # AC-7.1-revision


def test_fr07_each_revision_downgrade_works_v3(db):
    from_revision = "v3"
    to_revision = "v2"

    result_current_revision = _downgrade_from(
        db, v3_split_results, from_revision, to_revision
    )

    assert result_current_revision == to_revision  # AC-7.1-revision


def test_fr07_v1_upgrade_and_downgrade_tasks_api_keys(db):
    db.upgrade("v1")
    result_tables_after_upgrade = db.tables()
    db.downgrade("base")
    result_tables_after_downgrade = db.tables()

    # AC-7.2-created
    assert all(
        t in result_tables_after_upgrade
        for t in ["tasks", "api_keys", "rate_buckets"]
    )
    # AC-7.2-dropped
    assert all(
        t not in result_tables_after_downgrade
        for t in ["tasks", "api_keys", "rate_buckets"]
    )


def test_fr07_v2_adds_tags_and_unique_name_index_downgrade_keeps_v1_data(db):
    task_name = "keep-me"
    db.upgrade("v1")
    _add_task(
        db, "task-1", task_name, result_json=json.dumps([_result("result-1")])
    )
    _add_task(db, "task-other", "other")
    db.insert(
        "api_keys", id="key-1", key_hash="a" * 64, scope="admin", created_at=STAMP
    )
    db.insert(
        "rate_buckets",
        key_id="key-1",
        tokens=1.5,
        updated_at=STAMP,
        rejected_count=2,
    )
    v1_rows_before = {table: db.rows(table) for table in V1_TABLES}

    db.upgrade("v2")
    result_tables_after_upgrade = db.tables()
    # Many-to-many: one task holds two tags and one tag holds two tasks.
    db.insert("tags", id=1, name="nightly")
    db.insert("tags", id=2, name="urgent")
    links = [("task-1", 1), ("task-1", 2), ("task-other", 1)]
    for task_id, tag_id in links:
        db.insert("task_tags", task_id=task_id, tag_id=tag_id)
    stored_links = db.query("SELECT task_id, tag_id FROM task_tags")
    assert sorted(stored_links) == sorted(links)
    try:
        _add_task(db, "task-2", task_name)
        result_duplicate_insert_rejected = False
    except sqlite3.IntegrityError:
        result_duplicate_insert_rejected = True

    db.downgrade("v1")
    result_names_after_downgrade = [row["name"] for row in db.rows("tasks")]
    # Every column of every v1 row survives, not only the names.
    assert {table: db.rows(table) for table in V1_TABLES} == v1_rows_before

    # AC-7.3-tables
    assert all(t in result_tables_after_upgrade for t in ["tags", "task_tags"])
    assert result_duplicate_insert_rejected == True  # noqa: E712  # AC-7.3-unique
    assert task_name in result_names_after_downgrade  # AC-7.3-kept
    assert not db.tables() & set(V2_TABLES)
    # The unique index is gone too: the same name is accepted again.
    _add_task(db, "task-3", task_name)
    assert len(db.rows("tasks")) == 3


def test_fr07_v3_upgrade_moves_result_json_into_task_results(db):
    exit_code = "3"
    stdout_tail = "out"
    seeded = _result("result-1", int(exit_code), stdout_tail)
    db.upgrade("v2")
    _add_task(db, "task-1", "moved", result_json=json.dumps([seeded]))

    db.upgrade("v3")

    moved = db.rows("task_results")
    assert len(moved) == 1
    assert moved[0]["id"] == "result-1"
    assert moved[0]["task_id"] == "task-1"
    assert moved[0]["stderr_tail"] == "err"
    assert moved[0]["duration_ms"] == 12
    assert moved[0]["finished_at"] == STAMP
    result_stdout_tail = moved[0]["stdout_tail"]
    result_exit_code = moved[0]["exit_code"]
    result_task_columns = db.columns("tasks")
    assert result_stdout_tail == stdout_tail  # AC-7.4-moved
    assert result_exit_code == int(exit_code)  # AC-7.4-moved-exit
    assert "result_json" not in result_task_columns  # AC-7.4-column-gone


def test_fr07_v3_downgrade_restores_result_json_without_loss(db):
    results_per_task = "2"
    expected_count = "2"
    seeded = [
        _result(f"result-{n}", n, f"out-{n}")
        for n in range(int(results_per_task))
    ]
    db.upgrade("v3")
    _add_task(db, "task-1", "restored")
    for entry in seeded:
        db.insert("task_results", task_id="task-1", **entry)

    db.downgrade("v2")

    ((stored,),) = db.query("SELECT result_json FROM tasks WHERE id = 'task-1'")
    result_json_entries = json.loads(stored)
    result_tables_after_downgrade = db.tables()
    assert len(result_json_entries) == int(expected_count)  # AC-7.5-count
    # AC-7.5-table-gone
    assert "task_results" not in result_tables_after_downgrade
    restored = sorted(result_json_entries, key=lambda entry: entry["id"])
    for original, entry in zip(seeded, restored):
        assert {key: entry[key] for key in original} == original


def test_fr07_upgrade_head_and_downgrade_base_leave_no_tables(db, tmp_path):
    expected_exit = "0"
    expected_tables = "0"
    # Out of process: the real ``alembic`` entry point and its exit code.
    env = _child_env(db.url, tmp_path)
    alembic_args = ("alembic", "-c", str(ALEMBIC_INI))

    up = _run_module(env, *alembic_args, "upgrade", "head")
    assert up.returncode == int(expected_exit), up.stderr
    assert set(ALL_TABLES) <= db.tables()

    down = _run_module(env, *alembic_args, "downgrade", "base")

    result_exit_code = down.returncode
    result_app_table_count = len(db.tables() - {"alembic_version"})
    assert result_exit_code == int(expected_exit), down.stderr  # AC-7.6-exit
    assert result_app_table_count == int(expected_tables)  # AC-7.6-empty


def test_fr07_round_trip_preserves_sample_data_column_by_column(db):
    sample_tasks = "3"
    downgrade_step = "v2"
    seeded_result_rows = "3"
    unicode_tail = "結果 ok"
    db.upgrade("head")
    db.insert(
        "api_keys",
        id="key-1",
        key_hash="a" * 64,
        scope="admin",
        created_at=STAMP,
        revoked_at=None,
    )
    db.insert("tags", id=1, name="nightly")
    for n in range(int(sample_tasks)):
        _add_task(db, f"task-{n}", f"sample-{n}")
        db.insert("task_tags", task_id=f"task-{n}", tag_id=1)
        # One result per task; the first has a NULL exit code.
        db.insert(
            "task_results",
            task_id=f"task-{n}",
            **_result(f"result-{n}", n or None, unicode_tail),
        )
    sampled = ["tasks", "api_keys", "tags", "task_tags", "task_results"]
    result_rows_before = {table: db.rows(table) for table in sampled}
    result_result_row_count = len(result_rows_before["task_results"])

    db.downgrade(downgrade_step)
    assert db.revision() == "v2"
    db.upgrade("head")

    result_rows_after = {table: db.rows(table) for table in sampled}
    assert result_rows_after == result_rows_before  # AC-7.7-equal
    # AC-7.7-results-seeded
    assert result_result_row_count == int(seeded_result_rows)


def test_fr07_migrations_have_no_destructive_drop_table_shortcut():
    expected_hits = "0"
    scanned_dir = Path(v1_initial.__file__).resolve().parent
    assert scanned_dir == SRC_ROOT / "migrations" / "versions"
    for module in (v2_tags, v3_split_results):
        assert Path(module.__file__).resolve().parent == scanned_dir

    hits = []
    for source in sorted(scanned_dir.rglob("*.py")):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        docstrings = {
            id(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        }
        # Any other string, so SQL bound to a name before ``execute`` counts.
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and "DROP TABLE" in " ".join(node.value.split()).upper()
            ):
                hits.append(f"{source.name}:{node.lineno}")

    result_hit_count = len(hits)
    assert result_hit_count == int(expected_hits), hits  # AC-7.8-none


def test_fr07_migration_offline_sql_generation(db):
    revision_range = "base:head"
    buffer = io.StringIO()

    with contextlib.redirect_stdout(buffer):
        command.upgrade(
            Config(str(ALEMBIC_INI), output_buffer=buffer),
            revision_range,
            sql=True,
        )

    result_sql = buffer.getvalue()
    # AC-7.9-sql
    assert all(
        t in result_sql
        for t in [
            "tasks",
            "api_keys",
            "rate_buckets",
            "tags",
            "task_tags",
            "task_results",
        ]
    )
    for table in ALL_TABLES:
        assert f"CREATE TABLE {table} " in result_sql
    assert "CREATE UNIQUE INDEX ix_tasks_name ON tasks (name)" in result_sql
    assert "INSERT INTO task_results" in result_sql
    assert "ALTER TABLE tasks DROP COLUMN result_json" in result_sql

    down_buffer = io.StringIO()
    with contextlib.redirect_stdout(down_buffer):
        command.downgrade(
            Config(str(ALEMBIC_INI), output_buffer=down_buffer),
            "head:base",
            sql=True,
        )
    down_sql = down_buffer.getvalue()
    assert "ALTER TABLE tasks ADD COLUMN result_json" in down_sql
    assert "UPDATE tasks SET result_json" in down_sql
    assert "DROP INDEX ix_tasks_name" in down_sql
    for table in ALL_TABLES:
        assert f"DROP TABLE {table};" in down_sql
    # Offline mode only emits SQL; it must not touch the database.
    assert not db.db_file.exists() or not db.tables()


def test_fr07_cli_migrate_upgrades_to_head(db, tmp_path, monkeypatch):
    argv = "migrate"
    expected_exit = "0"
    result_head_revision = ScriptDirectory.from_config(
        Config(str(ALEMBIC_INI))
    ).get_current_head()
    assert result_head_revision == "v4"

    # Out of process: the real ``python -m taskq_api`` entry point.
    done = _run_module(_child_env(db.url, tmp_path), "taskq_api", argv)

    result_exit_code = done.returncode
    result_current_revision = db.revision()
    assert result_exit_code == int(expected_exit), done.stderr  # CLI-migrate-exit
    assert result_current_revision == result_head_revision  # CLI-migrate-head

    # In process too, on a second file, so coverage sees the handler.
    second = Database(tmp_path / "fr07_inprocess.db")
    monkeypatch.setenv("TASKQ_DB_URL", second.url)
    assert cli.main([argv]) == int(expected_exit)
    assert second.revision() == result_head_revision


def test_fr07_v3_data_move_failure_keeps_v2_revision_and_data(db):
    start_revision = "v2"
    seeded_tasks = "2"
    db.upgrade(start_revision)
    for n in range(int(seeded_tasks)):
        _add_task(
            db,
            f"task-{n}",
            f"fault-{n}",
            result_json=json.dumps([_result(f"result-{n}")]),
        )
    result_json_query = "SELECT id, result_json FROM tasks ORDER BY id"
    result_json_before = db.query(result_json_query)
    fired = []

    def _fail_data_move(conn, cursor, statement, parameters, context, many):
        flat = " ".join(statement.replace('"', "").split()).lower()
        if "insert into task_results" in flat:
            fired.append(statement)
            raise RuntimeError("v3_data_move_raises")

    event.listen(Engine, "before_cursor_execute", _fail_data_move)
    try:
        try:
            db.upgrade("v3")
            result_upgrade_failed = False
        except RuntimeError:
            result_upgrade_failed = True
    finally:
        event.remove(Engine, "before_cursor_execute", _fail_data_move)

    assert fired, "the fault was never injected into the v3 data move"
    assert result_upgrade_failed == True  # noqa: E712  # AC-7.4-fail-raised
    result_current_revision = db.revision()
    assert result_current_revision == start_revision  # AC-7.4-fail-revision
    result_json_after = db.query(result_json_query)
    assert result_json_after == result_json_before  # AC-7.4-fail-data
    result_tables = db.tables()
    assert "task_results" not in result_tables  # AC-7.4-fail-no-table


_INTEGERS = st.integers(min_value=-(2**63), max_value=2**63 - 1)
# Output tails never hold a NUL: ``service.runner`` replaces it on capture.
_TAILS = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=40)
_RESULT_ROWS = st.fixed_dictionaries(
    {
        "task": st.integers(min_value=0, max_value=2),
        "exit_code": st.none() | _INTEGERS,
        "stdout_tail": _TAILS,
        "stderr_tail": _TAILS,
        "duration_ms": _INTEGERS,
        "finished_at": st.datetimes().map(lambda at: at.isoformat(" ", "microseconds")),
    }
)


# Each example empties both tables first, so sharing the database is safe.
@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(generated=st.lists(_RESULT_ROWS, max_size=6))
def test_fr07_round_trip_property(db, generated):
    db.upgrade("head")
    with contextlib.closing(sqlite3.connect(db.db_file)) as conn:
        with conn:
            conn.execute("DELETE FROM task_results")
            conn.execute("DELETE FROM tasks")
    for n in range(3):
        _add_task(db, f"task-{n}", f"sample-{n}")
    for index, row in enumerate(generated):
        values = {key: value for key, value in row.items() if key != "task"}
        db.insert(
            "task_results", id=f"result-{index}", task_id=f"task-{row['task']}", **values
        )
    result_rows_before = db.rows("task_results")

    db.downgrade("v2")
    db.upgrade("head")

    result_rows_after = db.rows("task_results")
    assert result_rows_after == result_rows_before  # PROP-FR07-round-trip


def test_fr07_v4_upgrade_expires_existing_reservations(db):
    start_revision = "v3"
    expected_lease = "0"
    db.upgrade(start_revision)
    _add_task(db, "held", "held", active_run_id="run-1")
    _add_task(db, "idle", "idle")

    db.upgrade("v4")
    leases = dict(db.query("SELECT id, lease_until FROM tasks"))
    result_held_lease, result_idle_lease = leases["held"], leases["idle"]

    assert result_held_lease == float(expected_lease)  # AC-7.10-expired
    assert result_idle_lease is None  # AC-7.10-idle


def test_fr07_v4_downgrade_drops_lease_until(db):
    from_revision = "v4"
    to_revision = "v3"
    db.upgrade(from_revision)
    _add_task(db, "kept", "kept", lease_until=12.5)

    db.downgrade(to_revision)
    result_current_revision = db.revision()
    result_task_columns = db.columns("tasks")

    assert result_current_revision == to_revision  # AC-7.1-revision
    assert "lease_until" not in result_task_columns  # AC-7.10-dropped
    assert [row["id"] for row in db.rows("tasks")] == ["kept"]

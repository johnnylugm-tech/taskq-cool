"""[NFR-03] [NFR-09] Transactions, failure handling and real migrations."""

import asyncio
import os
import sqlite3
import time
from contextlib import closing

import pytest
from conftest import finished_runs, migrate, request, row_count, serving
from sqlalchemy import event, exc

from taskq_api.repository import schema_state
from taskq_api.repository.orm import TaskRow
from taskq_api.repository.task_repo import TaskRepository


def _query(db_path, sql):
    with closing(sqlite3.connect(db_path)) as connection:
        return connection.execute(sql).fetchall()


def test_nfr03_request_transaction_commit_and_rollback_boundary(env, monkeypatch):
    expected_rows, expected_status = "0", "500"
    app = env.app()
    headers = env.headers(app)
    real_add = TaskRepository.add

    def add_then_fail(self, task):
        real_add(self, task)
        raise RuntimeError("raise_after_insert")

    monkeypatch.setattr(TaskRepository, "add", add_then_fail)

    response = request(
        app,
        "POST",
        "/v1/tasks",
        json={"name": "rolled-back", "command": "echo hi"},
        headers=headers,
    )

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    result_row_count = row_count(app, TaskRow)
    assert result_row_count == int(expected_rows)  # AC-N3.1-rollback


def test_nfr03_db_failure_yields_readyz_503_without_endless_retry(env):
    max_attempts, deadline_seconds, expected_status = "1", "5", "503"
    env.db_url = f"sqlite:///{env.tmp_path / 'missing' / 'x.db'}"
    app = env.app(db_url=env.db_url)
    attempts = []
    engine = app.state.session_factory.kw["bind"]
    event.listen(engine, "do_connect", lambda *args: attempts.append(1))
    started = time.monotonic()

    response = request(app, "GET", "/readyz")

    result_elapsed_seconds = time.monotonic() - started
    result_status_code = response.status_code
    result_connect_attempts = len(attempts)
    assert result_status_code == int(expected_status)  # status-matches
    assert result_connect_attempts <= int(max_attempts)  # AC-N3.4-attempts
    assert result_elapsed_seconds < float(deadline_seconds)  # AC-N3.4-prompt


def test_nfr03_timeout_leaves_no_orphan_process(env, monkeypatch):
    command, loop_count, expected_orphans = "sleep 30", "5", "0"
    app = env.app(task_timeout="0.2")
    headers = env.headers(app)
    pids = []
    real_exec = asyncio.create_subprocess_exec

    async def recording_exec(*argv, **kwargs):
        process = await real_exec(*argv, **kwargs)
        pids.append(process.pid)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", recording_exec)

    async def scenario():
        async with serving(app) as client:
            for index in range(int(loop_count)):
                task = await client.post(
                    "/v1/tasks",
                    json={"name": f"slow-{index}", "command": command},
                    headers=headers,
                )
                task_id = task.json()["id"]
                await client.post(f"/v1/tasks/{task_id}/run", headers=headers)
                await finished_runs(client, task_id, headers)

    asyncio.run(scenario())

    def alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    assert len(pids) == int(loop_count)
    result_live_child_count = sum(alive(pid) for pid in pids)
    assert result_live_child_count == int(expected_orphans)  # AC-N3.5-none


def test_nfr03_failed_migration_rolls_back_to_previous_revision(env):
    start_revision = "v2"
    migrate("downgrade", start_revision)
    with closing(sqlite3.connect(env.db_path)) as connection, connection:
        # Not JSON, so the v3 data move raises part way through the revision.
        connection.execute(
            "INSERT INTO tasks (id, name, command, status, created_at, result_json)"
            " VALUES ('t1', 'n', 'echo', 'done', '2026-01-01', 'not json')"
        )

    with pytest.raises(exc.OperationalError):
        migrate("upgrade", "head")

    app = env.app()
    result_current_revision = schema_state.current_revision(app.state.session_factory)
    result_tables = [r[0] for r in _query(env.db_path, "SELECT name FROM sqlite_master")]
    assert result_current_revision == start_revision  # AC-N3.6-revision
    assert "task_results" not in result_tables  # AC-N3.6-no-partial
    assert _query(env.db_path, "SELECT result_json FROM tasks") == [("not json",)]


def test_nfr09_migrations_tested_on_real_sqlite_file(env):
    result_database_file_size = env.db_path.stat().st_size

    assert result_database_file_size > 0  # AC-N9.5-file
    assert _query(env.db_path, "SELECT version_num FROM alembic_version") == [("v4",)]

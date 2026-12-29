"""[FR-02] Task execution endpoints (TDD-RED).

Everything runs in process: the app is driven with
``fastapi.testclient.TestClient`` used as a context manager, so the app
lifespan (which owns the executor, SAD 2.2) is running. Commands are real
child processes. ``authorize`` is stubbed because auth belongs to FR-03.

Contract GREEN must satisfy (beyond SAD sections 2.2 and 3.3):

* ``load_settings()`` reads ``TASKQ_TASK_TIMEOUT`` (seconds, float) and
  ``TASKQ_DB_URL``; the app lifespan starts the executor.
* ``POST /v1/tasks/{id}/run`` returns ``{"run_id": str}``;
  ``task_results.id`` equals that run id.
* ``GET /v1/tasks/{id}/runs`` returns ``{"items": [...]}``, each item holding
  ``exit_code``, ``stdout_tail``, ``stderr_tail``, ``duration_ms`` and
  ``finished_at``.
* ``taskq_api.service.runner.run_command(command, timeout)`` is a coroutine.
* ``taskq_api.service.runner.TAIL_LIMIT`` is the int bound on the retained
  tail of each output stream.
* The runner and its callers reach ``asyncio.create_subprocess_exec``
  through the ``asyncio`` module, so it can be spied on.
* ``create_app`` configures log handlers on the root or a ``taskq_api``
  logger, and redaction applies to what they emit.
"""

import asyncio
import logging
import shlex
import sys
import threading
import time
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.security import SecurityScopes
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from taskq_api.api.deps import authorize
from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.errors import ConflictError
from taskq_api.models.domain import Task, TaskStatus
from taskq_api.repository.lease_repo import database_now
from taskq_api.repository.task_repo import TaskRepository
from taskq_api.repository.orm import Base
from taskq_api.repository.session import session_scope
from taskq_api.service import lease, runner

TERMINAL_STATES = {"done", "failed", "timeout", "interrupted"}
WAIT_SECONDS = 15.0
RESULT_FIELDS = [
    "exit_code",
    "stdout_tail",
    "stderr_tail",
    "duration_ms",
    "finished_at",
]


class Harness:
    """One isolated app, database and client."""

    def __init__(self, app, engine, client):
        self.app = app
        self.engine = engine
        self.client = client
        self.seen_scopes = []

    def seed(self, command):
        """Insert a pending task directly, bypassing input validation."""
        task_id = str(uuid.uuid4())
        with self.engine.begin() as connection:
            connection.execute(
                insert(Base.metadata.tables["tasks"]).values(
                    id=task_id,
                    name=f"seed-{task_id}",
                    command=command,
                    status="pending",
                    created_at=datetime.now(timezone.utc),
                )
            )
        return task_id

    def status(self, task_id):
        tasks = Base.metadata.tables["tasks"]
        statement = select(tasks.c.status).where(tasks.c.id == task_id)
        with self.engine.connect() as connection:
            return connection.execute(statement).scalar_one()

    def results(self, task_id):
        table = Base.metadata.tables["task_results"]
        statement = (
            select(table)
            .where(table.c.task_id == task_id)
            .order_by(table.c.finished_at)
        )
        with self.engine.connect() as connection:
            return [dict(row) for row in connection.execute(statement).mappings()]

    def start(self, task_id):
        return self.client.post(f"/v1/tasks/{task_id}/run")

    def wait(self, task_id):
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            current = self.status(task_id)
            if current in TERMINAL_STATES:
                return current
            time.sleep(0.02)
        pytest.fail(f"task {task_id} did not finish within {WAIT_SECONDS}s")

    def run_to_end(self, task_id):
        response = self.start(task_id)
        assert response.status_code == 202, response.text
        self.wait(task_id)
        return response.json()["run_id"]

    def execute(self, command):
        """Seed, run and return the single persisted result row."""
        task_id = self.seed(command)
        self.run_to_end(task_id)
        rows = self.results(task_id)
        assert len(rows) == 1
        return rows[0]


@pytest.fixture
def make_harness(tmp_path, monkeypatch):
    opened = []

    def build(task_timeout="10"):
        db_url = f"sqlite:///{tmp_path / 'fr02.db'}"
        monkeypatch.setenv("TASKQ_DB_URL", db_url)
        monkeypatch.setenv("TASKQ_TASK_TIMEOUT", task_timeout)
        monkeypatch.chdir(tmp_path)
        engine = create_engine(db_url)
        Base.metadata.create_all(engine)
        app = create_app(load_settings())
        client = TestClient(app, raise_server_exceptions=False)
        instance = Harness(app, engine, client)

        def stub_authorize(security_scopes: SecurityScopes):
            instance.seen_scopes.append(list(security_scopes.scopes))

        app.dependency_overrides[authorize] = stub_authorize
        client.__enter__()
        opened.append(instance)
        return instance

    yield build
    for instance in opened:
        instance.client.__exit__(None, None, None)
        instance.engine.dispose()


@pytest.fixture
def harness(make_harness):
    return make_harness()


@pytest.fixture
def spawns(monkeypatch):
    """Record every child process spawn while still performing it."""
    calls = {"exec": [], "shell": []}
    real_exec = asyncio.create_subprocess_exec
    real_shell = asyncio.create_subprocess_shell

    async def spy_exec(*args, **kwargs):
        calls["exec"].append((args, kwargs))
        return await real_exec(*args, **kwargs)

    async def spy_shell(*args, **kwargs):
        calls["shell"].append((args, kwargs))
        return await real_shell(*args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy_exec)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", spy_shell)
    return calls


def _app_log_handlers():
    loggers = [logging.getLogger()] + [
        logging.getLogger(name)
        for name in list(logging.root.manager.loggerDict)
        if name == "taskq_api" or name.startswith("taskq_api.")
    ]
    return {
        handler
        for logger in loggers
        for handler in logger.handlers
        if not type(handler).__module__.startswith("_pytest")
    }


def _capture_app_logs(monkeypatch):
    """Collect what the app's configured handlers emit, after their filters."""
    emitted = []
    handlers = _app_log_handlers()
    assert handlers, "the app configured no log handler"
    for handler in handlers:

        def record_emit(record, handler=handler):
            emitted.append(handler.format(record))

        monkeypatch.setattr(handler, "emit", record_emit)
    return emitted


def test_fr02_run_returns_202_with_run_id(harness):
    command, expected_status = "echo hi", "202"
    task_id = harness.seed(command)

    response = harness.start(task_id)
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_run_id = response.json()["run_id"]
    assert len(result_run_id) > 0  # AC-2.1-run-id
    assert harness.seen_scopes == [["write"]]
    harness.wait(task_id)


def test_fr02_runner_uses_create_subprocess_exec_with_shlex_args_no_shell(spawns):
    command, expected_argc, expected_shell = "echo 'a b' c", "3", "False"

    asyncio.run(runner.run_command(command, 5.0))

    assert len(spawns["exec"]) == 1
    args, kwargs = spawns["exec"][0]
    result_argv = list(args)
    assert len(result_argv) == int(expected_argc)  # AC-2.2-argv
    assert result_argv == ["echo", "a b", "c"]
    result_used_shell = bool(spawns["shell"]) or bool(kwargs.get("shell"))
    assert result_used_shell == (expected_shell == "True")  # AC-2.2-no-shell


def test_fr02_runner_applies_task_timeout_setting(make_harness):
    command, task_timeout, expected_state = "sleep 5", "0.2", "timeout"
    harness = make_harness(task_timeout=task_timeout)
    task_id = harness.seed(command)

    harness.run_to_end(task_id)

    result_task_status = harness.status(task_id)
    assert result_task_status == expected_state  # AC-2.2-timeout
    result_duration_ms = harness.results(task_id)[0]["duration_ms"]
    assert result_duration_ms < 5000  # AC-2.2-bounded
    assert result_duration_ms >= 150


def test_fr02_state_pending_running_done(harness):
    command, initial_state, expected_state = "true", "pending", "done"
    task_id = harness.seed(command)
    result_state_history = [harness.status(task_id)]

    def on_commit(connection):
        # Read on the committing connection, so no transition can be missed.
        row = connection.connection.dbapi_connection.execute(
            "SELECT status FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if row and row[0] != result_state_history[-1]:
            result_state_history.append(row[0])

    event.listen(Engine, "commit", on_commit)
    try:
        harness.run_to_end(task_id)
    finally:
        event.remove(Engine, "commit", on_commit)

    # AC-2.3-done
    assert result_state_history == [initial_state, "running", expected_state]


def test_fr02_state_running_to_failed_on_nonzero_exit(harness):
    command, expected_state, expected_exit = "false", "failed", "1"
    task_id = harness.seed(command)

    harness.run_to_end(task_id)

    result_task_status = harness.status(task_id)
    assert result_task_status == expected_state  # AC-2.3-failed
    result_exit_code = harness.results(task_id)[0]["exit_code"]
    assert result_exit_code == int(expected_exit)  # AC-2.3-exit


def test_fr02_state_running_to_timeout(make_harness):
    command, task_timeout, expected_state = "sleep 5", "0.2", "timeout"
    harness = make_harness(task_timeout=task_timeout)
    task_id = harness.seed(command)

    harness.run_to_end(task_id)

    result_task_status = harness.status(task_id)
    assert result_task_status == expected_state  # AC-2.3-timeout


def test_fr02_run_result_persisted_to_task_results(harness):
    command, expected_exit, expected_tail = "echo hi", "0", "hi"
    task_id = harness.seed(command)

    run_id = harness.run_to_end(task_id)

    rows = harness.results(task_id)
    assert len(rows) == 1
    result_row = rows[0]
    result_exit_code = result_row["exit_code"]
    assert result_exit_code == int(expected_exit)  # AC-2.4-exit
    result_stdout_tail = result_row["stdout_tail"]
    assert expected_tail in result_stdout_tail  # AC-2.4-tail
    # AC-2.4-columns
    assert all(
        k in result_row
        for k in ["exit_code", "stdout_tail", "stderr_tail", "duration_ms", "finished_at"]
    )
    assert result_row["id"] == run_id
    assert result_row["stderr_tail"] == ""
    assert result_row["duration_ms"] >= 0
    assert result_row["finished_at"] is not None


def test_fr02_list_runs_returns_history_newest_first(harness):
    run_count, command, expected_status = "3", "true", "200"
    task_id = harness.seed(command)
    for _ in range(int(run_count)):
        harness.run_to_end(task_id)

    response = harness.client.get(f"/v1/tasks/{task_id}/runs")
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_runs = response.json()["items"]
    assert len(result_runs) == int(run_count)  # AC-2.5-count
    result_finished_at_list = [run["finished_at"] for run in result_runs]
    # AC-2.5-order
    assert result_finished_at_list == sorted(result_finished_at_list, reverse=True)
    assert len(set(result_finished_at_list)) == int(run_count)
    assert all(field in result_runs[0] for field in RESULT_FIELDS)
    assert harness.seen_scopes[-1] == ["read"]


def test_fr02_timed_out_task_reads_200_with_status_timeout(make_harness):
    command, task_timeout = "sleep 5", "0.2"
    expected_status, expected_state = "200", "timeout"
    harness = make_harness(task_timeout=task_timeout)
    task_id = harness.seed(command)
    harness.run_to_end(task_id)

    response = harness.client.get(f"/v1/tasks/{task_id}")
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_task_status = response.json()["status"]
    assert result_task_status == expected_state  # AC-2.6-state


def test_fr02_run_unknown_task_returns_404(harness, spawns):
    task_id = "00000000-0000-0000-0000-000000000000"
    expected_status = "404"

    response = harness.start(task_id)
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    assert response.json()["type"] == "/errors/not-found"
    assert harness.seen_scopes == [["write"]]
    time.sleep(0.2)  # give a wrongly queued job the chance to spawn
    result_spawn_count = len(spawns["exec"]) + len(spawns["shell"])
    assert result_spawn_count == 0  # AC-2.1-no-spawn


def test_fr02_concurrent_run_requests_single_reservation(harness, spawns):
    command, concurrent_requests = "sleep 1", "10"
    expected_accepted, expected_conflicts = "1", "9"
    task_id = harness.seed(command)
    barrier = threading.Barrier(int(concurrent_requests))
    codes = []

    def request_run():
        barrier.wait(timeout=WAIT_SECONDS)
        codes.append(harness.start(task_id).status_code)

    threads = [
        threading.Thread(target=request_run)
        for _ in range(int(concurrent_requests))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=WAIT_SECONDS)

    result_accepted_count = codes.count(202)
    assert result_accepted_count == int(expected_accepted)  # NP13-one-accepted
    result_conflict_count = codes.count(409)
    assert result_conflict_count == int(expected_conflicts)  # NP13-conflicts
    harness.wait(task_id)
    result_spawn_count = len(spawns["exec"])
    assert result_spawn_count == 1  # NP13-one-spawn


def test_fr02_rerun_after_finished_task_is_accepted(harness):
    command, prior_state, expected_status = "true", "done", "202"
    task_id = harness.seed(command)
    harness.run_to_end(task_id)
    assert harness.status(task_id) == prior_state

    response = harness.start(task_id)
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    harness.wait(task_id)
    result_history_count = len(harness.results(task_id))
    assert result_history_count == 2  # AC-2.3-rerun


def test_sec_t05_shell_metacharacters_not_interpreted(harness, tmp_path):
    command, marker_name = "echo hi && touch pwned", "pwned"
    expected_exists = "False"

    row = harness.execute(command)

    result_marker_exists = (tmp_path / marker_name).exists()
    assert result_marker_exists == (expected_exists == "True")  # T-05-no-marker
    result_stdout_tail = row["stdout_tail"]
    assert "&&" in result_stdout_tail  # T-05-literal


def test_sec_t07_child_env_excludes_taskq_settings(harness, monkeypatch):
    command = (
        "awk 'BEGIN{print ENVIRON[ARGV[1]] ENVIRON[ARGV[2]] ENVIRON[ARGV[3]]}' "
        "T07_MARKER TASKQ_DB_URL TASKQ_T07_SENTINEL"
    )
    marker_value = "t07-marker-visible"
    db_url_value = "sqlite:///sentinel.db"
    sentinel_value = "t07-secret-sentinel"
    monkeypatch.setenv("T07_MARKER", marker_value)
    monkeypatch.setenv("TASKQ_DB_URL", db_url_value)
    monkeypatch.setenv("TASKQ_T07_SENTINEL", sentinel_value)

    result_stdout_tail = harness.execute(command)["stdout_tail"]

    assert marker_value in result_stdout_tail  # T-07-output-captured
    assert db_url_value not in result_stdout_tail  # T-07-db-url-absent
    assert sentinel_value not in result_stdout_tail  # T-07-sentinel-absent


def test_sec_t11_secret_lines_redacted(harness, monkeypatch):
    output_line, expected_line = "token=abc123secret", "[REDACTED]"
    emitted = _capture_app_logs(monkeypatch)

    row = harness.execute(f"echo {output_line}")
    logging.getLogger("taskq_api.test_probe").error(output_line)

    result_persisted_line = row["stdout_tail"].strip()
    assert result_persisted_line == expected_line  # T-11-redacted
    result_log_text = "\n".join(emitted)
    assert expected_line in result_log_text
    assert output_line not in result_log_text  # T-11-not-logged


def test_fr02_driver_qualified_db_url_redacted_in_tail_and_logs(harness, monkeypatch):
    output_line = "postgresql+pg8000://user:s3cretpw@db.example/taskq"
    db_password, expected_line = "s3cretpw", "[REDACTED]"
    emitted = _capture_app_logs(monkeypatch)

    row = harness.execute(f"echo {output_line}")
    logging.getLogger("taskq_api.test_probe").error(output_line)

    result_stdout_tail = row["stdout_tail"]
    result_persisted_line = result_stdout_tail.strip()
    assert result_persisted_line == expected_line  # N4-driver-url-tail
    result_log_text = "\n".join(emitted)
    assert expected_line in result_log_text  # N4-driver-url-log-marker
    assert db_password not in result_stdout_tail  # N4-driver-url-no-password-tail
    assert db_password not in result_log_text  # N4-driver-url-no-password-log


def test_fr02_oversize_output_tail_is_bounded(harness):
    line_count, last_line = "200000", "line-199999"
    command = f"awk 'BEGIN{{for (i = 0; i < {line_count}; i++) print \"line-\" i}}'"
    result_emitted_length = sum(
        len(f"line-{index}\n") for index in range(int(line_count))
    )

    result_stdout_tail = harness.execute(command)["stdout_tail"]

    assert len(result_stdout_tail) < result_emitted_length  # T-06-tail-bounded
    assert last_line in result_stdout_tail  # T-06-tail-end-kept
    assert len(result_stdout_tail) <= runner.TAIL_LIMIT


def _long_secret_command(secret_prefix, fill_char, fill_count, suffix):
    """awk program printing the prefix, ``fill_count`` fill chars and suffix."""
    return (
        "awk 'BEGIN{"
        f'printf "{secret_prefix}"\n'
        f'for (i = 0; i < {fill_count}; i++) printf "{fill_char}"\n'
        f'printf "{suffix}"'
        "}'"
    )


def test_fr02_truncation_drops_leading_partial_secret_line(harness):
    secret_prefix, fill_char, fill_multiple = "token=", "Z", "2"
    secret_fragment, next_line = "ZZZZ", "after-cut"
    command = _long_secret_command(
        secret_prefix,
        fill_char,
        int(fill_multiple) * runner.TAIL_LIMIT,
        f"\\n{next_line}\\n",
    )

    result_stdout_tail = harness.execute(command)["stdout_tail"]

    assert secret_fragment not in result_stdout_tail  # T-11-cut-no-fragment
    assert next_line in result_stdout_tail  # T-11-cut-next-line-kept


def test_fr02_truncated_single_long_line_stored_as_redacted(harness):
    secret_prefix, fill_char, fill_multiple = "token=", "Z", "2"
    secret_fragment, expected_line = "ZZZZ", "[REDACTED]"
    command = _long_secret_command(
        secret_prefix, fill_char, int(fill_multiple) * runner.TAIL_LIMIT, ""
    )

    result_stdout_tail = harness.execute(command)["stdout_tail"]

    assert secret_fragment not in result_stdout_tail  # T-11-cut-no-fragment
    assert result_stdout_tail == expected_line  # T-11-cut-whole-redacted


def test_fr02_stderr_secret_line_redacted(harness):
    command = "ls token=errsecret123 taskq-plain-missing"
    secret_value, plain_fragment = "errsecret123", "taskq-plain-missing"
    expected_line = "[REDACTED]"

    result_stderr_tail = harness.execute(command)["stderr_tail"]

    assert expected_line in result_stderr_tail  # N4-stderr-redacted
    assert secret_value not in result_stderr_tail  # N4-stderr-no-secret
    assert plain_fragment in result_stderr_tail  # N4-stderr-plain-kept


def test_fr02_unspawnable_command_marks_task_failed(harness):
    task_id = harness.seed("taskq-no-such-program")

    harness.run_to_end(task_id)

    assert harness.status(task_id) == "failed"
    assert harness.results(task_id) == []
    # the reservation was released, so the task can be run again
    harness.run_to_end(task_id)


def test_fr02_failed_status_write_is_logged_and_worker_survives(harness, monkeypatch):
    emitted = _capture_app_logs(monkeypatch)
    task_id = harness.seed("taskq-no-such-program")

    def broken_finish(*args, **kwargs):
        raise RuntimeError("status store unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(TaskRepository, "finish", broken_finish)
        assert harness.start(task_id).status_code == 202
        expected = f"status write failed task_id={task_id}"
        deadline = time.monotonic() + WAIT_SECONDS
        while not any(expected in line for line in emitted):
            assert time.monotonic() < deadline, "failure was not logged"
            time.sleep(0.02)

    assert harness.status(task_id) == "running"
    assert harness.execute("true")["exit_code"] == 0


def test_fr02_stale_reservation_spawns_nothing(harness, spawns):
    task_id = harness.seed("true")

    asyncio.run(harness.app.state.executor._execute(task_id, "stale-run-id"))

    assert spawns["exec"] == []
    assert harness.status(task_id) == "pending"
    assert harness.results(task_id) == []


def test_fr02_task_repository_add_list_and_delete(harness):
    factory = harness.app.state.session_factory
    task = Task(
        id=str(uuid.uuid4()),
        name="repo-task",
        command="true",
        status=TaskStatus.PENDING,
        created_at=datetime.now(timezone.utc),
    )
    with session_scope(factory) as uow:
        uow.tasks.add(task)
    with pytest.raises(ConflictError), session_scope(factory) as uow:
        uow.tasks.add(task)

    with session_scope(factory) as uow:
        first = uow.tasks.list_after(TaskStatus.PENDING, None, 10)
        assert [item.id for item in first] == [task.id]
        key = (first[0].created_at, first[0].id)
        assert uow.tasks.list_after(None, key, 10) == []
        assert uow.tasks.delete(task.id) is True
        assert uow.tasks.delete(task.id) is False
        assert uow.tasks.get(task.id) is None


def test_fr02_nul_bytes_in_output_are_replaced():
    """A NUL cannot be stored: PostgreSQL text rejects it and SQLite's JSON
    functions (seen on 3.40.1) cut the value there, losing data on downgrade."""
    script = "import os; os.write(1, b'ab\\x00cd'); os.write(2, b'\\x00')"

    result = asyncio.run(
        runner.run_command(shlex.join([sys.executable, "-c", script]), 30.0)
    )

    assert result.stdout_tail == "ab\ufffdcd"
    assert result.stderr_tail == "\ufffd"


def _reserve_for_another_process(harness, task_id, lease_until):
    """Leave the task held by a run no executor here knows."""
    tasks = Base.metadata.tables["tasks"]
    with harness.engine.begin() as connection:
        connection.execute(
            tasks.update()
            .where(tasks.c.id == task_id)
            .values(status="running", active_run_id="gone", lease_until=lease_until)
        )


def _lease_of(harness, task_id):
    tasks = Base.metadata.tables["tasks"]
    statement = select(tasks.c.lease_until).where(tasks.c.id == task_id)
    with harness.engine.connect() as connection:
        return connection.execute(statement).scalar_one()


def test_fr02_expired_reservation_can_be_run_again(harness):
    command = "true"
    lease_until = "0"
    expected_status = "202"
    expected_state = "done"
    task_id = harness.seed(command)
    _reserve_for_another_process(harness, task_id, float(lease_until))

    response = harness.start(task_id)
    result_status_code = response.status_code
    result_task_status = harness.wait(task_id)

    assert result_status_code == int(expected_status)  # status-matches
    assert result_task_status == expected_state  # AC-2.7-state
    assert [row["id"] for row in harness.results(task_id)] == [
        response.json()["run_id"]
    ]


def test_fr02_unexpired_reservation_still_conflicts(harness, spawns):
    command = "true"
    lease_seconds_left = "3600"
    expected_status = "409"
    task_id = harness.seed(command)
    _reserve_for_another_process(
        harness, task_id, time.time() + float(lease_seconds_left)
    )

    result_status_code = harness.start(task_id).status_code
    result_spawn_count = len(spawns["exec"])

    assert result_status_code == int(expected_status)  # status-matches
    assert result_spawn_count == 0  # AC-2.7-no-spawn


def test_fr02_lease_is_renewed_while_the_run_lasts(make_harness, monkeypatch):
    command = "sleep 1"
    renew_every = "0.05"
    monkeypatch.setattr(lease, "RENEW_EVERY", float(renew_every))
    harness = make_harness()
    task_id = harness.seed(command)

    assert harness.start(task_id).status_code == 202
    time.sleep(0.2)
    result_first_lease = _lease_of(harness, task_id)
    time.sleep(0.3)
    result_second_lease = _lease_of(harness, task_id)
    assert harness.wait(task_id) == "done"
    result_final_lease = _lease_of(harness, task_id)

    assert result_second_lease > result_first_lease  # AC-2.7-renewed
    assert result_final_lease is None  # AC-2.7-cleared


def test_fr02_lease_times_come_from_the_database_clock():
    db_url = "postgresql+pg8000://u:p@db.invalid/taskq"
    clock_call = "clock_timestamp()"
    with Session(create_engine(db_url)) as session:
        statement = select(database_now(session))

        result_sql = str(statement.compile(session.get_bind()))

    assert clock_call in result_sql  # AC-2.7-db-clock

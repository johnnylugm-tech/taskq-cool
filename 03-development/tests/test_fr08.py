"""[FR-08] Asynchronous executor (TDD-RED).

Everything runs in process: the real app, its lifespan and real child
processes, on a private SQLite file under ``tmp_path``. Spawns are observed
through a pass-through wrapper around ``asyncio.create_subprocess_exec``.

Contract GREEN must satisfy (SAD sections 2.2, 3.1 and 3.3):

* ``load_settings`` reads ``TASKQ_MAX_CONCURRENT`` into
  ``Settings.max_concurrent`` and ``TASKQ_DRAIN_TIMEOUT`` into
  ``Settings.drain_timeout``; ``create_app`` passes both to the executor.
* ``Executor.drain()`` is a coroutine: it refuses new runs, waits for running
  and queued runs up to the drain timeout, then cancels the workers and marks
  what is left ``interrupted``. It is safe to await before lifespan shutdown,
  and lifespan shutdown drains in the same way.
"""

import asyncio
import signal
import os
import subprocess
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import create_engine, func, select

from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.models.domain import Scope, Task, TaskStatus
from taskq_api.repository.orm import Base, TaskResultRow, TaskRow
from taskq_api.repository.result_repo import ResultRepository
from taskq_api.repository.session import session_scope
from taskq_api.service import auth
from taskq_api.service.runner import run_command

WAIT_LIMIT = 10.0


async def _eventually(predicate, what):
    """Poll until ``predicate`` holds; fail instead of hanging."""
    deadline = time.monotonic() + WAIT_LIMIT
    while not predicate():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        await asyncio.sleep(0.02)


def _pid_alive(pid):
    """True while the pid exists; an unreaped zombie also counts."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _group_members(pgid):
    """Pids of the non-zombie processes in the process group ``pgid``."""
    listing = subprocess.run(
        ["ps", "-A", "-o", "pid=,pgid=,stat="],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    rows = (line.split() for line in listing.splitlines())
    return {
        int(pid)
        for pid, group, state in rows
        if int(group) == pgid and not state.startswith("Z")
    }


class Spawns:
    """Every child the code under test started."""

    def __init__(self):
        self.processes = []
        self.argvs = []
        self.peak_running = 0

    def record(self, argv, process):
        self.argvs.append(argv)
        self.processes.append(process)
        self.peak_running = max(self.peak_running, self.live_count())

    def live_count(self):
        return sum(process.returncode is None for process in self.processes)


@pytest.fixture
def spawns(monkeypatch):
    recorded = Spawns()
    real_exec = asyncio.create_subprocess_exec

    async def recording_exec(*argv, **kwargs):
        process = await real_exec(*argv, **kwargs)
        recorded.record(argv, process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", recording_exec)
    return recorded


class Env:
    """One SQLite file with the schema, and the apps opened on it."""

    def __init__(self, tmp_path, monkeypatch):
        self._monkeypatch = monkeypatch
        self._apps = []
        self.db_url = f"sqlite:///{tmp_path / 'fr08.db'}"
        monkeypatch.setenv("TASKQ_DB_URL", self.db_url)
        monkeypatch.setenv("TASKQ_RATE_BURST", "1000")
        monkeypatch.chdir(tmp_path)
        engine = create_engine(self.db_url)
        Base.metadata.create_all(engine)
        engine.dispose()

    def app(self, max_concurrent="4", drain_timeout="5", task_timeout="60"):
        self._monkeypatch.setenv("TASKQ_MAX_CONCURRENT", max_concurrent)
        self._monkeypatch.setenv("TASKQ_DRAIN_TIMEOUT", drain_timeout)
        self._monkeypatch.setenv("TASKQ_TASK_TIMEOUT", task_timeout)
        app = create_app(load_settings())
        self._apps.append(app)
        # The scenarios below depend on these limits actually being honoured.
        assert app.state.settings.max_concurrent == int(max_concurrent)
        assert app.state.settings.drain_timeout == float(drain_timeout)
        return app

    def close(self):
        for app in self._apps:
            app.state.session_factory.kw["bind"].dispose()


@pytest.fixture
def env(tmp_path, monkeypatch):
    environment = Env(tmp_path, monkeypatch)
    yield environment
    environment.close()


@asynccontextmanager
async def _serving(app):
    """Run the lifespan around an admin client; leaving it is shutdown."""
    with session_scope(app.state.session_factory) as uow:
        key = auth.create_key(uow, Scope.ADMIN)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test",
            headers={"X-API-Key": key},
        ) as client:
            yield client


def _seed(app, command):
    """Insert a pending task directly, bypassing input validation."""
    task_id = str(uuid.uuid4())
    with session_scope(app.state.session_factory) as uow:
        uow.tasks.add(
            Task(
                id=task_id,
                name=f"task-{task_id}",
                command=command,
                status=TaskStatus.PENDING,
                created_at=datetime.now(timezone.utc),
            )
        )
    return task_id


async def _run(client, task_id):
    response = await client.post(f"/v1/tasks/{task_id}/run")
    assert response.status_code == 202, response.text


def _row(app, task_id):
    with app.state.session_factory() as session:
        return session.get(TaskRow, task_id)


def _status(app, task_id):
    return _row(app, task_id).status


def _count(app, model, *conditions):
    statement = select(func.count()).select_from(model).where(*conditions)
    with app.state.session_factory() as session:
        return session.scalar(statement)


def test_fr08_shutdown_drains_running_tasks_within_timeout(env, spawns):
    command, drain_timeout, expected_state = "sleep 0.3", "5", "done"
    app = env.app(drain_timeout=drain_timeout)

    async def scenario():
        async with _serving(app) as client:
            task_id = _seed(app, command)
            await _run(client, task_id)
            await _eventually(lambda: spawns.processes, "the child to start")
        return task_id

    task_id = asyncio.run(scenario())

    result_task_status = _status(app, task_id)
    # AC-8.1-done
    assert result_task_status == expected_state
    assert spawns.processes[0].returncode == 0
    assert _count(app, TaskResultRow, TaskResultRow.task_id == task_id) == 1


def test_fr08_drain_timeout_marks_task_interrupted(env, spawns):
    command, drain_timeout, expected_state = "sleep 30", "0.2", "interrupted"
    queued_extra, max_concurrent = "1", "1"
    app = env.app(max_concurrent=max_concurrent, drain_timeout=drain_timeout)

    async def scenario():
        async with _serving(app) as client:
            task_ids = [_seed(app, command) for _ in range(1 + int(queued_extra))]
            for task_id in task_ids:
                await _run(client, task_id)
            await _eventually(lambda: spawns.processes, "the child to start")
            started = time.monotonic()
        return task_ids, time.monotonic() - started

    task_ids, shutdown_seconds = asyncio.run(scenario())

    result_task_statuses = [_status(app, task_id) for task_id in task_ids]
    # AC-8.1-interrupted
    assert all(s == expected_state for s in result_task_statuses)
    result_live_child_count = sum(_pid_alive(p.pid) for p in spawns.processes)
    # AC-8.1-no-child
    assert result_live_child_count == 0
    assert len(spawns.processes) == 1, "the queued run must never be spawned"
    assert all(_row(app, task_id).active_run_id is None for task_id in task_ids)
    assert float(drain_timeout) <= shutdown_seconds < WAIT_LIMIT


def test_fr08_concurrency_capped_and_excess_tasks_queued(env, spawns, monkeypatch):
    max_concurrent, submitted, command = "2", "6", "sleep 0.3"
    app = env.app(max_concurrent=max_concurrent)
    # Children are held stopped while the pool is inspected, so no run can
    # finish early however long the submissions take on a slow machine.
    released = False
    recording_exec = asyncio.create_subprocess_exec

    async def held_exec(*argv, **kwargs):
        process = await recording_exec(*argv, **kwargs)
        if not released:
            os.kill(process.pid, signal.SIGSTOP)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", held_exec)

    async def scenario():
        nonlocal released
        async with _serving(app) as client:
            task_ids = [_seed(app, command) for _ in range(int(submitted))]
            await asyncio.sleep(0.05)  # let the workers come up first
            coroutines_before = len(asyncio.all_tasks())
            for task_id in task_ids:
                await _run(client, task_id)
            # Waiting runs sit in the queue; none gets a coroutine of its own.
            await _eventually(
                lambda: spawns.live_count() == int(max_concurrent), "a full pool"
            )
            waiting = [t for t in task_ids if _status(app, t) == "pending"]
            assert len(waiting) == int(submitted) - int(max_concurrent)
            growth = len(asyncio.all_tasks()) - coroutines_before
            # Each running child may own a few reader tasks; queued runs none.
            assert growth <= 4 * int(max_concurrent)
            released = True
            for process in spawns.processes:
                os.kill(process.pid, signal.SIGCONT)
            await _eventually(
                lambda: all(_status(app, t) == "done" for t in task_ids),
                "every run to finish",
            )
        return task_ids

    task_ids = asyncio.run(scenario())

    result_peak_running = spawns.peak_running
    # AC-8.2-peak
    assert result_peak_running == int(max_concurrent)
    result_done_count = sum(_status(app, t) == "done" for t in task_ids)
    # AC-8.2-all
    assert result_done_count == int(submitted)


def test_fr08_timeout_kills_and_reaps_subprocess(spawns):
    command, task_timeout, expected_alive = "sleep 30", "0.2", "False"

    result = asyncio.run(run_command(command, float(task_timeout)))

    assert result.timed_out
    result_pid_alive = _pid_alive(spawns.processes[0].pid)
    # AC-8.3-dead
    assert result_pid_alive == (expected_alive == "True")
    result_returncode = spawns.processes[0].returncode
    # AC-8.3-reaped
    assert result_returncode is not None and result_returncode != 0


def test_fr08_cancelled_error_propagates_from_runner(spawns):
    command, cancel_after_seconds = "sleep 30", "0.1"
    expected_raised = "CancelledError"

    async def scenario():
        running = asyncio.create_task(run_command(command, 60.0))
        await _eventually(lambda: spawns.processes, "the child to start")
        await asyncio.sleep(float(cancel_after_seconds))
        running.cancel()
        try:
            await running
        except asyncio.CancelledError as exc:
            return type(exc).__name__
        return "returned normally"

    result_raised = asyncio.run(scenario())

    # AC-8.4-raised
    assert result_raised == expected_raised
    result_pid_alive = _pid_alive(spawns.processes[0].pid)
    # AC-8.4-dead
    assert result_pid_alive == False  # noqa: E712


def test_sec_t06_timeout_kills_process_group(spawns):
    command, task_timeout, expected_alive = "sh -c 'sleep 30 & wait'", "0.2", "0"

    async def scenario():
        running = asyncio.create_task(run_command(command, float(task_timeout)))
        await _eventually(lambda: spawns.processes, "the child to start")
        child_pid = spawns.processes[0].pid
        grandchildren = set()
        while not running.done():
            members = await asyncio.to_thread(_group_members, child_pid)
            grandchildren |= members - {child_pid}
            await asyncio.sleep(0.01)
        result = await asyncio.wait_for(running, WAIT_LIMIT)
        # The orphan is reaped by init, shortly after the kill.
        await _eventually(
            lambda: not any(_pid_alive(pid) for pid in grandchildren),
            "the grandchild to die",
        )
        return result, child_pid, grandchildren

    result, child_pid, grandchildren = asyncio.run(scenario())

    assert spawns.argvs[0] == ("sh", "-c", "sleep 30 & wait")
    assert result.timed_out
    assert grandchildren, "the grandchild pid was never recorded"
    result_live_descendants = len(_group_members(child_pid)) + sum(
        _pid_alive(pid) for pid in grandchildren
    )
    # T-06-group
    assert result_live_descendants == int(expected_alive)
    assert not _pid_alive(child_pid)


def test_fr08_submit_after_drain_returns_503_and_marks_interrupted(env, spawns):
    command, expected_status, expected_state = "true", "503", "interrupted"
    app = env.app()

    async def scenario():
        async with _serving(app) as client:
            task_id = _seed(app, command)
            # drain_state="started"
            await app.state.executor.drain()
            response = await client.post(f"/v1/tasks/{task_id}/run")
        return task_id, response

    task_id, response = asyncio.run(scenario())

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status)
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"] == "/errors/not-ready"
    result_task_status = _status(app, task_id)
    # AC-8.1-refused
    assert result_task_status == expected_state
    assert _row(app, task_id).active_run_id is None
    assert spawns.processes == []


async def _run_pair(app, first_command, second_command):
    """Queue two runs and return both final statuses."""
    async with _serving(app) as client:
        first = _seed(app, first_command)
        second = _seed(app, second_command)
        await _run(client, first)
        await _run(client, second)
        unfinished = {"pending", "running"}
        await _eventually(
            lambda: not unfinished & {_status(app, first), _status(app, second)},
            "both runs to finish",
        )
        return _status(app, first), _status(app, second)


def test_fr08_job_error_marks_failed_and_worker_continues(env, monkeypatch):
    max_concurrent, submitted = "1", "2"
    expected_first, expected_second = "failed", "done"
    app = env.app(max_concurrent=max_concurrent)
    real_add = ResultRepository.add
    inserts = []

    def add_raising_once(repository, run):
        inserts.append(run.task_id)
        if len(inserts) == 1:
            raise RuntimeError("injected: result_insert_raises_once")
        real_add(repository, run)

    monkeypatch.setattr(ResultRepository, "add", add_raising_once)

    result_first_status, result_second_status = asyncio.run(
        _run_pair(app, "true", "true")
    )

    assert len(inserts) == int(submitted)
    # AC-8.4-first
    assert result_first_status == expected_first
    # AC-8.4-second
    assert result_second_status == expected_second


def test_fr08_unbalanced_quote_marks_failed_and_worker_continues(env):
    bad_command, next_command = "echo 'unterminated", "true"
    max_concurrent = "1"
    expected_first, expected_second = "failed", "done"
    app = env.app(max_concurrent=max_concurrent)

    result_first_status, result_second_status = asyncio.run(
        _run_pair(app, bad_command, next_command)
    )

    # SAD33-bad-command-first
    assert result_first_status == expected_first
    # SAD33-bad-command-second
    assert result_second_status == expected_second


def test_fr08_missing_executable_marks_failed_and_worker_continues(env):
    bad_command, next_command = "taskq-no-such-binary-xyz", "true"
    max_concurrent = "1"
    expected_first, expected_second = "failed", "done"
    app = env.app(max_concurrent=max_concurrent)

    result_first_status, result_second_status = asyncio.run(
        _run_pair(app, bad_command, next_command)
    )

    # SAD33-bad-command-first
    assert result_first_status == expected_first
    # SAD33-bad-command-second
    assert result_second_status == expected_second


def test_fr08_delete_running_task_discards_result(env, spawns):
    command, expected_status, expected_rows = "sleep 0.5", "204", "0"
    app = env.app()

    async def scenario():
        async with _serving(app) as client:
            task_id = _seed(app, command)
            await _run(client, task_id)
            await _eventually(
                lambda: spawns.processes and _status(app, task_id) == "running",
                "the task to run",
            )
            response = await client.delete(f"/v1/tasks/{task_id}")
            # Returns once the worker has finished the job.
            await app.state.executor.drain()
        return task_id, response

    task_id, response = asyncio.run(scenario())

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status)
    assert spawns.processes[0].returncode == 0, "the job did not run to its end"
    result_task_rows = _count(app, TaskRow, TaskRow.id == task_id)
    # SAD33-delete-no-task
    assert result_task_rows == int(expected_rows)
    result_result_rows = _count(app, TaskResultRow, TaskResultRow.task_id == task_id)
    # SAD33-delete-no-result
    assert result_result_rows == int(expected_rows)


def test_fr08_delete_queued_task_skips_claim(env, spawns):
    blocker_command, command = "sleep 0.5", "true"
    max_concurrent, expected_status, expected_spawns = "1", "204", "1"
    app = env.app(max_concurrent=max_concurrent)

    async def scenario():
        async with _serving(app) as client:
            blocker = _seed(app, blocker_command)
            queued = _seed(app, command)
            await _run(client, blocker)
            await _run(client, queued)
            await _eventually(lambda: spawns.processes, "the blocker to start")
            assert _status(app, queued) == "pending"
            response = await client.delete(f"/v1/tasks/{queued}")
            await app.state.executor.drain()
        return blocker, queued, response

    blocker, queued, response = asyncio.run(scenario())

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status)
    result_spawn_count = len(spawns.processes)
    # SAD33-delete-skip-claim
    assert result_spawn_count == int(expected_spawns)
    assert spawns.argvs[0] == ("sleep", "0.5")
    assert _status(app, blocker) == "done"
    assert _count(app, TaskRow, TaskRow.id == queued) == 0
    assert _count(app, TaskResultRow, TaskResultRow.task_id == queued) == 0


def test_fr08_workers_run_inside_a_task_group(env, spawns, monkeypatch):
    # SPEC.md#L147: background execution is managed by asyncio.TaskGroup.
    max_concurrent = 2
    grouped = []

    class RecordingGroup(asyncio.TaskGroup):
        def create_task(self, coro, **kwargs):
            grouped.append(super().create_task(coro, **kwargs))
            return grouped[-1]

    monkeypatch.setattr(asyncio, "TaskGroup", RecordingGroup)
    app = env.app(max_concurrent=str(max_concurrent))

    async def scenario():
        async with _serving(app) as client:
            task_id = _seed(app, "true")
            await _run(client, task_id)
            await _eventually(lambda: _status(app, task_id) == "done", "the run")

    asyncio.run(scenario())

    assert len(grouped) == max_concurrent
    assert all(worker.done() for worker in grouped)


def test_fr08_task_timeout_is_enforced_by_wait_for(spawns, monkeypatch):
    # SPEC.md#L149: the task timeout is implemented with asyncio.wait_for.
    task_timeout = 0.2
    limits = []
    real_wait_for = asyncio.wait_for

    async def recording_wait_for(awaitable, timeout):
        limits.append(timeout)
        return await real_wait_for(awaitable, timeout)

    monkeypatch.setattr(asyncio, "wait_for", recording_wait_for)

    result = asyncio.run(run_command("sleep 30", task_timeout))

    assert result.timed_out
    assert limits == [task_timeout]

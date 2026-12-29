"""CR-07 repro: a reservation whose commit answer was lost held its task for ever.

The commit was written but its answer was not received, so the API said 503 and
nobody queued or released the run: every later run was refused with 409.
"""

import asyncio
import contextlib
import logging
import time

import pytest
from sqlalchemy.dialects import postgresql

from taskq_api.errors import DatabaseUnavailableError, NotReadyError
from taskq_api.models.domain import TaskStatus
from taskq_api.repository.session import session_scope
from taskq_api.repository.task_repo import TaskRepository
from taskq_api.service import job_writes
from taskq_api.service.runs import run_task
from test_bughunt_executor import ExecutorEnv, _eventually


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(job_writes, "_RETRY_MAX_DELAY", 0.05)
    environment = ExecutorEnv(tmp_path)
    yield environment
    environment.dispose()


def _idle_task(env):
    task_id, run_id = env.seed_reserved("true")
    with session_scope(env.factory) as uow:
        assert uow.tasks.finish(task_id, run_id, TaskStatus.DONE)
    return task_id


def _losing_first_answer(env, *, committed=True):
    """Transactions of a request; the answer to the first commit is lost."""
    opened = []

    @contextlib.contextmanager
    def transaction():
        opened.append(1)
        first = len(opened) == 1
        with session_scope(env.factory) as uow:
            yield uow
            if first and not committed:
                raise NotReadyError
        if first:
            raise NotReadyError

    return transaction


def _refuse_release(env, times, error=NotReadyError):
    """Make the first ``times`` releases fail; list them all."""
    free, attempts = env.executor._free, []

    def refusing(task_id, run_id):
        attempts.append(run_id)
        if len(attempts) <= times:
            raise error
        free(task_id, run_id)

    env.executor._free = refusing
    return attempts


def _drive(env, body):
    async def scenario():
        await env.executor.start()
        await asyncio.sleep(0)  # let the task group open, as serving does
        try:
            await body(env.executor)
        finally:
            await env.executor.drain()

    asyncio.run(scenario())


async def _refused_run(env, executor, task_id, **lost):
    with pytest.raises(NotReadyError):
        await run_task(_losing_first_answer(env, **lost), executor, task_id)


def _is_free(env, task_id):
    return lambda: env.row(task_id).active_run_id is None


def test_cr07_task_is_freed_and_runs_on_retry(env):
    task_id = _idle_task(env)

    async def body(executor):
        await _refused_run(env, executor, task_id)
        await _eventually(_is_free(env, task_id), "the release")
        assert env.status(task_id) == TaskStatus.INTERRUPTED
        assert env.result_rows(task_id) == 0, "a refused run must not start"
        await run_task(lambda: session_scope(env.factory), executor, task_id)
        # Before drain: its short timeout must not be what times the command.
        await _eventually(lambda: env.status(task_id) == TaskStatus.DONE, "the retry")

    _drive(env, body)

    assert env.status(task_id) == TaskStatus.DONE
    assert env.result_rows(task_id) == 1


def test_cr07_reservation_of_another_run_is_kept(env):
    """Counterexample: nothing was committed, and another run got the task."""
    task_id = _idle_task(env)

    async def body(executor):
        release = executor.release

        def after_another_run_reserved(*args):
            with session_scope(env.factory) as uow:
                assert uow.tasks.reserve(task_id, "other-run")
            release(*args)

        executor.release = after_another_run_reserved
        await _refused_run(env, executor, task_id, committed=False)

    _drive(env, body)

    assert env.row(task_id).active_run_id == "other-run"
    assert env.status(task_id) == TaskStatus.PENDING


@pytest.mark.parametrize("error", [NotReadyError, DatabaseUnavailableError])
def test_cr07_failure_before_the_commit_needs_no_release(env, error):
    """Counterexample: without a commit nothing can have been reserved."""
    task_id = _idle_task(env)
    attempts = _refuse_release(env, 0)

    @contextlib.contextmanager
    def refused():
        raise error
        yield

    async def body(executor):
        with pytest.raises(error):
            await run_task(refused, executor, task_id)

    _drive(env, body)

    assert attempts == []


def test_cr07_waiting_release_holds_no_worker(env, monkeypatch, caplog):
    monkeypatch.setattr(logging.getLogger("taskq_api"), "propagate", True)
    task_id = _idle_task(env)
    other, other_run = env.seed_reserved("true")
    attempts = _refuse_release(env, 10**6)

    async def body(executor):
        await _refused_run(env, executor, task_id)
        await _eventually(lambda: len(attempts) >= 3, "the wait")
        executor.submit(other, other_run)
        await _eventually(lambda: env.status(other) == TaskStatus.DONE, "the other run")

    _drive(env, body)

    waits = [
        r.getMessage() for r in caplog.records if "release waits" in r.getMessage()
    ]
    assert len(waits) >= 3
    assert all(task_id in line and attempts[0] in line for line in waits)


def test_cr07_drain_waits_for_the_release(env):
    task_id = _idle_task(env)
    attempts = _refuse_release(env, 3)
    env.executor._drain_timeout = 10.0  # it returns as soon as the release ends

    _drive(env, lambda executor: _refused_run(env, executor, task_id))

    assert len(attempts) == 4
    assert env.row(task_id).active_run_id is None


def test_cr07_drain_makes_a_last_attempt(env):
    task_id = _idle_task(env)
    free = env.executor._free

    def refused_while_serving(*args):
        if not env.executor._serving.done():
            raise NotReadyError
        free(*args)

    env.executor._free = refused_while_serving

    _drive(env, lambda executor: _refused_run(env, executor, task_id))

    assert env.row(task_id).active_run_id is None


def test_cr07_drain_timeout_ends_the_release(env):
    """Counterexample: a release that never succeeds must not block shutdown."""
    task_id = _idle_task(env)
    _refuse_release(env, 10**6)

    started = time.monotonic()
    _drive(env, lambda executor: _refused_run(env, executor, task_id))

    assert time.monotonic() - started < 5
    assert env.row(task_id).active_run_id is not None


def test_cr07_broken_release_leaves_the_executor_running(env):
    task_id = _idle_task(env)
    other, other_run = env.seed_reserved("true")
    attempts = _refuse_release(env, 1, RuntimeError)

    async def body(executor):
        await _refused_run(env, executor, task_id)
        await _eventually(lambda: attempts, "the failure")
        executor.submit(other, other_run)
        await _eventually(lambda: env.status(other) == TaskStatus.DONE, "the other run")

    _drive(env, body)

    assert env.result_rows(other) == 1


def test_cr07_answer_lost_while_draining_is_released_by_the_request(env):
    task_id = _idle_task(env)

    async def body(executor):
        await executor.drain()
        await _refused_run(env, executor, task_id)

    _drive(env, body)

    assert env.row(task_id).active_run_id is None
    assert env.status(task_id) == TaskStatus.INTERRUPTED


def test_cr07_locked_row_is_reported_instead_of_waited_for(env):
    """PostgreSQL only: SQLite has no row locks, so the statement is checked."""
    task_id = _idle_task(env)
    statements = []

    with session_scope(env.factory) as uow:
        session = uow.tasks._session
        scalar = session.scalar

        def row_locked_elsewhere(statement):
            statements.append(str(statement.compile(dialect=postgresql.dialect())))
            return None if "FOR UPDATE" in statements[-1] else scalar(statement)

        session.scalar = row_locked_elsewhere
        with pytest.raises(NotReadyError):
            uow.tasks.release(task_id, "run")
        uow.tasks.release("deleted-task", "run")

    assert "FOR UPDATE SKIP LOCKED" in statements[0]


def test_cr07_drain_waits_for_the_lock_of_an_accepted_run(env, monkeypatch):
    """Counterexample: its claim may hold the row, so it must not be skipped."""
    monkeypatch.setattr(TaskRepository, "release", _locked)
    task_id, run_id = env.seed_reserved("sleep 5")

    async def body(executor):
        executor.submit(task_id, run_id)

    _drive(env, body)

    assert env.row(task_id).active_run_id is None
    assert env.status(task_id) == TaskStatus.INTERRUPTED


def _locked(*args):
    raise NotReadyError

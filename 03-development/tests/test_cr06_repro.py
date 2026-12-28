"""CR-06 repro: a database outage as a run started or ended stranded the task.

The final status was tried for about 0.2 s, then the result was lost and the
task stayed ``running`` for ever. A refused connection now means wait; a write
that fails on a working connection still gives up, so the worker is freed.
"""

import asyncio
import logging

import pytest

from taskq_api.errors import DatabaseUnavailableError, NotReadyError
from taskq_api.models.domain import TaskStatus
from taskq_api.repository.session import make_session_factory, session_scope
from taskq_api.service import executor as executor_module
from test_bughunt_executor import ExecutorEnv, _eventually

# More refusals than the attempts a failing write gets.
OUTAGE = 7


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(executor_module, "_RETRY_MAX_DELAY", 0.05)
    environment = ExecutorEnv(tmp_path)
    yield environment
    environment.dispose()


class Flaky:
    """Stand in for a database step that raises ``error`` for some calls."""

    def __init__(self, step, refusals, error=DatabaseUnavailableError):
        self.step, self.refusals, self.error = step, refusals, error
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        if len(self.calls) <= self.refusals:
            raise self.error
        return self.step(*args)


def _drive(env, body):
    async def scenario():
        await env.executor.start()
        await body(env.executor)
        await env.executor.drain()

    asyncio.run(scenario())


def _run_to_end(env, task_id, run_id):
    async def body(executor):
        executor.submit(task_id, run_id)
        await _eventually(
            lambda: env.row(task_id).active_run_id is None, "the run to be released"
        )

    _drive(env, body)


def _outcome(env, task_id):
    return env.status(task_id), env.result_rows(task_id)


def test_cr06_result_is_kept_when_the_database_returns(env):
    task_id, run_id = env.seed_reserved("true")
    env.executor._finish = Flaky(env.executor._finish, OUTAGE)

    _run_to_end(env, task_id, run_id)

    assert _outcome(env, task_id) == (TaskStatus.DONE, 1)


def test_cr06_run_starts_when_the_database_returns(env):
    task_id, run_id = env.seed_reserved("true")
    env.executor._claim = Flaky(env.executor._claim, OUTAGE)

    _run_to_end(env, task_id, run_id)

    assert _outcome(env, task_id) == (TaskStatus.DONE, 1)


def test_cr06_failed_status_waits_for_the_database_too(env):
    task_id, run_id = env.seed_reserved("true")
    env.executor._claim = Flaky(env.executor._claim, 1, NotReadyError)
    env.executor._finish = Flaky(env.executor._finish, OUTAGE)

    _run_to_end(env, task_id, run_id)

    assert _outcome(env, task_id) == (TaskStatus.FAILED, 0)


def test_cr06_lost_connection_during_the_claim_is_not_claimed_again(env):
    """The claim may have been written, so a second one would skip the run."""
    task_id, run_id = env.seed_reserved("true")
    claim = Flaky(env.executor._claim, 1, NotReadyError)
    env.executor._claim = claim

    _run_to_end(env, task_id, run_id)

    assert len(claim.calls) == 1
    assert env.status(task_id) == TaskStatus.FAILED


def test_cr06_acknowledgement_lost_after_commit_stores_one_result(env):
    task_id, run_id = env.seed_reserved("true")
    finish, calls = env.executor._finish, []

    def committed_but_unacknowledged(*args):
        calls.append(args)
        finish(*args)
        if len(calls) == 1:
            raise NotReadyError

    env.executor._finish = committed_but_unacknowledged

    async def body(executor):
        executor.submit(task_id, run_id)
        await _eventually(lambda: len(calls) == 2, "the second write")

    _drive(env, body)

    assert _outcome(env, task_id) == (TaskStatus.DONE, 1)


@pytest.mark.parametrize("step", ["_claim", "_finish"])
def test_cr06_drain_ends_the_wait_and_interrupts(env, step):
    task_id, run_id = env.seed_reserved("true")
    real_finish, refused = env.executor._finish, []

    def refuse(*args):
        if TaskStatus.INTERRUPTED in args:
            return real_finish(*args)
        refused.append(args)
        raise DatabaseUnavailableError

    env.executor._finish = refuse
    setattr(env.executor, step, refuse)

    async def body(executor):
        executor.submit(task_id, run_id)
        await _eventually(lambda: len(refused) >= 3, "the wait")

    _drive(env, body)

    assert _outcome(env, task_id) == (TaskStatus.INTERRUPTED, 0)
    assert env.row(task_id).active_run_id is None


@pytest.mark.parametrize("step", ["_claim", "_finish"])
def test_cr06_every_wait_is_logged(env, step, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("taskq_api"), "propagate", True)
    task_id, run_id = env.seed_reserved("true")
    setattr(env.executor, step, Flaky(getattr(env.executor, step), 3))

    with caplog.at_level(logging.WARNING, "taskq_api.service.executor"):
        _run_to_end(env, task_id, run_id)

    waits = [r.getMessage() for r in caplog.records if "waits for" in r.getMessage()]
    assert len(waits) == 3
    assert all(task_id in line and run_id in line for line in waits)


def test_cr06_write_that_never_succeeds_frees_the_worker(env):
    """Counterexample: the connection works, so waiting would block the rest."""
    stuck, stuck_run = env.seed_reserved("true")
    task_id, run_id = env.seed_reserved("true")
    finish = env.executor._finish

    def disk_full_for_one(finished, *args):
        if finished == stuck:
            raise NotReadyError
        finish(finished, *args)

    env.executor._finish = disk_full_for_one

    async def body(executor):
        executor.submit(stuck, stuck_run)
        executor.submit(task_id, run_id)
        await _eventually(
            lambda: env.status(task_id) == TaskStatus.DONE, "the next run"
        )

    _drive(env, body)

    assert env.result_rows(task_id) == 1


def test_cr06_refused_connection_is_told_from_a_failed_write(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path / 'missing' / 'x.db'}", 1)

    with pytest.raises(DatabaseUnavailableError):
        with session_scope(factory):
            pass


def test_cr06_shutdown_ends_when_the_database_never_returns(env, caplog, monkeypatch):
    """The task stays reserved: nothing can be written (OI-10)."""
    monkeypatch.setattr(logging.getLogger("taskq_api"), "propagate", True)
    task_id, run_id = env.seed_reserved("true")
    finish = Flaky(env.executor._finish, 10**6)
    env.executor._finish = finish

    async def body(executor):
        executor.submit(task_id, run_id)
        await _eventually(lambda: len(finish.calls) >= 3, "the wait")

    _drive(env, body)

    assert env.row(task_id).active_run_id == run_id
    assert "status write failed" in caplog.text

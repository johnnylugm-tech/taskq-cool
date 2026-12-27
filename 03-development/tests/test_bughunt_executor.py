"""Bug-hunt repros for the executor's terminal result write.

* service/executor#2 (critical): a transient DB lock while persisting a
  *successful* run's status+result was caught by the per-job error boundary
  and re-recorded as a resultless ``failed``, losing the real outcome.
* service/executor#1 and service/executor.py#1 (high): when ``drain`` cancelled
  a worker whose terminal write was in flight, the run stayed in the unfinished
  set, so ``drain`` marked it ``interrupted`` and the committing result write
  then lost the row race and dropped the result.
"""

import asyncio
import threading
import time
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, func, select

from taskq_api.errors import NotReadyError
from taskq_api.models.domain import Task, TaskStatus
from taskq_api.repository.orm import Base, TaskResultRow, TaskRow
from taskq_api.repository.session import make_session_factory, session_scope
from taskq_api.service.executor import Executor

WAIT_LIMIT = 10.0


async def _eventually(predicate, what):
    deadline = time.monotonic() + WAIT_LIMIT
    while not predicate():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        await asyncio.sleep(0.02)


class ExecutorEnv:
    """A real SQLite file, schema and executor for direct driving."""

    def __init__(self, tmp_path):
        self.db_url = f"sqlite:///{tmp_path / 'bughunt.db'}"
        engine = create_engine(self.db_url)
        Base.metadata.create_all(engine)
        engine.dispose()
        self.factory = make_session_factory(self.db_url, 5)
        self.executor = Executor(
            self.factory, task_timeout=30.0, max_concurrent=1, drain_timeout=0.2
        )

    def seed_reserved(self, command):
        task_id, run_id = str(uuid.uuid4()), str(uuid.uuid4())
        with session_scope(self.factory) as uow:
            uow.tasks.add(
                Task(
                    id=task_id,
                    name=f"task-{task_id}",
                    command=command,
                    status=TaskStatus.PENDING,
                    created_at=datetime.now(timezone.utc),
                )
            )
            assert uow.tasks.reserve(task_id, run_id)
        return task_id, run_id

    def row(self, task_id):
        with self.factory() as session:
            return session.get(TaskRow, task_id)

    def status(self, task_id):
        return self.row(task_id).status

    def result_rows(self, task_id):
        statement = (
            select(func.count())
            .select_from(TaskResultRow)
            .where(TaskResultRow.task_id == task_id)
        )
        with self.factory() as session:
            return session.scalar(statement)

    def dispose(self):
        self.factory.kw["bind"].dispose()


@pytest.fixture
def ex_env(tmp_path):
    environment = ExecutorEnv(tmp_path)
    yield environment
    environment.dispose()


def test_bughunt_executor_transient_lock_keeps_successful_result(ex_env, monkeypatch):
    real_finish = Executor._finish
    result_writes = []

    def flaky_finish(self, task_id, run_id, status, run=None):
        if run is not None:
            result_writes.append(run_id)
            if len(result_writes) == 1:
                # First attempt to persist the real result hits a locked DB.
                raise NotReadyError
        return real_finish(self, task_id, run_id, status, run)

    monkeypatch.setattr(Executor, "_finish", flaky_finish)
    task_id, run_id = ex_env.seed_reserved("true")

    async def scenario():
        await ex_env.executor.start()
        ex_env.executor.submit(task_id, run_id)
        await _eventually(
            lambda: ex_env.row(task_id).active_run_id is None, "the run to finish"
        )
        await ex_env.executor.drain()

    asyncio.run(scenario())

    # The successful run must survive a transient lock, not become failed.
    assert ex_env.status(task_id) == TaskStatus.DONE.value
    assert ex_env.result_rows(task_id) == 1
    assert len(result_writes) >= 2, "the result write was not retried"


def test_bughunt_executor_drain_does_not_clobber_finishing_run(ex_env, monkeypatch):
    real_finish = Executor._finish
    entered = threading.Event()
    release = threading.Event()
    committed = threading.Event()

    def gated_finish(self, task_id, run_id, status, run=None):
        if run is not None:
            # The worker is now inside its terminal result write; hold it there
            # across drain's cancel+interrupt pass.
            entered.set()
            assert release.wait(WAIT_LIMIT)
        out = real_finish(self, task_id, run_id, status, run)
        if run is not None:
            committed.set()
        return out

    monkeypatch.setattr(Executor, "_finish", gated_finish)
    task_id, run_id = ex_env.seed_reserved("true")

    async def scenario():
        await ex_env.executor.start()
        ex_env.executor.submit(task_id, run_id)
        await asyncio.to_thread(entered.wait, WAIT_LIMIT)
        # drain cancels the worker while the terminal write is suspended; it
        # must not mark the run interrupted. The write is released afterwards.
        await ex_env.executor.drain()
        release.set()
        await asyncio.to_thread(committed.wait, WAIT_LIMIT)

    asyncio.run(scenario())

    assert ex_env.status(task_id) == TaskStatus.DONE.value
    assert ex_env.result_rows(task_id) == 1


def test_bughunt_exhausted_result_retries_record_the_run_as_failed(ex_env):
    """A lock outlasting every retry ends the run ``failed`` without a result."""
    task_id, run_id = ex_env.seed_reserved("echo hi")
    finish = ex_env.executor._finish
    attempts = []

    def locked_for_results(task_id, run_id, status, run=None):
        if run is not None:
            attempts.append(status)
            raise NotReadyError
        finish(task_id, run_id, status)

    ex_env.executor._finish = locked_for_results

    async def drive():
        await ex_env.executor.start()
        ex_env.executor.submit(task_id, run_id)
        await _eventually(
            lambda: ex_env.status(task_id) == TaskStatus.FAILED, "failed status"
        )
        await ex_env.executor.drain()

    asyncio.run(drive())

    assert attempts == [TaskStatus.DONE] * 5
    assert ex_env.result_rows(task_id) == 0

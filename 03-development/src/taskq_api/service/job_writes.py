"""Claim a run and record how it ended, waiting out a database outage. [FR-02] [FR-08]

Citations: SPEC.md#L97; SPEC.md#L147
"""

import asyncio
import logging
import time

from taskq_api.errors import DatabaseUnavailableError, NotReadyError
from taskq_api.models.domain import Run, TaskStatus
from taskq_api.repository.session import SessionFactory, session_scope

logger = logging.getLogger(__name__)

# A transient database lock must not lose a finished run's result, so the
# terminal write is retried a few times before it gives up.
_FINISH_ATTEMPTS = 5
_RETRY_DELAY = 0.05
# While the database cannot be connected to, the delay doubles up to this many seconds.
_RETRY_MAX_DELAY = 1.0


class JobWrites:
    """The database steps of one job, for the executor. [FR-02] [FR-08]

    Citations: SPEC.md#L97
    """

    _factory: SessionFactory
    # Accepted runs that have not finished, as run id -> task id.
    _unfinished: dict[str, str]

    async def _claim_when_ready(
        self, task_id: str, run_id: str
    ) -> tuple[str, float] | None:
        """Start the run, waiting while the database cannot be reached.

        Only a refused connection is retried: the claim was certainly not
        written. After a lost connection it may have been, and a second claim
        would then skip the run. Returns the command and when the successful
        attempt began, which its lease deadline counts from.
        """
        delay = _RETRY_DELAY
        while True:
            started = time.monotonic()
            try:
                command = await asyncio.to_thread(self._claim, task_id, run_id)
                return None if command is None else (command, started)
            except DatabaseUnavailableError:
                logger.warning(
                    "start waits for the database task_id=%s run_id=%s",
                    task_id,
                    run_id,
                )
            await asyncio.sleep(delay)
            delay = min(delay * 2, _RETRY_MAX_DELAY)

    async def _finish_when_ready(
        self, task_id: str, run_id: str, status: TaskStatus, run: Run | None = None
    ) -> None:
        """Persist the final status, waiting while the database is away.

        No other run can be claimed meanwhile, so the wait holds back nothing.
        Every failed attempt is logged and ``drain`` ends the wait. A write
        that fails on a working connection is tried a few times only: it may
        never succeed, and other runs need the worker.
        """
        failures, delay = 0, _RETRY_DELAY
        while True:
            # Off the drain's list during the write only: a drain that cancels
            # this worker mid-write must not also mark the run interrupted and
            # clobber the result the detached write still commits.
            self._unfinished.pop(run_id, None)
            try:
                await asyncio.to_thread(self._finish, task_id, run_id, status, run)
                return
            except NotReadyError as exc:
                self._unfinished[run_id] = task_id
                if isinstance(exc, DatabaseUnavailableError):
                    delay = min(delay * 2, _RETRY_MAX_DELAY)
                else:
                    failures, delay = failures + 1, _RETRY_DELAY
                if failures == _FINISH_ATTEMPTS:
                    raise
                logger.warning(
                    "final status waits for the database task_id=%s run_id=%s",
                    task_id,
                    run_id,
                )
            await asyncio.sleep(delay)

    def _claim(self, task_id: str, run_id: str) -> str | None:
        with session_scope(self._factory) as uow:
            return uow.tasks.claim(task_id, run_id)

    def _finish(
        self, task_id: str, run_id: str, status: TaskStatus, run: Run | None = None
    ) -> None:
        """Write status and result together; a lost reservation writes neither."""
        with session_scope(self._factory) as uow:
            if uow.tasks.finish(task_id, run_id, status) and run is not None:
                uow.results.add(run)

    def _free(self, task_id: str, run_id: str) -> None:
        with session_scope(self._factory) as uow:
            uow.tasks.release(task_id, run_id)

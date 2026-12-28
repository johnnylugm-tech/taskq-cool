"""Queue and fixed worker pool that carries out accepted runs. [FR-02] [FR-08]

Citations: SPEC.md#L145-L150; 02-architecture/SAD.md#L226-L235
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timezone

from taskq_api.errors import DatabaseUnavailableError, NotReadyError
from taskq_api.models.domain import Run, RunResult, TaskStatus
from taskq_api.repository.session import SessionFactory, session_scope
from taskq_api.service.runner import run_command

logger = logging.getLogger(__name__)

# A transient database lock must not lose a finished run's result, so the
# terminal write is retried a few times before it gives up.
_FINISH_ATTEMPTS = 5
_RETRY_DELAY = 0.05
# While the database cannot be connected to, the delay doubles up to this many seconds.
_RETRY_MAX_DELAY = 1.0


def _to_run(task_id: str, run_id: str, result: RunResult) -> Run:
    """Stamp a command result with its identity and finish time."""
    return Run(
        id=run_id,
        task_id=task_id,
        exit_code=result.exit_code,
        stdout_tail=result.stdout_tail,
        stderr_tail=result.stderr_tail,
        duration_ms=result.duration_ms,
        finished_at=datetime.now(timezone.utc),
    )


def _status_of(result: RunResult) -> TaskStatus:
    if result.timed_out:
        return TaskStatus.TIMEOUT
    return TaskStatus.DONE if result.exit_code == 0 else TaskStatus.FAILED


class Executor:
    """Bounded workers inside one task group. [FR-02] [FR-08]

    Citations: SPEC.md#L147-L148; 02-architecture/SAD.md#L231
    """

    def __init__(
        self,
        session_factory: SessionFactory,
        task_timeout: float,
        max_concurrent: int,
        drain_timeout: float,
    ) -> None:
        """Remember the settings; nothing runs until ``start``. [FR-02] [FR-08]

        Citations: 02-architecture/SAD.md#L157
        """
        self._factory = session_factory
        self._timeout = task_timeout
        self._max_concurrent = max_concurrent
        self._drain_timeout = drain_timeout

    async def start(self) -> None:
        """Create the queue and workers on the running loop. [FR-02] [FR-08]

        Citations: 02-architecture/SAD.md#L231
        """
        self._queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        # Accepted runs that have not finished, as run id -> task id.
        self._unfinished: dict[str, str] = {}
        # Reservations that may exist, as run id -> task id, and their releases.
        self._unconfirmed: dict[str, str] = {}
        self._releases: set[asyncio.Task[None]] = set()
        self._draining = False
        self._serving = asyncio.create_task(self._serve())

    async def drain(self) -> None:
        """Refuse new runs, wait for accepted ones, interrupt the rest. [FR-08]

        Waits at most the drain timeout, then cancels the workers (which kills
        their children) and marks what is left ``interrupted``. Calling it
        again after it has finished does nothing.

        Citations: SPEC.md#L147; 02-architecture/SAD.md#L235
        """
        self._draining = True
        if self._serving.done():
            return
        try:
            await asyncio.wait_for(
                asyncio.gather(self._queue.join(), *self._releases), self._drain_timeout
            )
        except asyncio.TimeoutError:
            logger.warning("drain timed out unfinished=%d", len(self._unfinished))
        self._serving.cancel()
        await asyncio.wait([self._serving])
        for run_id, task_id in self._unfinished.items():
            await self._last_write(
                task_id, self._finish, task_id, run_id, TaskStatus.INTERRUPTED
            )
        for run_id, task_id in self._unconfirmed.items():
            await self._last_write(task_id, self._free, task_id, run_id)

    def submit(self, task_id: str, run_id: str) -> None:
        """Queue a reserved run; refused once draining. [FR-02] [FR-08]

        Citations: 02-architecture/SAD.md#L231; 02-architecture/SAD.md#L235
        """
        if self._draining:
            raise NotReadyError
        self._unfinished[run_id] = task_id
        self._queue.put_nowait((task_id, run_id))

    def release(self, task_id: str, run_id: str) -> None:
        """End a run whose reservation may exist, in the background. [FR-02] [FR-08]

        For a reservation whose commit was not acknowledged: the caller was
        told 503, so the run must not start, but it may hold the task. This
        needs no worker, so accepted runs are not held back. Refused once
        draining.

        Citations: 02-architecture/SAD.md#L226
        """
        if self._draining:
            raise NotReadyError
        self._unconfirmed[run_id] = task_id
        release = self._group.create_task(self._release(task_id, run_id))
        self._releases.add(release)
        release.add_done_callback(self._releases.discard)

    async def _release(self, task_id: str, run_id: str) -> None:
        """Interrupt the run, trying until the database takes the write."""
        delay = _RETRY_DELAY
        try:
            while True:
                try:
                    await asyncio.to_thread(self._free, task_id, run_id)
                    break
                except NotReadyError:
                    logger.warning(
                        "release waits for the database task_id=%s run_id=%s",
                        task_id,
                        run_id,
                    )
                await asyncio.sleep(delay)
                delay = min(delay * 2, _RETRY_MAX_DELAY)
        except Exception:
            logger.exception("release failed task_id=%s run_id=%s", task_id, run_id)
        self._unconfirmed.pop(run_id, None)

    async def _serve(self) -> None:
        async with asyncio.TaskGroup() as group:
            self._group = group
            for _ in range(self._max_concurrent):
                group.create_task(self._work())

    async def _work(self) -> None:
        while True:
            task_id, run_id = await self._queue.get()
            await self._run_job(task_id, run_id)
            # Usually already dropped as the run finished; a run cancelled
            # before it wrote a result is left for ``drain`` to interrupt.
            self._unfinished.pop(run_id, None)
            self._queue.task_done()

    async def _run_job(self, task_id: str, run_id: str) -> None:
        """Per-job error boundary; cancellation is not caught."""
        try:
            await self._execute(task_id, run_id)
        except Exception:
            logger.exception("run failed task_id=%s run_id=%s", task_id, run_id)
            try:
                await self._finish_when_ready(task_id, run_id, TaskStatus.FAILED)
            except Exception:
                logger.exception("status write failed task_id=%s", task_id)

    async def _last_write(
        self, task_id: str, write: Callable[..., None], *args: object
    ) -> None:
        """End a run the drain gave up on; a write error is logged."""
        try:
            await asyncio.to_thread(write, *args)
        except Exception:
            logger.exception("status write failed task_id=%s", task_id)

    async def _execute(self, task_id: str, run_id: str) -> None:
        command = await self._claim_when_ready(task_id, run_id)
        if command is None:
            return
        result = await run_command(command, self._timeout)
        run = _to_run(task_id, run_id, result)
        await self._finish_when_ready(task_id, run_id, _status_of(result), run)

    async def _claim_when_ready(self, task_id: str, run_id: str) -> str | None:
        """Start the run, waiting while the database cannot be reached.

        Only a refused connection is retried: the claim was certainly not
        written. After a lost connection it may have been, and a second claim
        would then skip the run.
        """
        delay = _RETRY_DELAY
        while True:
            try:
                return await asyncio.to_thread(self._claim, task_id, run_id)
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

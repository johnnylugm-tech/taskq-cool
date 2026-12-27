"""Queue and fixed worker pool that carries out accepted runs. [FR-02] [FR-08]

Citations: SPEC.md#L145-L150; 02-architecture/SAD.md#L226-L235
"""

import asyncio
import logging
from datetime import datetime, timezone

from taskq_api.errors import NotReadyError
from taskq_api.models.domain import Run, RunResult, TaskStatus
from taskq_api.repository.session import SessionFactory, session_scope
from taskq_api.service.runner import run_command

logger = logging.getLogger(__name__)

# A transient database lock must not lose a finished run's result, so the
# terminal write is retried a few times before it gives up.
_FINISH_ATTEMPTS = 5
_FINISH_RETRY_DELAY = 0.05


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
            await asyncio.wait_for(self._queue.join(), self._drain_timeout)
        except asyncio.TimeoutError:
            logger.warning("drain timed out unfinished=%d", len(self._unfinished))
        self._serving.cancel()
        await asyncio.wait([self._serving])
        for run_id, task_id in self._unfinished.items():
            await self._finish_without_result(task_id, run_id, TaskStatus.INTERRUPTED)

    def submit(self, task_id: str, run_id: str) -> None:
        """Queue a reserved run; refused once draining. [FR-02] [FR-08]

        Citations: 02-architecture/SAD.md#L231; 02-architecture/SAD.md#L235
        """
        if self._draining:
            raise NotReadyError
        self._unfinished[run_id] = task_id
        self._queue.put_nowait((task_id, run_id))

    async def _serve(self) -> None:
        async with asyncio.TaskGroup() as group:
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
            await self._finish_without_result(task_id, run_id, TaskStatus.FAILED)

    async def _finish_without_result(self, task_id: str, run_id: str, status: TaskStatus) -> None:
        """Set the final status of a resultless run; a write error is logged."""
        try:
            await asyncio.to_thread(self._finish, task_id, run_id, status)
        except Exception:
            logger.exception("status write failed task_id=%s", task_id)

    async def _execute(self, task_id: str, run_id: str) -> None:
        command = await asyncio.to_thread(self._claim, task_id, run_id)
        if command is None:
            return
        result = await run_command(command, self._timeout)
        run = _to_run(task_id, run_id, result)
        # Drop the entry before the terminal write: a drain that cancels this
        # worker mid-write must not also mark the run interrupted and clobber
        # the result the detached write still commits.
        self._unfinished.pop(run_id, None)
        await self._finish_with_result(task_id, run_id, _status_of(result), run)

    async def _finish_with_result(
        self, task_id: str, run_id: str, status: TaskStatus, run: Run
    ) -> None:
        """Persist the final status with its result, retrying a transient lock.

        A transient database lock must not turn a finished run into a resultless
        ``failed``, so the write is retried instead of reaching the per-job
        error boundary.
        """
        for attempt in range(_FINISH_ATTEMPTS):
            try:
                await asyncio.to_thread(self._finish, task_id, run_id, status, run)
                return
            except NotReadyError:
                if attempt + 1 == _FINISH_ATTEMPTS:
                    raise
                await asyncio.sleep(_FINISH_RETRY_DELAY)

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

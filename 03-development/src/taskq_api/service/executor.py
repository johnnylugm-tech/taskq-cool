"""Queue and fixed worker pool that carries out accepted runs. [FR-02]

Citations: 02-architecture/SAD.md#L226-L234
"""

import asyncio
import logging
from datetime import datetime, timezone

from taskq_api.models.domain import Run, RunResult, TaskStatus
from taskq_api.repository.session import SessionFactory, session_scope
from taskq_api.service.runner import run_command

DEFAULT_WORKERS = 8

logger = logging.getLogger(__name__)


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
    """Bounded workers inside one task group. [FR-02]

    Citations: 02-architecture/SAD.md#L231
    """

    def __init__(
        self,
        session_factory: SessionFactory,
        task_timeout: float,
        workers: int = DEFAULT_WORKERS,
    ) -> None:
        """Remember the settings; nothing runs until ``start``. [FR-02]

        Citations: 02-architecture/SAD.md#L157
        """
        self._factory = session_factory
        self._timeout = task_timeout
        self._workers = workers

    async def start(self) -> None:
        """Create the queue and workers on the running loop. [FR-02]

        Citations: 02-architecture/SAD.md#L231
        """
        self._queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        self._serving = asyncio.create_task(self._serve())

    async def stop(self) -> None:
        """Cancel the workers and wait for them to end. [FR-02]

        Citations: 02-architecture/SAD.md#L232
        """
        self._serving.cancel()
        await asyncio.wait([self._serving])

    def submit(self, task_id: str, run_id: str) -> None:
        """Queue a reserved run. [FR-02]

        Citations: 02-architecture/SAD.md#L231
        """
        self._queue.put_nowait((task_id, run_id))

    async def _serve(self) -> None:
        async with asyncio.TaskGroup() as group:
            for _ in range(self._workers):
                group.create_task(self._work())

    async def _work(self) -> None:
        while True:
            await self._run_job(*await self._queue.get())

    async def _run_job(self, task_id: str, run_id: str) -> None:
        """Per-job error boundary; cancellation is not caught."""
        try:
            await self._execute(task_id, run_id)
        except Exception:
            logger.exception("run failed task_id=%s run_id=%s", task_id, run_id)
            await self._mark_failed(task_id, run_id)

    async def _mark_failed(self, task_id: str, run_id: str) -> None:
        try:
            await asyncio.to_thread(self._finish, task_id, run_id, TaskStatus.FAILED)
        except Exception:
            logger.exception("status write failed task_id=%s", task_id)

    async def _execute(self, task_id: str, run_id: str) -> None:
        command = await asyncio.to_thread(self._claim, task_id, run_id)
        if command is None:
            return
        result = await run_command(command, self._timeout)
        run = _to_run(task_id, run_id, result)
        await asyncio.to_thread(
            self._finish, task_id, run_id, _status_of(result), run
        )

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

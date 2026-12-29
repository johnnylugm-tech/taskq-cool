"""Renewal of reservations, which moves each command's deadline. [FR-08]

Citations: SPEC.md#L147-L150
"""

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from taskq_api.models.domain import LEASE_SECONDS
from taskq_api.repository.session import SessionFactory, session_scope
from taskq_api.service.fence import Fence, Watchdog

logger = logging.getLogger(__name__)
# A command is stopped this long after its last renewal, before the lease ends.
FENCE_AFTER = LEASE_SECONDS * 5 / 6
RENEW_EVERY = LEASE_SECONDS / 3
# A renewal connection that stops answering is given up after this long.
RENEW_TIMEOUT = 5.0
# Runs renewed per transaction, so a long queue holds no lock for long.
RENEW_BATCH = 1000


class Leases:
    """Reservations this process holds. [FR-08]

    Citations: SPEC.md#L97
    """

    def __init__(self, factory: SessionFactory) -> None:
        """Keep runs as run id -> task id. [FR-08]

        Citations: SPEC.md#L97
        """
        self._factory = factory
        self.held: dict[str, str] = {}
        self.watchdog = Watchdog()

    def start(self) -> None:
        """Start the watchdog and the renewal loop. [FR-08]

        Citations: SPEC.md#L147
        """
        self.watchdog.start()
        self._thread = ThreadPoolExecutor(1, "lease")
        self._loop = asyncio.create_task(self._renew_loop())

    async def stop(self) -> None:
        """End renewal; closing the pipe kills what is left. [FR-08]

        Citations: SPEC.md#L147
        """
        self._loop.cancel()
        await asyncio.wait([self._loop])
        self._thread.shutdown(wait=False)
        await self.watchdog.stop()

    def forget(self, run_id: str) -> None:
        """Stop renewing a run. [FR-08]

        Citations: SPEC.md#L147
        """
        self.held.pop(run_id, None)
        self.watchdog.fences.pop(run_id, None)

    def fence(self, run_id: str, started: float) -> Fence:
        """Deadline for a run claimed at ``started``. [FR-08]

        Citations: SPEC.md#L149
        """
        fence = Fence(self.watchdog, started + FENCE_AFTER)
        self.watchdog.fences[run_id] = fence
        return fence

    async def _renew_loop(self) -> None:
        loop, delay = asyncio.get_running_loop(), RENEW_EVERY
        while True:
            await asyncio.sleep(delay)
            started = loop.time()
            try:
                complete = await self._renew_held()
            except Exception:  # nothing may end renewal for good
                logger.warning(
                    "lease renewal failed runs=%d", len(self.held), exc_info=True
                )
                complete = False
            # From start to start, however long renewing took.
            spent = loop.time() - started
            delay = max(RENEW_EVERY - spent, 0) if complete else RENEW_EVERY / 10

    async def _renew_held(self) -> bool:
        """Renew every held run; False when one has to be tried again."""
        self._revive_watchdog()
        fenced = self.watchdog.fences
        # Running commands first: their deadlines are the ones that can pass.
        held = sorted(self.held.items(), key=lambda item: item[0] not in fenced)
        loop, complete = asyncio.get_running_loop(), True
        for first in range(0, len(held), RENEW_BATCH):
            batch = held[first : first + RENEW_BATCH]
            started = time.monotonic()
            kept = await loop.run_in_executor(self._thread, self._renew, batch)
            for run_id, answer in kept.items():
                if answer is not None and run_id in fenced:
                    fenced[run_id].extend(started + FENCE_AFTER if answer else 0.0)
            complete = complete and None not in kept.values()
        return complete

    def _revive_watchdog(self) -> None:
        """Replace a dead watchdog; failing to must not stop renewal."""
        try:
            self.watchdog.revive()
        except OSError:
            logger.error("cannot start a watchdog; trying again")

    def _renew(self, batch: list[tuple[str, str]]) -> dict[str, bool | None]:
        with session_scope(self._factory) as uow:
            return uow.leases.renew(dict(batch))

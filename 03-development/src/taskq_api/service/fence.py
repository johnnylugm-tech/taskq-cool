"""Deadline of each running command and the watchdog holding it. [FR-08]

Citations: SPEC.md#L147-L150
"""

import asyncio
import logging
import os
import subprocess
import sys
import time
from typing import IO, cast

logger = logging.getLogger(__name__)
_WATCHDOG = os.path.join(os.path.dirname(__file__), "watchdog.py")


class Fence:
    """Until when one command may run. [FR-08]

    Citations: SPEC.md#L149
    """

    def __init__(self, keeper: "Watchdog", deadline: float) -> None:
        """Start unattached. [FR-08]

        Citations: SPEC.md#L149
        """
        self._keeper, self.deadline, self._group = keeper, deadline, 0

    def attach(self, group: int) -> None:
        """Watch the command's process group. [FR-08]

        Citations: SPEC.md#L149
        """
        self._group = group
        self.announce()

    def announce(self) -> None:
        """Tell the watchdog the attached group's deadline. [FR-08]

        Citations: SPEC.md#L149
        """
        if self._group:
            self._keeper.tell(self._group, repr(self.deadline))

    def extend(self, deadline: float) -> None:
        """Move the deadline. [FR-08]

        Citations: SPEC.md#L149
        """
        self.deadline = deadline
        self.announce()

    def detach(self) -> None:
        """Forget a finished command. [FR-08]

        Citations: SPEC.md#L149
        """
        group, self._group = self._group, 0
        if group:
            self._keeper.tell(group, "-")

    def expired(self) -> bool:
        """Whether the deadline has passed. [FR-08]

        Citations: SPEC.md#L149
        """
        return time.monotonic() >= self.deadline


class Watchdog:
    """This server's watchdog process and the commands it watches. [FR-08]

    Citations: SPEC.md#L147
    """

    def __init__(self) -> None:
        """Keep fences as run id -> fence. [FR-08]

        Citations: SPEC.md#L147
        """
        self.fences: dict[str, Fence] = {}

    def start(self) -> None:
        """Start the process. [FR-08]

        Citations: SPEC.md#L147
        """
        self.process = self._spawn()

    async def stop(self) -> None:
        """Close the pipe, which kills what is left, and reap. [FR-08]

        Citations: SPEC.md#L147
        """
        cast(IO[bytes], self.process.stdin).close()
        await asyncio.to_thread(self.process.wait)

    def revive(self) -> None:
        """Replace the process if it has ended. [FR-08]

        Citations: SPEC.md#L149
        """
        if self.process.poll() is not None:
            self._replace()

    def tell(self, group: int, what: str) -> None:
        """Send one line to the process, replacing a dead one. [FR-08]

        Never raises: a command whose watchdog cannot be replaced goes on
        unguarded, and ``revive`` tries again at the next renewal.

        Citations: SPEC.md#L149
        """
        line = f"{group} {what}\n".encode()
        try:
            self._send(line)
        except OSError:
            try:
                self._replace()
                self._send(line)
            except OSError:
                logger.error("cannot start a watchdog; group=%d unguarded", group)

    def _replace(self) -> None:
        """Start another and tell it every command still running."""
        logger.error("watchdog lost; starting another")
        self.process.poll()  # reap the dead one
        self.process = self._spawn()
        for fence in list(self.fences.values()):
            fence.announce()

    def _send(self, line: bytes) -> None:
        os.write(cast(IO[bytes], self.process.stdin).fileno(), line)

    def _spawn(self) -> subprocess.Popen:
        # Its own session: a signal to the server's group must not end it first.
        return subprocess.Popen(
            [sys.executable, "-I", "-S", _WATCHDOG],
            stdin=subprocess.PIPE,
            env={},  # it needs nothing, least of all the database URL
            start_new_session=True,
        )

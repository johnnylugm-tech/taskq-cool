"""Run one command and keep bounded, redacted output tails. [FR-02] [FR-08]

Citations: SPEC.md#L96; SPEC.md#L149-L150; 02-architecture/SAD.md#L247-L248
"""

import asyncio
import os
import shlex
import signal
import time
from contextlib import suppress
from typing import cast

from taskq_api.models.domain import RunResult
from taskq_api.models.redaction import REDACTED, redact
from taskq_api.service.fence import Fence

TAIL_LIMIT = 4096
_CHUNK_SIZE = 65536
# How long to wait for the readers and child to finish after a kill before
# abandoning them. A descendant that escaped the killed group can hold a pipe
# open so EOF never arrives; waiting without a bound would hang the worker.
_REAP_TIMEOUT = 5.0


async def _collect(stream: asyncio.StreamReader, buffer: bytearray) -> None:
    """Drain ``stream``, keeping one byte more than the tail limit."""
    while chunk := await stream.read(_CHUNK_SIZE):
        buffer.extend(chunk)
        del buffer[: -(TAIL_LIMIT + 1)]


def _tail(buffer: bytearray) -> str:
    """Decode and redact; a line cut by truncation is dropped first.

    NUL becomes U+FFFD, like an undecodable byte: the text columns the tail is
    stored in do not carry it (PostgreSQL rejects it).
    """
    data = bytes(buffer)
    if len(data) > TAIL_LIMIT:
        # The extra leading byte keeps a tail that starts on a line boundary.
        data = data.partition(b"\n")[2]
        if not data:
            return REDACTED
    return redact(data.decode(errors="replace").replace("\0", "\ufffd"))


def _child_env() -> dict[str, str]:
    """The parent environment without any service setting."""
    return {k: v for k, v in os.environ.items() if not k.startswith("TASKQ_")}


def _kill(process: asyncio.subprocess.Process) -> None:
    """Kill the child's process group, then the child itself."""
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    with suppress(ProcessLookupError):
        process.kill()


async def _spawn(command: str) -> asyncio.subprocess.Process:
    """Start ``command``, without a shell, as leader of its own process group."""
    return await asyncio.create_subprocess_exec(
        *shlex.split(command),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_child_env(),
        start_new_session=True,
    )


async def run_command(
    command: str, timeout: float, fence: Fence | None = None
) -> RunResult:
    """Execute ``command`` without a shell, bounded by ``timeout``. [FR-02] [FR-08]

    On timeout or cancellation the process group is killed and reaped;
    cancellation propagates. ``fence`` puts the group under the watchdog.

    Citations: SPEC.md#L96; SPEC.md#L149-L150; 02-architecture/SAD.md#L247-L248
    """
    started = time.monotonic()
    process = await _spawn(command)
    stdout, stderr = bytearray(), bytearray()
    completion = asyncio.gather(
        _collect(cast(asyncio.StreamReader, process.stdout), stdout),
        _collect(cast(asyncio.StreamReader, process.stderr), stderr),
        process.wait(),
    )
    timed_out = False
    try:
        if fence:
            fence.attach(process.pid)
        # Shielded so the readers keep draining the pipes after a timeout.
        await asyncio.wait_for(asyncio.shield(completion), timeout)
    except asyncio.TimeoutError:
        timed_out = True
    finally:
        if not completion.done():
            _kill(process)
        if fence:
            fence.detach()  # the group has ended or was just killed
        # Bound the reap: ``asyncio.wait`` (not ``wait_for``) so the task
        # timeout stays the only ``wait_for``. If an escaped descendant keeps a
        # pipe open past the bound, cancel the readers instead of hanging.
        done, _ = await asyncio.wait({completion}, timeout=_REAP_TIMEOUT)
        if not done:
            completion.cancel()
            with suppress(asyncio.CancelledError):
                await completion
    return RunResult(
        exit_code=process.returncode,
        stdout_tail=_tail(stdout),
        stderr_tail=_tail(stderr),
        duration_ms=int((time.monotonic() - started) * 1000),
        timed_out=timed_out,
    )

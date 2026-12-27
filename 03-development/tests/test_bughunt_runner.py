"""Bug-hunt repro: the runner must not hang reaping an escaped descendant.

Findings service/runner#1, service/runner.py#1, service/runner.py#4: the final
``await completion`` in ``run_command``'s ``finally`` had no timeout. A
descendant that escaped the killed process group (e.g. via ``setsid``) while
holding the inherited stdout/stderr pipe open left the output readers blocked
on an EOF that never arrived, so the awaiting worker hung forever.
"""

import asyncio
import contextlib
import os
import shlex
import signal
import sys
import time

import pytest

from taskq_api.service import runner
from taskq_api.service.runner import run_command


def _escaping_command(pidfile):
    """A command whose grandchild escapes the process group and holds the pipe.

    The direct child forks a grandchild into a new session (so the group kill
    cannot reach it) that keeps the inherited stdout/stderr write-end open, then
    exits at once. The reader pipe therefore never reaches EOF.
    """
    code = (
        "import os, sys, time\n"
        "pid = os.fork()\n"
        "if pid == 0:\n"
        "    os.setsid()\n"
        f"    open({str(pidfile)!r}, 'w').write(str(os.getpid()))\n"
        "    time.sleep(30)\n"
        "else:\n"
        "    os._exit(0)\n"
    )
    return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"


def test_bughunt_runner_escaped_descendant_does_not_hang(tmp_path, monkeypatch):
    pidfile = tmp_path / "escaped.pid"
    # Keep the bounded reap short so the test is fast; production uses a larger
    # value but the hang is the same regardless of the bound.
    monkeypatch.setattr(runner, "_REAP_TIMEOUT", 0.3, raising=False)
    command = _escaping_command(pidfile)

    def _reap_escaped():
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            text = pidfile.read_text().strip() if pidfile.exists() else ""
            if text:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(int(text), signal.SIGKILL)
                return
            time.sleep(0.02)

    try:

        async def scenario():
            # The task timeout fires at 0.3s; a correct, bounded reap returns
            # shortly after. The outer bound well under the suite hang guard
            # turns the defect into a clean failure instead of a process kill.
            result = await asyncio.wait_for(run_command(command, 0.3), 4.0)
            # Kill the escaped grandchild on the live loop and let the pipe
            # transport close cleanly before the loop is torn down.
            await asyncio.to_thread(_reap_escaped)
            await asyncio.sleep(0.1)
            return result

        try:
            result = asyncio.run(scenario())
        except (asyncio.TimeoutError, TimeoutError):
            pytest.fail("run_command hung reaping a descendant that escaped the group")
        assert result.timed_out
    finally:
        _reap_escaped()

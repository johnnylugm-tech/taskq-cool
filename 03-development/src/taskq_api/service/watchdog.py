"""Kill command groups when the server dies or stops renewing them. [FR-08]

stdin lines: "<pgid> <monotonic deadline>" watches a group, "<pgid> -" forgets it.

Citations: SPEC.md#L147-L150
"""

# pragma: no error-handling - a failure must end the process, which closes the pipe

import os
import select
import signal
import time


def _kill(group: int) -> None:
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _apply(watched: dict[int, float], line: bytes) -> None:
    group, at = line.split()
    if at == b"-":
        watched.pop(int(group), None)
    else:
        watched[int(group)] = float(at)


def _expire(watched: dict[int, float]) -> float:
    """Kill the overdue groups; return the seconds until the next one."""
    now = time.monotonic()
    for group in [g for g, at in watched.items() if at <= now]:
        _kill(group)
        del watched[group]
    return min([at - now for at in watched.values()] + [60.0])


def main(stream: int = 0) -> None:
    """Watch until ``stream`` closes, then kill every watched group. [FR-08]

    Citations: SPEC.md#L147-L150
    """
    watched: dict[int, float] = {}
    pending = b""
    while True:
        if not select.select([stream], [], [], _expire(watched))[0]:
            continue
        data = os.read(stream, 4096)
        if not data:
            break
        *lines, pending = (pending + data).split(b"\n")
        for line in lines:
            _apply(watched, line)
    for group in watched:
        _kill(group)


if __name__ == "__main__":
    # Only the server ends this process, by closing the pipe.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    main()

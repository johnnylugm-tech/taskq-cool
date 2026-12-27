"""Drive the running service once over HTTP for ``make verify-system``. [NFR-12]

Usage: ``smoke.py BASE_URL PROBE_PATH...``. Any unexpected answer raises.
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request

DEADLINE_SECONDS = 20.0


def _call(url: str, method: str = "GET", key: str = "", body: dict | None = None):
    """Send one request and decode the JSON answer. [NFR-12]"""
    request = urllib.request.Request(
        url,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"X-API-Key": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


def _wait_for(probe):
    """Retry ``probe`` until it returns a truthy value. [NFR-12]"""
    deadline = time.monotonic() + DEADLINE_SECONDS
    while True:
        try:
            if value := probe():
                return value
        except (urllib.error.URLError, ConnectionError):
            if time.monotonic() > deadline:
                raise
        if time.monotonic() > deadline:
            raise TimeoutError("smoke step did not finish in time")
        time.sleep(0.1)


def main(base: str, probes: list[str]) -> None:
    """Probe the service, then create and run one task. [NFR-12]"""
    for path in probes:
        _wait_for(lambda: _call(base + path))
        print(f"smoke: {path} ok")
    key = subprocess.run(
        [sys.executable, "-m", "taskq_api", "key", "create", "--scope", "write"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    task = _call(
        f"{base}/v1/tasks", "POST", key, {"name": "smoke", "command": "echo smoke"}
    )
    task_url = f"{base}/v1/tasks/{task['id']}"
    _call(f"{task_url}/run", "POST", key)
    runs = _wait_for(lambda: _call(f"{task_url}/runs", key=key)["items"])
    if runs[0]["exit_code"] != 0:
        raise RuntimeError(f"smoke run failed: {runs[0]}")
    print("smoke: task run ok")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])

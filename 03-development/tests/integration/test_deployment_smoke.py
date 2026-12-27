"""Deployment smoke: the delivered entry point under a real server."""

import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

SRC = Path(__file__).resolve().parents[2] / "src"


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_app_starts_and_health_endpoint_returns_200(env):
    command, path, expected_status = "uvicorn taskq_api.app:app", "/healthz", "200"
    port = _free_port()
    server = subprocess.Popen(
        [sys.executable, "-m", *shlex.split(command), "--port", str(port)],
        env={**os.environ, "PYTHONPATH": str(SRC)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 10
        while True:
            try:
                response = httpx.get(f"http://127.0.0.1:{port}{path}")
                break
            except httpx.TransportError:
                assert server.poll() is None, "server exited"
                assert time.monotonic() < deadline, "server did not start"
                time.sleep(0.05)
    finally:
        server.terminate()
        server.wait(timeout=10)

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)

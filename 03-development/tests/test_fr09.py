"""[FR-09] Health checks and observability (TDD-RED).

The real app runs in process on a private SQLite file under ``tmp_path``,
migrated by the real Alembic revisions. Nothing is mocked: an unavailable
database is a SQLite path whose directory does not exist. The healthcheck CLI
is also run out of process.

Contract GREEN must satisfy (SAD sections 2.2, 3.1, 3.5 and 4.1):

* ``GET /readyz`` answers 200 with a body holding ``"failed_checks": []``.
* A failed readiness check is a 503 problem+json of type ``/errors/not-ready``
  whose ``detail`` names the failing check ("database" or "migration").
* ``GET /v1/metrics`` (admin) answers
  ``{"task_counts": {<status>: <int>},
     "latency_ms": {"p50": .., "p95": .., "p99": ..},
     "rate_limit_rejections": <int>}``,
  the rejections summed over all keys.
* ``service.health.readiness`` and ``service.metrics.collect_metrics`` exist.
* ``python -m taskq_api healthcheck`` exits 0 when ready, non-zero otherwise.
"""

import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from taskq_api import __main__ as cli
from taskq_api.api import metrics as metrics_api
from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.models.domain import Run, Scope, Task, TaskStatus
from taskq_api.repository import schema_state
from taskq_api.repository.session import session_scope
from taskq_api.service import auth
from taskq_api.service import health as health_service
from taskq_api.service import metrics as metrics_service

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = PROJECT_ROOT / "03-development" / "src"
ALEMBIC_INI = PROJECT_ROOT / "alembic.ini"


class Env:
    """One private SQLite database and the apps opened on it."""

    def __init__(self, tmp_path, monkeypatch):
        self.tmp_path = tmp_path
        self._monkeypatch = monkeypatch
        self._apps = []
        self.db_url = f"sqlite:///{tmp_path / 'fr09.db'}"
        self.unreachable_url = f"sqlite:///{tmp_path / 'missing' / 'fr09.db'}"
        self.use(self.db_url)

    def use(self, db_url):
        self._monkeypatch.setenv("TASKQ_DB_URL", db_url)

    def upgrade(self, revision="head"):
        command.upgrade(Config(str(ALEMBIC_INI)), revision)

    def downgrade(self, revision):
        command.downgrade(Config(str(ALEMBIC_INI)), revision)

    def app(self):
        app = create_app(load_settings())
        self._apps.append(app)
        return app

    def close(self):
        for app in self._apps:
            app.state.session_factory.kw["bind"].dispose()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TASKQ_RATE_BURST", "1000")
    environment = Env(tmp_path, monkeypatch)
    yield environment
    environment.close()


def _key(app, scope):
    """Headers carrying a new key of ``scope``."""
    with session_scope(app.state.session_factory) as uow:
        return {"X-API-Key": auth.create_key(uow, scope)}


def _add_task(uow, status):
    task_id = str(uuid.uuid4())
    uow.tasks.add(
        Task(
            id=task_id,
            name=f"task-{task_id}",
            command="echo hi",
            status=status,
            created_at=datetime.now(timezone.utc),
        )
    )
    return task_id


def _add_result(uow, task_id, duration_ms):
    uow.results.add(
        Run(
            id=str(uuid.uuid4()),
            task_id=task_id,
            exit_code=0,
            stdout_tail="",
            stderr_tail="",
            duration_ms=duration_ms,
            finished_at=datetime.now(timezone.utc),
        )
    )


def test_fr09_healthz_returns_200_ok(env):
    path, expected_status, expected_value = "/healthz", "200", "ok"
    # Liveness must not depend on the database.
    env.use(env.unreachable_url)

    response = TestClient(env.app()).get(path)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status)
    result_health_status = response.json()["status"]
    # AC-9.1-body
    assert result_health_status == expected_value
    assert response.json() == {"status": "ok"}


def test_fr09_readyz_200_when_db_up_and_at_head(env):
    path, revision, expected_status = "/readyz", "head", "200"
    env.upgrade(revision)

    response = TestClient(env.app()).get(path)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_failed_checks = response.json()["failed_checks"]
    # AC-9.2-no-failure
    assert result_failed_checks == []
    assert callable(health_service.readiness)


def test_fr09_readyz_503_when_db_unavailable(env):
    expected_status, expected_type = "503", "/errors/not-ready"
    env.use(env.unreachable_url)

    response = TestClient(env.app()).get("/readyz")

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    result_type = response.json()["type"]
    # AC-9.3-type
    assert result_type == expected_type
    result_detail = response.json()["detail"]
    # AC-9.3-detail
    assert "database" in result_detail.lower()
    # NFR-04: the connection string is never echoed back.
    assert str(env.tmp_path) not in response.text


def test_fr09_readyz_503_after_downgrade_one_revision(env):
    downgrade_step, expected_status = "-1", "503"
    env.upgrade()
    client = TestClient(env.app())
    assert client.get("/readyz").status_code == 200

    env.downgrade(downgrade_step)
    # Same running app: readiness must be re-evaluated, not cached.
    response = client.get("/readyz")

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    assert response.json()["type"] == "/errors/not-ready"
    result_detail = response.json()["detail"]
    # AC-9.4-detail
    assert "migration" in result_detail.lower()


def test_fr09_metrics_reports_status_counts_latency_quantiles_rejections(
    env, monkeypatch
):
    done_count, failed_count, rejected_requests = "2", "1", "3"
    expected_status = "200"
    fast_rows, fast_ms = "60", "100"
    mid_rows, mid_ms = "37", "200"
    slow_rows, slow_ms = "3", "1000"
    # One token per key and practically no refill: every second request is 429.
    monkeypatch.setenv("TASKQ_RATE_BURST", "1")
    monkeypatch.setenv("TASKQ_RATE_PER_SEC", "0.001")
    env.upgrade()
    app = env.app()
    durations = (
        [int(fast_ms)] * int(fast_rows)
        + [int(mid_ms)] * int(mid_rows)
        + [int(slow_ms)] * int(slow_rows)
    )
    with session_scope(app.state.session_factory) as uow:
        done_ids = [_add_task(uow, TaskStatus.DONE) for _ in range(int(done_count))]
        for _ in range(int(failed_count)):
            _add_task(uow, TaskStatus.FAILED)
        for index, duration_ms in enumerate(durations):
            _add_result(uow, done_ids[index % len(done_ids)], duration_ms)
    client = TestClient(app)
    # Rejections are spread over two keys so that they have to be summed.
    rejected_statuses = []
    for rejections in (int(rejected_requests) - 1, 1):
        headers = _key(app, Scope.READ)
        client.get("/v1/tasks", headers=headers)
        rejected_statuses += [
            client.get("/v1/tasks", headers=headers).status_code
            for _ in range(rejections)
        ]
    assert rejected_statuses == [429] * int(rejected_requests)

    response = client.get("/v1/metrics", headers=_key(app, Scope.ADMIN))

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    body = response.json()
    result_done_count = body["task_counts"]["done"]
    # AC-9.5-counts
    assert result_done_count == int(done_count)
    result_failed_count = body["task_counts"]["failed"]
    # AC-9.5-failed
    assert result_failed_count == int(failed_count)
    result_rejected_count = body["rate_limit_rejections"]
    # AC-9.5-rejections
    assert result_rejected_count == int(rejected_requests)
    result_quantiles = body["latency_ms"]
    # AC-9.5-quantiles
    assert all(q in result_quantiles for q in ["p50", "p95", "p99"])
    # AC-9.5-p50
    assert result_quantiles["p50"] == int(fast_ms)
    # AC-9.5-p95
    assert result_quantiles["p95"] == int(mid_ms)
    # AC-9.5-p99
    assert result_quantiles["p99"] == int(slow_ms)
    assert callable(metrics_service.collect_metrics)


def test_fr09_metrics_requires_admin_scope(env):
    held_scope, path, expected_status = "write", "/v1/metrics", "403"
    env.upgrade()
    app = env.app()

    response = TestClient(app).get(path, headers=_key(app, Scope(held_scope)))

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_type = response.json()["type"]
    # AC-9.5-forbidden
    assert result_type == "/errors/forbidden"
    assert path in {route.path for route in metrics_api.router.routes}


def test_fr09_cli_healthcheck_exits_nonzero_when_not_ready(env):
    argv, revision = "healthcheck", "base"
    child_env = os.environ.copy()
    child_env["PYTHONPATH"] = (
        str(SRC_ROOT) + os.pathsep + child_env.get("PYTHONPATH", "")
    )

    def healthcheck():
        # Out of process: the real entry point and its real exit status.
        return subprocess.run(
            [sys.executable, "-m", "taskq_api", argv],
            env=child_env,
            cwd=env.tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
        )

    env.upgrade()
    env.downgrade(revision)
    not_ready = healthcheck()

    result_exit_code = not_ready.returncode
    # CLI-healthcheck
    assert result_exit_code != 0
    # An unknown subcommand also exits non-zero; that is not a health check.
    assert "invalid choice" not in not_ready.stderr
    assert cli.main([argv]) != 0

    env.upgrade()
    ready = healthcheck()
    assert ready.returncode == 0, ready.stderr
    assert cli.main([argv]) == 0


def test_fr09_metrics_latency_is_null_without_runs(env):
    env.upgrade()
    app = env.app()

    with session_scope(app.state.session_factory) as uow:
        collected = metrics_service.collect_metrics(uow)

    assert collected["latency_ms"] == {"p50": None, "p95": None, "p99": None}
    assert set(collected["task_counts"].values()) == {0}
    assert collected["rate_limit_rejections"] == 0


def test_fr09_upgrade_head_makes_database_ready(env):
    app = env.app()

    schema_state.upgrade_head()

    current = schema_state.current_revision(app.state.session_factory)
    assert current == schema_state.head_revision()
    assert TestClient(app).get("/readyz").status_code == 200

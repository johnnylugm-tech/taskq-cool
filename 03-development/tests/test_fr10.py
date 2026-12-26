"""[FR-10] Error contract, RFC 7807 (TDD-RED).

The real app runs in process on a private SQLite file under ``tmp_path``,
migrated by the real Alembic revisions. The only substitution is a service
function that raises, to provoke an unexpected 500.

Contract GREEN must satisfy (SAD sections 2.2, 3 and 4):

* Every non-2xx response, including the framework's 404/405 and unexpected
  exceptions, is ``application/problem+json``.
* The body has ``type``, ``title``, ``status``, ``detail``, ``instance`` and
  ``correlation_id``; ``detail`` never carries exception text.
* ``X-Correlation-Id`` equals the body's ``correlation_id``, and that id is
  written to the server log (the ``taskq_api`` logger).
"""

import io
import logging
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.models.domain import Scope
from taskq_api.repository.session import session_scope
from taskq_api.service import auth
from taskq_api.service import tasks as task_service

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
PROBLEM_MEDIA = "application/problem+json"
PROBLEM_FIELDS = ["type", "title", "status", "detail", "instance", "correlation_id"]


class Env:
    """One private SQLite database and the apps opened on it."""

    def __init__(self, tmp_path, monkeypatch):
        self._monkeypatch = monkeypatch
        self._apps = []
        self.unreachable_url = f"sqlite:///{tmp_path / 'missing' / 'fr10.db'}"
        monkeypatch.setenv("TASKQ_DB_URL", f"sqlite:///{tmp_path / 'fr10.db'}")
        command.upgrade(Config(str(ALEMBIC_INI)), "head")

    def use_unreachable_database(self):
        self._monkeypatch.setenv("TASKQ_DB_URL", self.unreachable_url)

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


def _client(app):
    # An unexpected exception must be observed as the response a caller gets.
    return TestClient(app, raise_server_exceptions=False)


def _key(app, scope):
    """Headers carrying a new key of ``scope``."""
    with session_scope(app.state.session_factory) as uow:
        return {"X-API-Key": auth.create_key(uow, scope)}


def _get_unknown_task(app):
    headers = _key(app, Scope.READ)
    return _client(app).get(f"/v1/tasks/{uuid.uuid4()}", headers=headers)


def _get_with_raising_service(app, monkeypatch, exception_text):
    """A request whose handler raises ``RuntimeError(exception_text)``."""

    def explode(*args, **kwargs):
        raise RuntimeError(exception_text)

    headers = _key(app, Scope.READ)
    monkeypatch.setattr(task_service, "get_task", explode)
    return _client(app).get(f"/v1/tasks/{uuid.uuid4()}", headers=headers)


def _capture_server_log(monkeypatch, caplog):
    """Return a reader of everything logged, as formatted by the app too.

    Call after ``create_app``, which installs the ``taskq_api`` handler.
    """
    caplog.set_level(logging.DEBUG)
    stream = io.StringIO()
    for handler in logging.getLogger("taskq_api").handlers:
        if isinstance(handler, logging.StreamHandler):
            monkeypatch.setattr(handler, "stream", stream)
    return lambda: stream.getvalue() + caplog.text


def _assert_problem_contract(response):
    """AC-10.1, AC-10.2 and the header half of AC-10.4."""
    assert response.headers["content-type"].startswith(PROBLEM_MEDIA), response.text
    body = response.json()
    assert set(PROBLEM_FIELDS) <= set(body), body
    assert body["correlation_id"]
    assert response.headers["x-correlation-id"] == body["correlation_id"]


def test_fr10_status_to_type_mapping(env):
    expected_status, expected_type = "422", "/errors/validation"
    app = env.app()

    response = _client(app).post(
        "/v1/tasks",
        json={"name": "empty", "command": ""},
        headers=_key(app, Scope.WRITE),
    )

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_type = response.json()["type"]
    # AC-10.5-type
    assert result_type == expected_type
    result_body_status = response.json()["status"]
    # AC-10.5-body-status
    assert result_body_status == int(expected_status)
    _assert_problem_contract(response)


def test_fr10_status_to_type_mapping_401(env):
    expected_status, expected_type = "401", "/errors/unauthenticated"

    response = _client(env.app()).get("/v1/tasks")

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_type = response.json()["type"]
    # AC-10.5-type
    assert result_type == expected_type
    result_body_status = response.json()["status"]
    # AC-10.5-body-status
    assert result_body_status == int(expected_status)
    _assert_problem_contract(response)


def test_fr10_status_to_type_mapping_403(env):
    expected_status, expected_type = "403", "/errors/forbidden"
    app = env.app()

    response = _client(app).post(
        "/v1/tasks",
        json={"name": "low", "command": "echo hi"},
        headers=_key(app, Scope.READ),
    )

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_type = response.json()["type"]
    # AC-10.5-type
    assert result_type == expected_type
    result_body_status = response.json()["status"]
    # AC-10.5-body-status
    assert result_body_status == int(expected_status)
    _assert_problem_contract(response)


def test_fr10_status_to_type_mapping_404(env):
    expected_status, expected_type = "404", "/errors/not-found"

    response = _get_unknown_task(env.app())

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_type = response.json()["type"]
    # AC-10.5-type
    assert result_type == expected_type
    result_body_status = response.json()["status"]
    # AC-10.5-body-status
    assert result_body_status == int(expected_status)
    _assert_problem_contract(response)


def test_fr10_status_to_type_mapping_409(env):
    expected_status, expected_type = "409", "/errors/conflict"
    app = env.app()
    client = _client(app)
    headers = _key(app, Scope.WRITE)
    task = {"name": "twice", "command": "echo hi"}
    assert client.post("/v1/tasks", json=task, headers=headers).status_code == 201

    response = client.post("/v1/tasks", json=task, headers=headers)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_type = response.json()["type"]
    # AC-10.5-type
    assert result_type == expected_type
    result_body_status = response.json()["status"]
    # AC-10.5-body-status
    assert result_body_status == int(expected_status)
    _assert_problem_contract(response)


def test_fr10_status_to_type_mapping_429(env, monkeypatch):
    expected_status, expected_type = "429", "/errors/rate-limited"
    # One token and practically no refill: the second request is rejected.
    monkeypatch.setenv("TASKQ_RATE_BURST", "1")
    monkeypatch.setenv("TASKQ_RATE_PER_SEC", "0.001")
    app = env.app()
    client = _client(app)
    headers = _key(app, Scope.READ)
    assert client.get("/v1/tasks", headers=headers).status_code == 200

    response = client.get("/v1/tasks", headers=headers)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_type = response.json()["type"]
    # AC-10.5-type
    assert result_type == expected_type
    result_body_status = response.json()["status"]
    # AC-10.5-body-status
    assert result_body_status == int(expected_status)
    assert "retry-after" in response.headers
    _assert_problem_contract(response)


def test_fr10_status_to_type_mapping_503(env):
    path, expected_status, expected_type = "/v1/tasks", "503", "/errors/not-ready"
    env.use_unreachable_database()

    # A key is sent so that authentication has to reach the database.
    response = _client(env.app()).get(path, headers={"X-API-Key": "any-key"})

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_type = response.json()["type"]
    # AC-10.5-type
    assert result_type == expected_type
    result_body_status = response.json()["status"]
    # AC-10.5-body-status
    assert result_body_status == int(expected_status)
    _assert_problem_contract(response)


def test_fr10_status_to_type_mapping_500(env, monkeypatch):
    expected_status, expected_type = "500", "/errors/internal"

    response = _get_with_raising_service(env.app(), monkeypatch, "boom")

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    assert response.headers["content-type"].startswith(PROBLEM_MEDIA), response.text
    result_type = response.json()["type"]
    # AC-10.5-type
    assert result_type == expected_type
    result_body_status = response.json()["status"]
    # AC-10.5-body-status
    assert result_body_status == int(expected_status)
    _assert_problem_contract(response)


def test_fr10_all_non_2xx_responses_are_problem_json(env):
    method, path, expected_status = "GET", "/no-such-route", "404"
    expected_media = "application/problem+json"

    response = _client(env.app()).request(method, path)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_content_type = response.headers["content-type"]
    # AC-10.1-media
    assert expected_media in result_content_type
    _assert_problem_contract(response)


def test_fr10_all_non_2xx_responses_are_problem_json_405(env):
    method, path, expected_status = "PUT", "/healthz", "405"
    expected_media = "application/problem+json"

    response = _client(env.app()).request(method, path)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_content_type = response.headers["content-type"]
    # AC-10.1-media
    assert expected_media in result_content_type
    assert response.json()["status"] == int(expected_status)
    # The framework's Allow header must survive the problem+json override.
    assert "GET" in response.headers["allow"]
    _assert_problem_contract(response)


def test_fr10_problem_body_has_required_fields(env):
    expected_status = "404"

    response = _get_unknown_task(env.app())

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_body = response.json()
    # AC-10.2-fields
    assert all(
        k in result_body
        for k in ["type", "title", "status", "detail", "instance", "correlation_id"]
    )
    assert result_body["instance"] == response.request.url.path


def test_fr10_detail_hides_sql_stack_paths_schema(env, monkeypatch):
    exception_text = "SELECT * FROM tasks at /srv/app.py Traceback"
    expected_status = "500"

    response = _get_with_raising_service(env.app(), monkeypatch, exception_text)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    assert response.headers["content-type"].startswith(PROBLEM_MEDIA), response.text
    result_detail = response.json()["detail"]
    # AC-10.3-no-echo
    assert all(f not in result_detail for f in ["SELECT", "tasks", "/srv/", "Traceback"])
    # A fixed safe string: it does not depend on what was raised.
    other = _get_with_raising_service(env.app(), monkeypatch, "something else")
    assert result_detail == other.json()["detail"]


def test_fr10_correlation_id_in_header_body_and_log(env, monkeypatch, caplog):
    expected_status = "404"
    app = env.app()
    read_log = _capture_server_log(monkeypatch, caplog)

    response = _get_unknown_task(app)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_header_correlation_id = response.headers.get("x-correlation-id")
    result_body_correlation_id = response.json().get("correlation_id")
    assert result_body_correlation_id
    # AC-10.4-header
    assert result_header_correlation_id == result_body_correlation_id
    result_log_text = read_log()
    # AC-10.4-log
    assert result_body_correlation_id in result_log_text
    # Each request gets its own id.
    second = _get_unknown_task(app)
    assert second.json()["correlation_id"] != result_body_correlation_id


def test_fr10_unexpected_exception_returns_500_internal(env, monkeypatch):
    raised, expected_status, expected_type = "RuntimeError", "500", "/errors/internal"

    response = _get_with_raising_service(env.app(), monkeypatch, raised)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    assert response.headers["content-type"].startswith(PROBLEM_MEDIA), response.text
    result_type = response.json()["type"]
    # AC-10.5-internal
    assert result_type == expected_type
    assert raised not in response.text


def test_sec_t10_internal_error_body_is_generic(env, monkeypatch):
    exception_text, expected_status = "password=hunter2 /var/db", "500"

    response = _get_with_raising_service(env.app(), monkeypatch, exception_text)

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_body_text = response.text
    # T-10-generic
    assert exception_text not in result_body_text
    assert "hunter2" not in result_body_text
    assert "/var/db" not in result_body_text
    _assert_problem_contract(response)


def test_sec_t12_correlation_id_in_response_and_log(env, monkeypatch, caplog):
    expected_status = "500"
    app = env.app()
    read_log = _capture_server_log(monkeypatch, caplog)

    response = _get_with_raising_service(app, monkeypatch, "boom")

    result_status_code = response.status_code
    # status-matches
    assert result_status_code == int(expected_status), response.text
    result_header_correlation_id = response.headers.get("x-correlation-id", "")
    # T-12-header
    assert len(result_header_correlation_id) > 0
    result_log_text = read_log()
    # T-12-log
    assert result_header_correlation_id in result_log_text
    assert response.json()["correlation_id"] == result_header_correlation_id

"""[FR-04] Scope authorization (TDD-RED).

The real ``authorize`` dependency is exercised; nothing in the auth path is
mocked. Everything runs in process, against a private SQLite file under
``tmp_path``.

Contract GREEN must satisfy (SAD sections 2.2, 3.2 and 3.5):

* ``taskq_api.errors.ForbiddenError`` is a ``ProblemError`` with status 403 and
  type ``/errors/forbidden``.
* ``taskq_api.service.auth.require_scope(held: Scope, required: Scope) -> None``
  returns when ``held`` includes ``required`` (read < write < admin) and raises
  ``ForbiddenError`` otherwise.
* ``taskq_api.api.deps.authorize(security_scopes, request, api_key)`` enforces
  the declared scopes and denies when none is declared.
"""

import inspect
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.security import SecurityScopes
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import create_engine, event
from starlette.requests import Request

from taskq_api.api import runs as runs_routes
from taskq_api.api import tasks as tasks_routes
from taskq_api.api.deps import authorize, get_session, get_uow
from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.errors import ForbiddenError
from taskq_api.models.domain import Scope
from taskq_api.repository.orm import Base
from taskq_api.repository.session import request_session, session_scope
from taskq_api.service import auth

ZERO_UUID = "00000000-0000-0000-0000-000000000000"
HTTP_METHODS = {"get", "put", "post", "delete", "patch", "head", "options", "trace"}
RANK = {"read": 1, "write": 2, "admin": 3}
# SPEC FR-01/02 tables. Any /v1 operation not listed as read needs more than read.
READ_OPERATIONS = {
    ("GET", "/v1/tasks"),
    ("GET", "/v1/tasks/{task_id}"),
    ("GET", "/v1/tasks/{task_id}/runs"),
}
WRITE_OPERATIONS = {("POST", "/v1/tasks"), ("POST", "/v1/tasks/{task_id}/run")}
ADMIN_OPERATIONS = {("DELETE", "/v1/tasks/{task_id}")}


class Harness:
    """One isolated app, database and client."""

    def __init__(self, app, client):
        self.app = app
        self.client = client

    def create_key(self, scope):
        with session_scope(self.app.state.session_factory) as uow:
            return auth.create_key(uow, Scope(scope))

    def request(self, method, path, api_key, **kwargs):
        return self.client.request(
            method, path, headers={"X-API-Key": api_key}, **kwargs
        )

    def create_task(self, api_key, name="fr04-task"):
        response = self.request(
            "POST", "/v1/tasks", api_key, json={"name": name, "command": "echo hi"}
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def v1_operations(self):
        return {
            (method.upper(), path)
            for path, item in self.app.openapi()["paths"].items()
            if path.startswith("/v1/")
            for method in item
            if method in HTTP_METHODS
        }


@pytest.fixture
def harness(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'fr04.db'}"
    monkeypatch.setenv("TASKQ_DB_URL", db_url)
    monkeypatch.chdir(tmp_path)
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    app = create_app(load_settings())
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Harness(app, client)
    app.state.session_factory.kw["bind"].dispose()


def _is_allowed(held_scope, required_scope):
    try:
        auth.require_scope(Scope(held_scope), Scope(required_scope))
    except ForbiddenError:
        return False
    return True


def _concrete(path):
    return re.sub(r"\{[^}]+\}", ZERO_UUID, path)


def _api_routes(routes):
    """Every APIRoute, descending into included routers."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        included = getattr(route, "original_router", None)
        if included is not None:
            yield from _api_routes(included.routes)


def _assert_problem_content_type(response):
    assert response.headers["content-type"].startswith("application/problem+json")


def test_fr04_scope_hierarchy_read_write_admin():
    held_scope, required_scope, expected_allowed = "read", "read", "True"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_scope_read_requires_write():
    held_scope, required_scope, expected_allowed = "read", "write", "False"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_scope_read_requires_admin():
    held_scope, required_scope, expected_allowed = "read", "admin", "False"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_scope_write_requires_read():
    held_scope, required_scope, expected_allowed = "write", "read", "True"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_scope_write_requires_write():
    held_scope, required_scope, expected_allowed = "write", "write", "True"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_scope_write_requires_admin():
    held_scope, required_scope, expected_allowed = "write", "admin", "False"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_scope_admin_requires_read():
    held_scope, required_scope, expected_allowed = "admin", "read", "True"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_scope_admin_requires_write():
    held_scope, required_scope, expected_allowed = "admin", "write", "True"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_scope_admin_requires_admin():
    held_scope, required_scope, expected_allowed = "admin", "admin", "True"

    result_allowed = _is_allowed(held_scope, required_scope)

    assert result_allowed == (expected_allowed == "True")  # AC-4.1-hierarchy


def test_fr04_insufficient_scope_returns_403_problem_json(harness):
    held_scope, method, route = "read", "POST", "/v1/tasks"
    expected_status, expected_type = "403", "/errors/forbidden"
    key = harness.create_key(held_scope)

    response = harness.request(
        method, route, key, json={"name": "denied", "command": "echo hi"}
    )

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    _assert_problem_content_type(response)
    result_type = response.json()["type"]
    assert result_type == expected_type  # AC-4.2-type
    assert response.json()["status"] == int(expected_status)
    # The handler never ran.
    assert harness.request("GET", route, key).json()["items"] == []


def test_fr04_forbidden_body_identical_for_existing_and_unknown_id(harness):
    held_scope, method, unknown_id = "write", "DELETE", ZERO_UUID
    expected_status = "403"
    key = harness.create_key(held_scope)
    existing_id = harness.create_task(key)

    existing = harness.request(method, f"/v1/tasks/{existing_id}", key)
    unknown = harness.request(method, f"/v1/tasks/{unknown_id}", key)

    for response in (existing, unknown):
        result_status_code = response.status_code
        assert result_status_code == int(expected_status)  # status-matches
        _assert_problem_content_type(response)
    ignored = {"correlation_id", "instance"}
    result_body_existing_normalized = {
        k: v for k, v in existing.json().items() if k not in ignored
    }
    result_body_unknown_normalized = {
        k: v for k, v in unknown.json().items() if k not in ignored
    }
    # AC-4.3-same-body
    assert result_body_existing_normalized == result_body_unknown_normalized
    assert existing_id not in str(result_body_existing_normalized)
    assert harness.request("GET", f"/v1/tasks/{existing_id}", key).status_code == 200


def test_fr04_every_v1_route_uses_single_scope_dependency(harness):
    route_prefix, expected_dependency = "/v1", "authorize"
    routes = [
        r for r in _api_routes(harness.app.routes) if r.path.startswith(route_prefix)
    ]
    # The walk must not miss any published operation.
    assert {(m, r.path) for r in routes for m in r.methods} == harness.v1_operations()

    providers = (get_session, get_uow)  # they hand out data, they gate nothing
    result_route_dependencies = []
    for route in routes:
        gates = [
            d for d in route.dependant.dependencies if d.call not in providers
        ]
        assert len(gates) == 1, (route.path, gates)
        assert gates[0].call is authorize, route.path
        assert gates[0].own_oauth_scopes, f"{route.path} declares no scope"
        result_route_dependencies.append(gates[0].call.__name__)

    assert len(result_route_dependencies) > 0  # AC-4.4-nonempty
    # AC-4.4-single
    assert all(d == expected_dependency for d in result_route_dependencies)
    # The decision is not repeated in the handlers.
    for module in (tasks_routes, runs_routes):
        source = inspect.getsource(module)
        assert "require_scope" not in source, module.__name__
        assert "ForbiddenError" not in source, module.__name__


def test_sec_t02_every_v1_route_enforces_scope(harness):
    held_scope, expected_status = "read", "403"
    key = harness.create_key(held_scope)
    operations = harness.v1_operations()
    assert WRITE_OPERATIONS | ADMIN_OPERATIONS <= operations
    restricted = sorted(operations - READ_OPERATIONS)

    result_status_codes = [
        harness.request(method, _concrete(route), key).status_code
        for method, route in restricted
    ]

    assert len(result_status_codes) > 0  # T-02-nonempty
    # T-02-all
    assert all(s == int(expected_status) for s in result_status_codes), list(
        zip(restricted, result_status_codes)
    )
    # A write key is still short of every admin route.
    write_key = harness.create_key("write")
    for method, route in ADMIN_OPERATIONS:
        response = harness.request(method, _concrete(route), write_key)
        assert response.status_code == int(expected_status), (method, route)
    # Read routes stay open to the read key, so the gate does not deny everyone.
    assert harness.request("GET", "/v1/tasks", key).status_code == 200


def test_sec_t03_forbidden_hides_existence(harness):
    held_scope, unknown_id, expected_status = "read", ZERO_UUID, "403"
    admin_key = harness.create_key("admin")
    existing_id = harness.create_task(admin_key)
    key = harness.create_key(held_scope)
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    def task_query_count():
        return sum(bool(re.search(r"\b(tasks|task_results)\b", s)) for s in statements)

    engine = harness.app.state.session_factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", record)
    try:
        responses = [
            harness.request(method, f"/v1/tasks/{task_id}{suffix}", key)
            for task_id in (existing_id, unknown_id)
            for method, suffix in (("DELETE", ""), ("POST", "/run"))
        ]
        result_task_query_count = task_query_count()
        # Control: the counter does see a permitted lookup.
        statements.clear()
        harness.request("GET", f"/v1/tasks/{unknown_id}", key)
        control_count = task_query_count()
    finally:
        event.remove(engine, "before_cursor_execute", record)

    for response in responses:
        result_status_code = response.status_code
        assert result_status_code == int(expected_status)  # status-matches
        _assert_problem_content_type(response)
    assert result_task_query_count == 0  # T-03-no-lookup
    assert control_count > 0


def test_fr04_route_without_declared_scope_is_denied(harness):
    held_scope, declared_scopes, expected_allowed = "admin", "", "False"
    key = harness.create_key(held_scope)
    request = Request(
        {"type": "http", "method": "GET", "path": "/v1/x", "headers": [],
         "app": harness.app}
    )

    def call(scopes):
        with request_session(harness.app.state.session_factory) as session:
            try:
                authorize(SecurityScopes(scopes=scopes), request, session, key)
            except ForbiddenError:
                return False
        return True

    # Control: the same key and request pass when a scope is declared.
    assert call(["admin"])

    result_allowed = call(declared_scopes.split())

    assert result_allowed == (expected_allowed == "True")  # T-02-no-scope-denied


@given(held=st.sampled_from(Scope), required=st.sampled_from(Scope))
def test_fr04_scope_monotonicity_property(held, required):
    result_held_rank, result_required_rank = RANK[held.value], RANK[required.value]

    try:
        auth.require_scope(held, required)
        result_allowed = True
    except ForbiddenError:
        result_allowed = False

    assert result_allowed == (result_held_rank >= result_required_rank)  # PROP-FR04-monotonic

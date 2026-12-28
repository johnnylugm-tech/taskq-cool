"""CR-03 repro: text the database cannot hold reached the driver. [FR-01] [FR-06]

On PostgreSQL it gave 500. When the driver failed while converting a parameter
it also left the pooled connection out of step, so later requests failed too.
"""

import base64
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.repository import schema_state
from taskq_api.repository.session import make_session_factory, session_scope
from taskq_api.service import auth


@pytest.fixture
def db_url(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'cr03.db'}"
    monkeypatch.setenv("TASKQ_DB_URL", url)
    schema_state.upgrade_head()
    return url


@pytest.fixture
def client(db_url):
    with session_scope(make_session_factory(db_url, 1)) as uow:
        headers = {"X-API-Key": auth.create_key(uow, "admin")}
    app = create_app(load_settings())
    with TestClient(app, raise_server_exceptions=False, headers=headers) as test_client:
        yield test_client


@pytest.mark.parametrize("escape", ["\\u0000", "\\ud800"], ids=["nul", "surrogate"])
@pytest.mark.parametrize("field", ["name", "command"])
def test_cr03_unstorable_text_is_rejected(client, field, escape):
    body = json.dumps({"name": "n", "command": "echo", field: "a@b"})

    result = client.post(
        "/v1/tasks",
        content=body.replace("@", escape),
        headers={"Content-Type": "application/json"},
    )

    assert (result.status_code, result.json()["type"]) == (422, "/errors/validation")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/tasks/%00"),
        ("DELETE", "/v1/tasks/%00"),
        ("POST", "/v1/tasks/%00/run"),
        ("GET", "/v1/tasks/%00/runs"),
    ],
)
def test_cr03_nul_in_a_task_id_is_not_found_without_a_query(client, method, path):
    result_parameters = []

    def record(conn, cursor, statement, parameters, context, executemany):
        result_parameters.append(repr(parameters))

    event.listen(Engine, "before_cursor_execute", record)
    try:
        result = client.request(method, path)
    finally:
        event.remove(Engine, "before_cursor_execute", record)

    assert (result.status_code, result.json()["type"]) == (404, "/errors/not-found")
    assert not [p for p in result_parameters if "\\x00" in p]


@pytest.mark.parametrize(
    "instant", ["0001-01-01T00:00:00+23:59", "9999-12-31T23:59:59-23:59"]
)
def test_cr03_cursor_time_outside_utc_range_is_rejected(client, instant):
    payload = json.dumps([instant, str(uuid.uuid4())]).encode()
    cursor = base64.urlsafe_b64encode(payload).decode().rstrip("=")

    result = client.get("/v1/tasks", params={"cursor": cursor})

    assert (result.status_code, result.json()["type"]) == (422, "/errors/validation")


def _two_driver_connections(factory):
    with factory() as one, factory() as two:
        return [s.connection().connection.dbapi_connection for s in (one, two)]


def _kept(before, after):
    return sum(any(old is new for new in after) for old in before)


def test_cr03_only_the_connection_the_driver_broke_is_dropped(db_url):
    factory = make_session_factory(db_url, 2)
    before = _two_driver_connections(factory)

    with pytest.raises(UnicodeEncodeError), factory() as session:
        session.execute(text("SELECT :value"), {"value": "\ud800"})

    assert _kept(before, _two_driver_connections(factory)) == 1


def test_cr03_connections_are_kept_after_a_database_error(db_url):
    factory = make_session_factory(db_url, 2)
    before = _two_driver_connections(factory)
    insert = text("INSERT INTO tags (id, name) VALUES (1, 'a'), (1, 'b')")

    with pytest.raises(IntegrityError), factory() as session:
        session.execute(insert)

    assert _kept(before, _two_driver_connections(factory)) == 2

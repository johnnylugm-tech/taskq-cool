"""Fixtures for the tests that need a real PostgreSQL server.

They live outside ``03-development/tests`` because that suite must run without
a server and without skips (NFR-09). ``TASKQ_TEST_PG_URL`` names a superuser
on a disposable server; a missing one is an error here, never a skip.
"""

import os
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.models.domain import Scope
from taskq_api.repository import schema_state
from taskq_api.repository.session import session_scope
from taskq_api.service import auth


def wait_until(condition, limit=10.0):
    """Poll ``condition`` and return its first true value."""
    deadline = time.monotonic() + limit
    while not (value := condition()):
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.05)
    return value


class Database:
    """One private database, its own role, and a superuser's view of both."""

    def __init__(self, server_url):
        self.name = f"taskq_{uuid.uuid4().hex[:12]}"
        self._server = create_engine(
            server_url, poolclass=NullPool, isolation_level="AUTOCOMMIT"
        )
        self.admin("CREATE ROLE {} LOGIN PASSWORD 'pw'")
        self.admin("CREATE DATABASE {0} OWNER {0}")
        url = make_url(server_url).set(database=self.name)
        self._inside = create_engine(
            url, poolclass=NullPool, isolation_level="AUTOCOMMIT"
        )
        self.url = url.set(username=self.name, password="pw")

    def admin(self, statement):
        with self._server.connect() as connection:
            connection.execute(text(statement.format(self.name)))

    def query(self, statement, **values):
        with self._inside.connect() as connection:
            result = connection.execute(text(statement), values)
            return [tuple(row) for row in result] if result.returns_rows else []

    def refuse(self):
        """Refuse new connections and cut the open ones."""
        self.admin("ALTER ROLE {} CONNECTION LIMIT 0")
        self.admin(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE usename = '{}'"
        )

    def accept(self):
        self.admin("ALTER ROLE {} CONNECTION LIMIT -1")

    def drop(self):
        self.admin("DROP DATABASE {} WITH (FORCE)")
        self.admin("DROP ROLE {}")


@pytest.fixture
def db(monkeypatch):
    database = Database(os.environ["TASKQ_TEST_PG_URL"])
    monkeypatch.setenv(
        "TASKQ_DB_URL", database.url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv("TASKQ_RATE_BURST", "100000")
    yield database
    database.drop()


class Service:
    """The app on a migrated database, driven over HTTP with an admin key."""

    def __init__(self, database, monkeypatch):
        self.db = database
        self._monkeypatch = monkeypatch
        self._clients = []
        schema_state.upgrade_head()

    def start(self, **variables):
        for name, value in variables.items():
            self._monkeypatch.setenv(f"TASKQ_{name.upper()}", str(value))
        client = TestClient(create_app(load_settings()), raise_server_exceptions=False)
        client.__enter__()
        self._clients.append(client)
        with session_scope(client.app.state.session_factory) as uow:
            client.headers["X-API-Key"] = auth.create_key(uow, Scope.ADMIN)
        return client

    def stop(self, client):
        self._clients.remove(client)
        client.__exit__(None, None, None)
        client.app.state.session_factory.kw["bind"].dispose()

    def close(self):
        for client in list(self._clients):
            self.stop(client)

    def task(self, client, name, command):
        response = client.post("/v1/tasks", json={"name": name, "command": command})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def state(self, task_id):
        """Status, whether a run holds the task, and the number of results."""
        ((status, held, results),) = self.db.query(
            "SELECT status, active_run_id IS NOT NULL,"
            " (SELECT count(*) FROM task_results WHERE task_id = tasks.id)"
            " FROM tasks WHERE id = :id",
            id=task_id,
        )
        return status, held, results


@pytest.fixture
def service(db, monkeypatch):
    running = Service(db, monkeypatch)
    yield running
    db.accept()
    running.close()

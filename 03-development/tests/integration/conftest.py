"""Shared integration setup: the real app over ASGI on a migrated SQLite file."""

import asyncio
import io
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, func, select

from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.models.domain import Scope
from taskq_api.repository import schema_state
from taskq_api.repository.session import session_scope
from taskq_api.service import auth

SCRIPTS = Path(__file__).resolve().parents[2] / "src" / "migrations"


class Env:
    """One migrated database file and the apps opened on it."""

    def __init__(self, tmp_path, monkeypatch):
        self.monkeypatch = monkeypatch
        self.tmp_path = tmp_path
        self.db_path = tmp_path / "integration.db"
        self.db_url = f"sqlite:///{self.db_path}"
        self._apps = []
        monkeypatch.setenv("TASKQ_DB_URL", self.db_url)
        monkeypatch.setenv("TASKQ_RATE_BURST", "1000000")
        monkeypatch.chdir(tmp_path)
        schema_state.upgrade_head()

    def app(self, **variables):
        """Build an app; keyword ``rate_burst`` sets ``TASKQ_RATE_BURST``."""
        for name, value in variables.items():
            self.monkeypatch.setenv(f"TASKQ_{name.upper()}", value)
        app = create_app(load_settings())
        self._apps.append(app)
        return app

    def headers(self, app, scope=Scope.ADMIN):
        with session_scope(app.state.session_factory) as uow:
            return {"X-API-Key": auth.create_key(uow, scope)}

    def close(self):
        for app in self._apps:
            app.state.session_factory.kw["bind"].dispose()


@pytest.fixture
def env(tmp_path, monkeypatch):
    environment = Env(tmp_path, monkeypatch)
    yield environment
    environment.close()


@asynccontextmanager
async def serving(app):
    """The app with its lifespan, reached through the ASGI transport."""
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            yield client


def request(app, method, path, **kwargs):
    """One request against a fresh lifespan."""

    async def send():
        async with serving(app) as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


async def finished_runs(client, task_id, headers, limit=10.0):
    """Poll the run history until a run is recorded."""
    deadline = time.monotonic() + limit
    while True:
        response = await client.get(f"/v1/tasks/{task_id}/runs", headers=headers)
        if items := response.json()["items"]:
            return items
        assert time.monotonic() < deadline, "run did not finish"
        await asyncio.sleep(0.02)


def server_log(monkeypatch):
    """Capture what the app's own handler writes; call after ``create_app``."""
    stream = io.StringIO()
    for handler in logging.getLogger("taskq_api").handlers:
        monkeypatch.setattr(handler, "stream", stream)
    return stream


def count_statements(app, call):
    """Number of SQL statements ``call`` sends through the app's engine."""
    seen = []

    def record(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    engine = app.state.session_factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", record)
    try:
        call()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return len(seen)


def row_count(app, table):
    with app.state.session_factory() as session:
        return session.scalar(select(func.count()).select_from(table))


def alembic_config():
    config = Config()
    config.set_main_option("script_location", str(SCRIPTS))
    return config


def migrate(direction, revision):
    getattr(command, direction)(alembic_config(), revision)

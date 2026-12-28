"""CR-01 repro: every request waited for the disk to sync its token spend.

[NFR-01] [FR-05] [FR-06] The admission transaction (key lookup and bucket
write) must commit without a disk sync, so a stalled disk cannot delay a read.
Every other transaction must still sync before the reply. Both run on the same
pooled connection, so neither setting may leak into the next transaction.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.models.domain import Scope
from taskq_api.repository import schema_state
from taskq_api.repository.session import session_scope
from taskq_api.service import auth

NORMAL, FULL = 1, 2  # PRAGMA synchronous: NORMAL skips the sync at commit in WAL
TASK = {"name": "cr01", "command": "echo hi"}


@pytest.fixture
def traced(tmp_path, monkeypatch):
    """A client on one connection, and the sync level of each writing commit."""
    monkeypatch.setenv("TASKQ_DB_URL", f"sqlite:///{tmp_path / 'cr01.db'}")
    monkeypatch.setenv("TASKQ_DB_POOL_SIZE", "1")
    monkeypatch.setenv("TASKQ_RATE_BURST", "3")
    monkeypatch.setenv("TASKQ_RATE_PER_SEC", "0.0001")
    monkeypatch.chdir(tmp_path)
    schema_state.upgrade_head()
    app = create_app(load_settings())
    engine = app.state.session_factory.kw["bind"]
    levels = []

    def on_commit(connection):
        raw = connection.connection.driver_connection
        if raw.in_transaction:
            levels.append(raw.execute("PRAGMA synchronous").fetchone()[0])

    event.listen(engine, "commit", on_commit)
    with session_scope(app.state.session_factory) as uow:
        key = auth.create_key(uow, Scope.WRITE)
    assert levels == [FULL]  # a new key is synced
    levels.clear()
    with TestClient(app, headers={"X-API-Key": key}) as client:
        yield client, levels
    engine.dispose()


def test_cr01_read_request_commits_without_disk_sync(traced):
    client, levels = traced

    assert client.get("/v1/tasks").status_code == 200

    assert levels == [NORMAL]


def test_cr01_task_write_still_syncs_on_a_reused_connection(traced):
    client, levels = traced

    assert client.post("/v1/tasks", json=TASK).status_code == 201
    assert client.post("/v1/tasks", json=TASK).status_code == 409
    assert client.post("/v1/tasks", json={**TASK, "name": "b"}).status_code == 201
    assert client.get("/v1/tasks").status_code == 429

    # admission + insert; admission + rolled-back insert; admission + insert; 429
    assert levels == [NORMAL, FULL, NORMAL, NORMAL, FULL, NORMAL]

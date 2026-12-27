"""[FR-03] API key authentication (TDD-RED).

The real ``authorize`` dependency is exercised; nothing in the auth path is
mocked. Every database is a private SQLite file under ``tmp_path``.

Contract GREEN must satisfy (beyond SAD sections 2.2, 3.2 and 3.5):

* ``taskq_api.__main__.main(argv) -> int`` handles
  ``key create --scope <scope>``, reads ``TASKQ_DB_URL``, returns 0 and writes
  only the plaintext key (plus a newline) to stdout.
* ``Base.metadata`` maps ``api_keys`` with ``id``, ``key_hash``, ``scope``,
  ``created_at`` and ``revoked_at``; ``key_hash`` is the lowercase SHA-256 hex
  of the plaintext.
* Verification calls ``hmac.compare_digest`` through the ``hmac`` module
  attribute, so it can be spied on, with the stored/presented hex digests.

A bare "401" assertion already passes against the deny-all placeholder, so
each rejection test also proves that a valid key is accepted.
"""

import contextlib
import hashlib
import hmac
import io
import os
import re
import runpy
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update

from taskq_api.__main__ import main
from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.repository import key_repo, schema_state  # noqa: F401  (SAB-declared module)
from taskq_api.repository.orm import Base
from taskq_api.service import auth  # noqa: F401  (SAB-declared module)

SRC_ROOT = Path(__file__).resolve().parent.parent / "src"
ZERO_UUID = "00000000-0000-0000-0000-000000000000"
HTTP_METHODS = {"get", "put", "post", "delete", "patch", "head", "options", "trace"}


class Harness:
    """One isolated app, database and client."""

    def __init__(self, db_path, engine, client):
        self.db_path = db_path
        self.engine = engine
        self.client = client

    def create_key(self, scope):
        """Create a key through the management CLI, in process."""
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            exit_code = main(["key", "create", "--scope", scope])
        assert exit_code == 0
        plaintext = buffer.getvalue().strip()
        assert plaintext, "key create printed nothing"
        return plaintext

    def key_rows(self):
        table = Base.metadata.tables["api_keys"]
        with self.engine.connect() as connection:
            return [dict(r) for r in connection.execute(select(table)).mappings()]

    def update_key(self, plaintext, **values):
        table = Base.metadata.tables["api_keys"]
        statement = (
            update(table)
            .where(table.c.key_hash == _sha256(plaintext))
            .values(**values)
        )
        with self.engine.begin() as connection:
            assert connection.execute(statement).rowcount == 1

    def revoke(self, plaintext, revoked_at):
        moment = datetime.fromisoformat(revoked_at.replace("Z", "+00:00"))
        self.update_key(plaintext, revoked_at=moment.astimezone(timezone.utc))

    def get(self, path, api_key=None):
        headers = {} if api_key is None else {"X-API-Key": api_key}
        return self.client.get(path, headers=headers)


def _sha256(plaintext):
    return hashlib.sha256(plaintext.encode()).hexdigest()


def _dump(db_path):
    """Every schema statement and every column of every row, as SQL text."""
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        return "\n".join(connection.iterdump())


@pytest.fixture
def harness(tmp_path, monkeypatch):
    db_path = tmp_path / "fr03.db"
    db_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("TASKQ_DB_URL", db_url)
    monkeypatch.chdir(tmp_path)
    engine = create_engine(db_url)
    schema_state.upgrade_head()
    app = create_app(load_settings())
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Harness(db_path, engine, client)
    engine.dispose()


def test_fr03_missing_api_key_returns_401_problem_json(harness):
    path, expected_status = "/v1/tasks", "401"
    expected_type = "/errors/unauthenticated"
    valid_key = harness.create_key("read")

    response = harness.get(path)

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    assert response.headers["content-type"].startswith("application/problem+json")
    result_type = response.json()["type"]
    assert result_type == expected_type  # AC-3.1-type
    assert harness.get(path, valid_key).status_code == 200


def test_fr03_invalid_api_key_returns_401_problem_json(harness):
    path, api_key, expected_status = "/v1/tasks", "not-a-real-key", "401"
    expected_type = "/errors/unauthenticated"
    valid_key = harness.create_key("read")

    response = harness.get(path, api_key)

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    assert response.headers["content-type"].startswith("application/problem+json")
    result_type = response.json()["type"]
    assert result_type == expected_type  # AC-3.1-type
    assert harness.get(path, valid_key).status_code == 200


def test_fr03_api_key_stored_as_sha256_hex_only(harness):
    scope, expected_length = "read", "64"

    result_plaintext = harness.create_key(scope)

    rows = harness.key_rows()
    assert len(rows) == 1
    result_key_hash = rows[0]["key_hash"]
    assert len(result_key_hash) == int(expected_length)  # AC-3.2-length
    assert re.fullmatch(r"[0-9a-f]{64}", result_key_hash)
    assert result_key_hash == _sha256(result_plaintext)
    assert rows[0]["scope"] == scope
    assert rows[0]["revoked_at"] is None
    result_database_dump = _dump(harness.db_path)
    assert result_plaintext not in result_database_dump  # AC-3.2-no-plaintext


def test_fr03_key_comparison_uses_hmac_compare_digest(harness, monkeypatch):
    presented_key, expected_calls = "k-unit-test", "1"
    # Re-point a CLI-created row at the presented key's digest, so the lookup
    # finds a row and the comparison has to happen.
    harness.update_key(harness.create_key("read"), key_hash=_sha256(presented_key))
    calls = []
    real_compare = hmac.compare_digest

    def spy(left, right):
        calls.append((left, right))
        return real_compare(left, right)

    monkeypatch.setattr(hmac, "compare_digest", spy)

    response = harness.get("/v1/tasks", presented_key)

    assert response.status_code == 200, response.text
    result_compare_digest_calls = len(calls)
    assert result_compare_digest_calls >= int(expected_calls)  # AC-3.3-compare-digest
    digest = _sha256(presented_key)
    assert any(
        value in (digest, digest.encode()) for call in calls for value in call
    ), "compare_digest was not applied to the presented key's digest"


def test_fr03_key_create_cli_prints_plaintext_once(tmp_path):
    argv, expected_occurrences = "key create --scope write", "1"
    # Out of process: the real `python -m taskq_api` entry point, private DB.
    db_path = tmp_path / "cli.db"
    db_url = f"sqlite:///{db_path}"
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    env = os.environ.copy()
    env["TASKQ_DB_URL"] = db_url
    env["PYTHONPATH"] = str(SRC_ROOT) + os.pathsep + env.get("PYTHONPATH", "")

    completed = subprocess.run(
        [sys.executable, "-m", "taskq_api", *argv.split()],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    result_exit_code = completed.returncode
    assert result_exit_code == 0, completed.stderr  # AC-3.4-exit
    plaintext = completed.stdout.strip()
    assert plaintext and not re.search(r"\s", plaintext), completed.stdout
    output = completed.stdout + completed.stderr
    result_plaintext_occurrences = output.count(plaintext)
    assert result_plaintext_occurrences == int(expected_occurrences)  # AC-3.4-once
    dump = _dump(db_path)
    assert _sha256(plaintext) in dump
    assert plaintext not in dump


def test_fr03_revoked_key_returns_401(harness):
    revoked_at, expected_status = "2026-01-01T00:00:00Z", "401"
    key = harness.create_key("read")
    assert harness.get("/v1/tasks", key).status_code == 200

    harness.revoke(key, revoked_at)
    response = harness.get("/v1/tasks", key)

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    assert response.headers["content-type"].startswith("application/problem+json")
    result_type = response.json()["type"]
    assert result_type == "/errors/unauthenticated"  # AC-3.5-type


def test_fr03_health_endpoints_need_no_api_key(harness):
    paths, expected_status = "/healthz,/readyz", "200"

    result_status_codes = [harness.get(p).status_code for p in paths.split(",")]

    # AC-3.6-both
    assert all(s == int(expected_status) for s in result_status_codes), (
        result_status_codes
    )
    # The exemption is specific to health: /v1 stays closed.
    assert harness.get("/v1/tasks").status_code == 401


def test_sec_t01_invalid_or_revoked_key_rejected(harness):
    forged_key, revoked_key_state, expected_status = "forged-key", "revoked", "401"
    valid_key = harness.create_key("read")
    other_key = harness.create_key("read")
    assert harness.get("/v1/tasks", other_key).status_code == 200
    assert revoked_key_state == "revoked"
    harness.revoke(other_key, "2026-01-01T00:00:00Z")

    result_status_codes = [
        harness.get("/v1/tasks", key).status_code for key in (forged_key, other_key)
    ]

    # T-01-both
    assert all(s == int(expected_status) for s in result_status_codes), (
        result_status_codes
    )
    # Revoking one key leaves the others valid.
    assert harness.get("/v1/tasks", valid_key).status_code == 200


def test_sec_t09_api_key_stored_only_as_hash(harness):
    scope = "admin"

    result_plaintext = harness.create_key(scope)

    # Also after the key has been used, in case verification writes anything.
    assert harness.get("/v1/tasks", result_plaintext).status_code == 200
    result_database_dump = _dump(harness.db_path)
    assert _sha256(result_plaintext) in result_database_dump
    assert result_plaintext not in result_database_dump  # T-09-hash-only


def test_fr03_every_v1_route_returns_401_without_key(harness):
    route_prefix, expected_status = "/v1", "401"
    # The OpenAPI document is generated from the app routes and, unlike
    # app.routes, is flat across included routers.
    operations = [
        (method.upper(), re.sub(r"\{[^}]+\}", ZERO_UUID, path))
        for path, item in harness.client.app.openapi()["paths"].items()
        if path.startswith(route_prefix + "/")
        for method in item
        if method in HTTP_METHODS
    ]

    result_status_codes = [
        harness.client.request(method, path).status_code
        for method, path in operations
    ]

    assert len(result_status_codes) > 0  # AC-3.1-routes-found
    # AC-3.1-all-routes
    assert all(s == int(expected_status) for s in result_status_codes), list(
        zip(operations, result_status_codes)
    )
    # The 401s come from authentication, not from a gate that denies everyone.
    valid_key = harness.create_key("admin")
    assert harness.get("/v1/tasks", valid_key).status_code == 200


def test_fr03_module_entry_point_exits_with_main_status(harness, monkeypatch, capsys):
    # In process, so the `__main__` guard is measured (the subprocess test is not).
    monkeypatch.setattr(sys, "argv", ["taskq_api", "key", "create", "--scope", "read"])

    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(SRC_ROOT / "taskq_api" / "__main__.py"), run_name="__main__")

    assert exit_info.value.code == 0
    plaintext = capsys.readouterr().out.strip()
    assert harness.get("/v1/tasks", plaintext).status_code == 200

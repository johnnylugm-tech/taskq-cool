"""[NFR-02] [NFR-04] [NFR-05] HTTP hardening, redaction and API docs."""

import dataclasses
import os
import subprocess
import sys
import uuid
from pathlib import Path

from conftest import request, server_log

from taskq_api.models.domain import Scope
from taskq_api.service import tasks as task_service

SRC = Path(__file__).resolve().parents[2] / "src"


def _explode_with(monkeypatch, text):
    def explode(*args, **kwargs):
        raise RuntimeError(text)

    monkeypatch.setattr(task_service, "get_task", explode)


def test_nfr02_forbidden_response_does_not_leak_existence(env):
    unknown_id, expected_status = "00000000-0000-0000-0000-000000000000", "403"
    app = env.app()
    writer = env.headers(app, Scope.WRITE)
    known = request(
        app,
        "POST",
        "/v1/tasks",
        json={"name": "keep", "command": "echo hi"},
        headers=writer,
    ).json()["id"]

    existing, unknown = (
        request(app, "DELETE", f"/v1/tasks/{task_id}", headers=writer)
        for task_id in (known, unknown_id)
    )

    for response in (existing, unknown):
        result_status_code = response.status_code
        assert result_status_code == int(expected_status)  # status-matches
    result_detail_existing = existing.json()["detail"]
    result_detail_unknown = unknown.json()["detail"]
    assert result_detail_existing == result_detail_unknown  # AC-N2.4-same


def test_nfr02_internal_error_body_has_no_stack_sql_path(env, monkeypatch):
    exception_text, expected_status = "INSERT INTO tasks /opt/x.py", "500"
    app = env.app()
    headers = env.headers(app)
    _explode_with(monkeypatch, exception_text)

    response = request(app, "GET", f"/v1/tasks/{uuid.uuid4()}", headers=headers)

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    result_body_text = response.text
    # AC-N2.5-clean
    assert all(f not in result_body_text for f in ["INSERT", "/opt/", "Traceback"])


def test_nfr02_cors_denies_all_origins_by_default(env):
    cors_origins, origin = "", "http://evil.example"
    app = env.app(cors_origins=cors_origins)

    result_headers = request(app, "GET", "/healthz", headers={"Origin": origin}).headers
    preflight = request(
        app,
        "OPTIONS",
        "/v1/tasks",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    ).headers

    assert "access-control-allow-origin" not in result_headers  # AC-N2.6-deny
    assert "access-control-allow-origin" not in preflight


def test_nfr02_cors_allows_only_configured_origins(env):
    cors_origins = origin = "http://ok.example"
    other_origin = "http://evil.example"
    app = env.app(cors_origins=cors_origins)

    result_allow_origin, result_other_allow_origin = (
        request(app, "GET", "/healthz", headers={"Origin": value}).headers.get(
            "access-control-allow-origin"
        )
        for value in (origin, other_origin)
    )

    assert result_allow_origin == origin  # AC-N2.6-allow
    assert result_other_allow_origin != other_origin  # AC-N2.6-other


def test_nfr04_secret_lines_redacted_in_logs_and_error_bodies(env, monkeypatch):
    secret_line, expected_line = "Bearer abc.def.ghi", "[REDACTED]"
    app = env.app()
    headers = env.headers(app)
    log = server_log(monkeypatch)
    _explode_with(monkeypatch, secret_line)

    response = request(app, "GET", f"/v1/tasks/{uuid.uuid4()}", headers=headers)

    result_log_text, result_body_text = log.getvalue(), response.text
    assert secret_line not in result_log_text  # AC-N4.1-log
    assert secret_line not in result_body_text  # AC-N4.1-body
    assert expected_line in result_log_text  # AC-N4.1-marker


def test_nfr04_db_url_password_absent_from_metrics_response(env):
    db_password, expected_status = "s3cretpw", "200"
    app = env.app()
    headers = env.headers(app)
    app.state.settings = dataclasses.replace(
        app.state.settings, db_url=f"postgresql://user:{db_password}@db.example/taskq"
    )

    response = request(app, "GET", "/v1/metrics", headers=headers)

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    result_body_text = response.text
    assert db_password not in result_body_text  # AC-N4.2-metrics


def test_nfr04_api_key_plaintext_never_persisted(env):
    scope = "write"
    created = subprocess.run(
        [sys.executable, "-m", "taskq_api", "key", "create", "--scope", scope],
        env={**os.environ, "PYTHONPATH": str(SRC)},
        capture_output=True,
        text=True,
        check=True,
    )
    result_plaintext = created.stdout.strip().encode()
    app = env.app()
    response = request(
        app,
        "POST",
        "/v1/tasks",
        json={"name": "k", "command": "echo hi"},
        headers={"X-API-Key": result_plaintext.decode()},
    )
    assert response.status_code == 201, response.text

    result_persisted_bytes = created.stderr.encode() + b"".join(
        path.read_bytes() for path in env.tmp_path.rglob("*") if path.is_file()
    )

    assert result_plaintext not in result_persisted_bytes  # AC-N4.3-absent


def test_nfr05_openapi_operations_have_summary_and_description(env):
    path, expected_missing, expected_status = "/openapi.json", "0", "200"

    response = request(env.app(), "GET", path)

    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    operations = [
        operation
        for item in response.json()["paths"].values()
        for operation in item.values()
    ]
    assert operations
    result_missing_count = sum(
        not (op.get("summary") and op.get("description")) for op in operations
    )
    assert result_missing_count == int(expected_missing)  # AC-N5.2-none

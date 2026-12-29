"""[NFR-10] End-to-end flows over HTTP."""

import asyncio
import runpy
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from conftest import finished_runs, migrate, request, serving

from taskq_api.api import deps
from taskq_api.models.domain import Scope

PROBLEM = "application/problem+json"


def _task(name="t", command="echo hi"):
    return {"name": name, "command": command}


def _assert_problem(response, expected_status):
    result_status_code = response.status_code
    assert result_status_code == int(expected_status)  # status-matches
    result_content_type = response.headers["content-type"]
    assert result_content_type == PROBLEM  # AC-N10.3-media


def test_nfr10_crud_full_chain(env):
    name, command, expected_statuses = "chain", "echo hi", "201,200,200,204,404"
    app = env.app()
    headers = env.headers(app)

    async def scenario():
        async with serving(app) as client:
            created = await client.post(
                "/v1/tasks", json=_task(name, command), headers=headers
            )
            path = f"/v1/tasks/{created.json()['id']}"
            return [
                created,
                await client.get(path, headers=headers),
                await client.get("/v1/tasks", headers=headers),
                await client.delete(path, headers=headers),
                await client.get(path, headers=headers),
            ]

    result_status_codes = [str(r.status_code) for r in asyncio.run(scenario())]

    assert ",".join(result_status_codes) == expected_statuses  # AC-N10.3-chain


def test_nfr10_each_error_code_401_403_404_409_422_429_503(env):
    expected_status = "401"

    _assert_problem(request(env.app(), "GET", "/v1/tasks"), expected_status)


def test_nfr10_each_error_code_403(env):
    expected_status = "403"
    app = env.app()

    response = request(
        app, "POST", "/v1/tasks", json=_task(), headers=env.headers(app, Scope.READ)
    )

    _assert_problem(response, expected_status)


def test_nfr10_each_error_code_404(env):
    expected_status = "404"
    app = env.app()
    path = "/v1/tasks/00000000-0000-0000-0000-000000000000"

    _assert_problem(
        request(app, "GET", path, headers=env.headers(app)), expected_status
    )


def test_nfr10_each_error_code_409(env):
    expected_status = "409"
    app = env.app()
    headers = env.headers(app)
    request(app, "POST", "/v1/tasks", json=_task("dup"), headers=headers)

    response = request(app, "POST", "/v1/tasks", json=_task("dup"), headers=headers)

    _assert_problem(response, expected_status)


def test_nfr10_each_error_code_422(env):
    expected_status = "422"
    app = env.app()

    response = request(
        app, "POST", "/v1/tasks", json=_task(command=""), headers=env.headers(app)
    )

    _assert_problem(response, expected_status)


def test_nfr10_each_error_code_429(env):
    expected_status = "429"
    app = env.app(rate_burst="1", rate_per_sec="0.01")
    headers = env.headers(app)
    request(app, "GET", "/v1/tasks", headers=headers)

    _assert_problem(
        request(app, "GET", "/v1/tasks", headers=headers), expected_status
    )


def test_nfr10_each_error_code_503(env):
    path, expected_status = "/v1/tasks", "503"
    app = env.app(db_url=f"sqlite:///{env.tmp_path / 'missing' / 'x.db'}")

    response = request(app, "GET", path, headers={"X-API-Key": "any"})

    _assert_problem(response, expected_status)


def test_nfr10_migration_round_trip(env):
    downgrade_step = "v2"
    app = env.app()
    headers = env.headers(app)

    async def scenario():
        async with serving(app) as client:
            task = await client.post("/v1/tasks", json=_task(), headers=headers)
            task_id = task.json()["id"]
            await client.post(f"/v1/tasks/{task_id}/run", headers=headers)
            await finished_runs(client, task_id, headers)

    asyncio.run(scenario())

    def rows():
        with closing(sqlite3.connect(env.db_path)) as connection:
            return connection.execute(
                "SELECT id, task_id, exit_code, stdout_tail, stderr_tail,"
                " duration_ms, finished_at FROM task_results ORDER BY id"
            ).fetchall()

    result_rows_before = rows()
    migrate("downgrade", downgrade_step)
    migrate("upgrade", "head")
    result_rows_after = rows()

    assert len(result_rows_before) == 1
    assert result_rows_after == result_rows_before  # AC-N10.3-rows


def test_nfr10_rate_limit_trigger_and_recovery(env, monkeypatch):
    advance_seconds, expected_statuses = "100", "200,429,200"
    app = env.app(rate_burst="1", rate_per_sec="0.01")
    headers = env.headers(app)
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0]

    monkeypatch.setattr(deps, "datetime", Clock)

    def status():
        return str(request(app, "GET", "/v1/tasks", headers=headers).status_code)

    result_status_codes = [status(), status()]
    now[0] += timedelta(seconds=int(advance_seconds))
    result_status_codes.append(status())

    # AC-N10.3-recovery
    assert ",".join(result_status_codes) == expected_statuses


def test_nfr10_graceful_drain(env):
    command, expected_state = "sleep 0.3", "done"
    app = env.app(drain_timeout="5")
    headers = env.headers(app)

    async def accept_then_shut_down():
        async with serving(app) as client:
            task = await client.post(
                "/v1/tasks", json=_task(command=command), headers=headers
            )
            task_id = task.json()["id"]
            await client.post(f"/v1/tasks/{task_id}/run", headers=headers)
            return task_id

    task_id = asyncio.run(accept_then_shut_down())

    result_task_status = request(
        app, "GET", f"/v1/tasks/{task_id}", headers=headers
    ).json()["status"]
    assert result_task_status == expected_state  # AC-N10.3-drain


def test_app_entrypoint_wires_middleware_auth_executor_and_database(env):
    entrypoint, command = "taskq_api.app:app", "echo hi"
    expected_final_state = "done"
    module_name, attribute = entrypoint.split(":")
    # A fresh execution of the module, so it reads this test's environment.
    app = runpy.run_module(module_name)[attribute]
    headers = env.headers(app)

    async def scenario():
        async with serving(app) as client:
            task = await client.post(
                "/v1/tasks", json=_task(command=command), headers=headers
            )
            path = f"/v1/tasks/{task.json()['id']}"
            await client.post(f"{path}/run", headers=headers)
            await finished_runs(client, task.json()["id"], headers)
            return await client.get(path, headers=headers)

    response = asyncio.run(scenario())
    app.state.session_factory.kw["bind"].dispose()

    result_task_status = response.json()["status"]
    result_header_correlation_id = response.headers["x-correlation-id"]
    assert result_task_status == expected_final_state  # X-final-state
    assert len(result_header_correlation_id) > 0  # X-correlation-header

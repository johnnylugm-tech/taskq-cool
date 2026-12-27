"""[NFR-01] Latency and query efficiency at 10,000 rows."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from conftest import Env, count_statements, request, serving
from sqlalchemy import insert

from taskq_api.repository.orm import TaskRow


def _seed(app, rows):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    ids = [str(uuid.uuid4()) for _ in range(rows)]
    values = [
        {
            "id": task_id,
            "name": f"seed-{task_id}",
            "command": "echo hi",
            "status": "pending",
            "created_at": start + timedelta(seconds=index),
        }
        for index, task_id in enumerate(ids)
    ]
    with app.state.session_factory.begin() as session:
        session.execute(insert(TaskRow), values)
    return ids


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    """One read-only database of 10,000 rows for both latency cases."""
    with pytest.MonkeyPatch.context() as patch:
        env = Env(tmp_path_factory.mktemp("perf"), patch)
        app = env.app()
        ids = _seed(app, 10000)
        yield env, app, env.headers(app), ids
        env.close()


def _p95_ms(benchmark, app, paths, headers):
    """p95 of one benchmarked request per path, over the ASGI transport."""

    async def measure():
        async with serving(app) as client:
            loop = asyncio.get_running_loop()
            pending = iter(paths)

            def get():
                call = client.get(next(pending), headers=headers)
                response = asyncio.run_coroutine_threadsafe(call, loop).result()
                assert response.status_code == 200, response.text

            # The benchmark runs off the loop's thread so the loop can serve it.
            await asyncio.to_thread(benchmark.pedantic, get, rounds=len(paths))

    asyncio.run(measure())
    samples = sorted(benchmark.stats.stats.data)
    return samples[int(len(samples) * 0.95) - 1] * 1000


def test_nfr01_get_task_p95_under_30ms_with_10k_rows(seeded, benchmark):
    rounds, p95_budget_ms = "100", "30"
    _, app, headers, ids = seeded
    paths = [f"/v1/tasks/{task_id}" for task_id in ids[:: len(ids) // int(rounds)]]

    result_p95_ms = _p95_ms(benchmark, app, paths, headers)

    assert result_p95_ms < float(p95_budget_ms)  # AC-N1.1-p95


def test_nfr01_list_tasks_p95_under_80ms_with_10k_rows(seeded, benchmark):
    rounds, limit, p95_budget_ms = "100", "50", "80"
    _, app, headers, _ = seeded
    paths = [f"/v1/tasks?limit={limit}"] * int(rounds)

    result_p95_ms = _p95_ms(benchmark, app, paths, headers)

    assert result_p95_ms < float(p95_budget_ms)  # AC-N1.2-p95


def test_nfr01_list_sql_statement_count_constant(env):
    small_rows, large_rows, limit = "1", "50", "50"
    app = env.app()
    headers = env.headers(app)
    path = f"/v1/tasks?limit={limit}"

    def statements():
        return count_statements(
            app, lambda: request(app, "GET", path, headers=headers)
        )

    _seed(app, int(small_rows))
    result_statement_count_small = statements()
    _seed(app, int(large_rows) - int(small_rows))
    result_statement_count_large = statements()

    # AC-N1.3-constant
    assert result_statement_count_small == result_statement_count_large

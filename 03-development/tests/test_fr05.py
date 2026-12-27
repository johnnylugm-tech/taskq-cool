"""[FR-05] Per-token rate limiting (TDD-RED).

Everything runs in process against a private SQLite file under ``tmp_path``.
The real auth and rate-limit path is exercised; faults and SQL tracing are
injected through SQLAlchemy engine events.

Contract GREEN must satisfy (SAD sections 2.2, 2.4, 3.2 and 3.5):

* ``taskq_api.config.load_settings`` reads ``TASKQ_RATE_BURST`` and
  ``TASKQ_RATE_PER_SEC``.
* ``taskq_api.service.ratelimit.consume_token(uow, key_id, *, burst,
  rate_per_sec, now) -> float`` takes one token from the key's bucket, creating
  a full bucket on demand. ``now`` is a timezone-aware ``datetime`` (the
  injected clock). It returns 0 when admitted, and otherwise the positive
  number of seconds to wait; it does not raise on rejection.
* ``taskq_api.repository.rate_repo`` owns the ``rate_buckets`` table access
  (columns include ``key_id``, ``tokens``, ``updated_at``), and the table is
  part of ``taskq_api.repository.orm.Base.metadata``.
* ``taskq_api.api.deps.authorize`` applies the limit: 429
  ``/errors/rate-limited`` with ``Retry-After``; a database connection failure
  during the bucket write is 503 ``/errors/not-ready``.
"""

import asyncio
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, event, text

from taskq_api.api import deps  # noqa: F401  (SAB-bound module)
from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.models.domain import Scope
from taskq_api.repository import rate_repo, schema_state  # noqa: F401  (SAB-bound module)
from taskq_api.repository.session import session_scope
from taskq_api.service import auth, ratelimit
from taskq_api.service import tasks as task_service

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
TASKS_PATH = "/v1/tasks"


class Env:
    """One SQLite file, any number of app instances sharing it."""

    def __init__(self, tmp_path, monkeypatch):
        self._monkeypatch = monkeypatch
        self.db_url = f"sqlite:///{tmp_path / 'fr05.db'}"
        self._apps = []
        self._clients = []
        monkeypatch.setenv("TASKQ_DB_URL", self.db_url)
        monkeypatch.chdir(tmp_path)
        engine = create_engine(self.db_url)
        schema_state.upgrade_head()
        engine.dispose()

    def app(self, burst, rate_per_sec):
        self._monkeypatch.setenv("TASKQ_RATE_BURST", burst)
        self._monkeypatch.setenv("TASKQ_RATE_PER_SEC", rate_per_sec)
        app = create_app(load_settings())
        self._apps.append(app)
        return app

    def client(self, app):
        client = TestClient(app, raise_server_exceptions=False)
        client.__enter__()
        self._clients.append(client)
        return client

    def close(self):
        for client in self._clients:
            client.__exit__(None, None, None)
        for app in self._apps:
            app.state.session_factory.kw["bind"].dispose()


@pytest.fixture
def env(tmp_path, monkeypatch):
    environment = Env(tmp_path, monkeypatch)
    yield environment
    environment.close()


def _create_key(app):
    with session_scope(app.state.session_factory) as uow:
        return auth.create_key(uow, Scope.READ)


def _key_id(app, plaintext):
    with session_scope(app.state.session_factory) as uow:
        return auth.authenticate(uow, plaintext).id


def _consume(app, key_id, burst, rate_per_sec, now):
    with session_scope(app.state.session_factory) as uow:
        return ratelimit.consume_token(
            uow,
            key_id,
            burst=int(burst),
            rate_per_sec=float(rate_per_sec),
            now=now,
        )


def _admitted_at(app, key_id, burst, rate_per_sec, now):
    """Count the consumes admitted at one frozen instant."""
    admitted = 0
    for _ in range(int(burst) * 3 + 1):
        if _consume(app, key_id, burst, rate_per_sec, now) != 0:
            break
        admitted += 1
    return admitted


def _get(client, path, api_key):
    return client.get(path, headers={"X-API-Key": api_key})


def _bucket_row_count(app):
    with app.state.session_factory() as session:
        return session.execute(text("SELECT COUNT(*) FROM rate_buckets")).scalar_one()


def _concurrent_get(app, api_key, count):
    async def run():
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            return await asyncio.gather(
                *(_get_async(client, api_key) for _ in range(count))
            )

    return asyncio.run(run())


async def _get_async(client, api_key):
    response = await client.get(TASKS_PATH, headers={"X-API-Key": api_key})
    return response.status_code


def _slow_bucket_reads(app):
    """Widen the read-to-write window so an unlocked read-modify-write races."""

    def pause(conn, cursor, statement, parameters, context, executemany):
        sql = statement.lstrip().lower()
        if sql.startswith("select") and "rate_buckets" in sql:
            time.sleep(0.01)

    event.listen(app.state.session_factory.kw["bind"], "after_cursor_execute", pause)


def test_fr05_bucket_capacity_limited_to_burst(env):
    burst, rate_per_sec, idle_seconds, expected_admitted = "3", "1", "1000", "3"
    app = env.app(burst, rate_per_sec)
    key_id = _key_id(app, _create_key(app))
    assert _consume(app, key_id, burst, rate_per_sec, T0) == 0
    later = T0 + timedelta(seconds=int(idle_seconds))

    result_admitted_count = _admitted_at(app, key_id, burst, rate_per_sec, later)

    assert result_admitted_count == int(expected_admitted)  # AC-5.1-capacity


def test_fr05_bucket_refills_at_rate_per_sec(env):
    burst, rate_per_sec, start_tokens = "10", "5", "0"
    elapsed_seconds, expected_tokens = "1", "5"
    app = env.app(burst, rate_per_sec)
    key_id = _key_id(app, _create_key(app))
    drained = _admitted_at(app, key_id, burst, rate_per_sec, T0)
    assert int(burst) - drained == int(start_tokens)
    later = T0 + timedelta(seconds=int(elapsed_seconds))

    result_tokens = _admitted_at(app, key_id, burst, rate_per_sec, later)

    assert result_tokens == int(expected_tokens)  # AC-5.1-refill


def test_fr05_over_limit_returns_429_with_retry_after(env):
    burst, rate_per_sec, request_count, expected_status = "2", "0.01", "3", "429"
    app = env.app(burst, rate_per_sec)
    client = env.client(app)
    api_key = _create_key(app)

    responses = [_get(client, TASKS_PATH, api_key) for _ in range(int(request_count))]
    last = responses[-1]
    result_status_code = last.status_code

    assert [r.status_code for r in responses[:-1]] == [200, 200]
    assert result_status_code == int(expected_status)  # status-matches
    result_retry_after_seconds = int(last.headers["retry-after"])
    assert result_retry_after_seconds > 0  # AC-5.2-retry-after
    # SPEC.md#L118: seconds. One token at 0.01/s is 100 s away, less the test's own time.
    assert 98 <= result_retry_after_seconds <= 100
    result_content_type = last.headers["content-type"].split(";")[0]
    assert result_content_type == "application/problem+json"  # AC-5.2-media
    assert last.json()["type"] == "/errors/rate-limited"
    assert last.json()["status"] == int(expected_status)


def test_fr05_bucket_state_persisted_in_database(env):
    burst, rate_per_sec, app_instances = "2", "0.01", "2"
    first_instance_requests, second_instance_requests = "2", "1"
    expected_status = "429"
    apps = [env.app(burst, rate_per_sec) for _ in range(int(app_instances))]
    first, second = (env.client(app) for app in apps)
    api_key = _create_key(apps[0])
    engine = apps[0].state.session_factory.kw["bind"]
    log = []  # (transaction number, lower-cased SQL)
    transactions = []

    def on_begin(conn):
        transactions.append(conn)

    def on_execute(conn, cursor, statement, parameters, context, executemany):
        log.append((len(transactions), " ".join(statement.lower().split())))

    event.listen(engine, "begin", on_begin)
    event.listen(engine, "before_cursor_execute", on_execute)
    first_response = _get(first, TASKS_PATH, api_key)
    event.remove(engine, "begin", on_begin)
    event.remove(engine, "before_cursor_execute", on_execute)

    statuses = [first_response.status_code] + [
        _get(first, TASKS_PATH, api_key).status_code
        for _ in range(int(first_instance_requests) - 1)
    ]
    assert statuses == [200] * int(first_instance_requests)
    for _ in range(int(second_instance_requests)):
        result_status_code = _get(second, TASKS_PATH, api_key).status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_bucket_row_count = _bucket_row_count(apps[0])
    assert result_bucket_row_count == 1  # AC-5.3-row

    bucket = [(i, txn, sql) for i, (txn, sql) in enumerate(log) if "rate_buckets" in sql]
    writes = [(i, txn) for i, txn, sql in bucket if sql.startswith(("insert", "update"))]
    reads = [
        (i, txn)
        for i, txn, sql in bucket
        if (sql.startswith("select") and "tokens" in sql)
        or "tokens" in sql.partition(" returning ")[2]
    ]
    assert writes, log
    assert reads, log
    result_bucket_write_index, result_bucket_write_txn = writes[0]
    result_token_read_index, result_token_read_txn = reads[0]
    assert result_bucket_write_index <= result_token_read_index  # AC-5.3-write-first
    assert result_bucket_write_txn == result_token_read_txn  # AC-5.3-one-transaction


def test_fr05_concurrent_consume_does_not_over_admit(env):
    burst, rate_per_sec = "5", "0.01"
    concurrent_requests, expected_admitted = "25", "5"
    app = env.app(burst, rate_per_sec)
    key_id = _key_id(app, _create_key(app))
    _slow_bucket_reads(app)
    barrier = threading.Barrier(int(concurrent_requests))

    def attempt(_):
        barrier.wait(timeout=10)
        return _consume(app, key_id, burst, rate_per_sec, T0)

    with ThreadPoolExecutor(max_workers=int(concurrent_requests)) as pool:
        outcomes = list(pool.map(attempt, range(int(concurrent_requests))))
    result_admitted_count = outcomes.count(0)

    assert result_admitted_count == int(expected_admitted)  # AC-5.3-exact
    assert _bucket_row_count(app) == 1


def test_fr05_health_endpoints_not_rate_limited(env):
    burst, request_count = "1", "10"
    paths, expected_status = "/healthz,/readyz", "200"
    app = env.app(burst, "0.01")
    client = env.client(app)
    api_key = _create_key(app)

    result_status_codes = [
        _get(client, path, api_key).status_code
        for path in paths.split(",")
        for _ in range(int(request_count))
    ]

    assert all(s == int(expected_status) for s in result_status_codes)  # AC-5.4-all
    # The limiter is live and the probes consumed none of the single token.
    assert _get(client, TASKS_PATH, api_key).status_code == 200
    assert _get(client, TASKS_PATH, api_key).status_code == 429
    assert _get(client, "/healthz", api_key).status_code == 200


def test_sec_t04_concurrent_requests_do_not_exceed_burst(env):
    burst, rate_per_sec = "3", "0.01"
    concurrent_requests, expected_admitted = "12", "3"
    app = env.app(burst, rate_per_sec)
    api_key = _create_key(app)
    _slow_bucket_reads(app)

    statuses = _concurrent_get(app, api_key, int(concurrent_requests))
    result_admitted_count = statuses.count(200)

    assert result_admitted_count == int(expected_admitted)  # T-04-exact
    assert statuses.count(429) == int(concurrent_requests) - int(expected_admitted)


def test_fr05_rate_store_unavailable_fails_closed(env, monkeypatch):
    path, expected_status = "/v1/tasks", "503"
    expected_type = "/errors/not-ready"
    app = env.app("5", "1")
    client = env.client(app)
    api_key = _create_key(app)
    handler_calls = []
    faults = []
    monkeypatch.setattr(
        task_service, "list_tasks", lambda *args: handler_calls.append(args)
    )

    def fail_bucket_write(conn, cursor, statement, parameters, context, executemany):
        sql = statement.lstrip().lower()
        if sql.startswith(("insert", "update")) and "rate_buckets" in sql:
            faults.append(sql)
            raise sqlite3.OperationalError("unable to open database file")

    event.listen(
        app.state.session_factory.kw["bind"], "before_cursor_execute", fail_bucket_write
    )

    response = _get(client, path, api_key)
    result_status_code = response.status_code

    assert faults, "the bucket write was never attempted"
    assert result_status_code == int(expected_status)  # status-matches
    result_type = response.json()["type"]
    assert result_type == expected_type  # NP07-type
    result_handler_calls = len(handler_calls)
    assert result_handler_calls == 0  # NP07-not-admitted


def test_fr05_bucket_is_isolated_per_token(env):
    burst, rate_per_sec, key_count, request_count = "2", "0.01", "2", "3"
    expected_status, expected_other_status = "429", "200"
    app = env.app(burst, rate_per_sec)
    client = env.client(app)
    key_a, key_b = (_create_key(app) for _ in range(int(key_count)))

    for _ in range(int(request_count)):
        result_status_code = _get(client, TASKS_PATH, key_a).status_code
    result_other_status_code = _get(client, TASKS_PATH, key_b).status_code

    assert result_status_code == int(expected_status)  # status-matches
    assert result_other_status_code == int(expected_other_status)  # AC-5.1-per-token
    result_bucket_row_count = _bucket_row_count(app)
    assert result_bucket_row_count == int(key_count)  # AC-5.1-row-per-key


# Each example creates its own key, hence its own bucket.
@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    burst=st.integers(min_value=1, max_value=5),
    rate_per_sec=st.floats(min_value=0.001, max_value=1000),
    # Negative steps are a caller holding an older clock reading.
    steps=st.lists(
        st.floats(min_value=-10, max_value=10_000), min_size=1, max_size=12
    ),
)
def test_fr05_bucket_tokens_bounded_property(env, burst, rate_per_sec, steps):
    app = env.app(str(burst), str(rate_per_sec))
    key_id = _key_id(app, _create_key(app))
    now = T0
    for step in steps:
        now += timedelta(seconds=step)
        _consume(app, key_id, burst, rate_per_sec, now)
        with app.state.session_factory() as session:
            result_tokens = session.execute(
                text("SELECT tokens FROM rate_buckets WHERE key_id = :key_id"),
                {"key_id": key_id},
            ).scalar_one()

        assert 0 <= result_tokens <= burst  # PROP-FR05-bounds

"""[FR-06] Persistence layer and transaction boundary (TDD-RED).

Everything runs in process against a private SQLite file under ``tmp_path``.
Faults and SQL tracing are injected through SQLAlchemy events.

Contract GREEN must satisfy:

* ``taskq_api.config.load_settings`` reads ``TASKQ_DB_POOL_SIZE`` (default 5).
* The engine behind ``create_app`` uses that value as ``pool_size`` and sets
  ``pool_pre_ping=True``.
"""

import ast
import asyncio
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

import taskq_api
from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.models.domain import Scope, Task, TaskStatus
from taskq_api.repository.orm import (
    Base,
    TagRow,
    TaskResultRow,
    TaskRow,
    TaskTagRow,
)
from taskq_api.repository.session import session_scope
from taskq_api.service import auth

PACKAGE_DIR = Path(taskq_api.__file__).resolve().parent
TASKS_PATH = "/v1/tasks"
SQL_TEXT = re.compile(
    r"\bselect\b.+\bfrom\b|\binsert\s+into\b|\bupdate\b.+\bset\b"
    r"|\bdelete\s+from\b|\bwhere\b|\border\s+by\b",
    re.IGNORECASE | re.DOTALL,
)


class Env:
    """One SQLite file with the schema, and the apps opened on it."""

    def __init__(self, tmp_path, monkeypatch):
        self._monkeypatch = monkeypatch
        self._apps = []
        self.db_url = f"sqlite:///{tmp_path / 'fr06.db'}"
        monkeypatch.setenv("TASKQ_DB_URL", self.db_url)
        monkeypatch.chdir(tmp_path)
        engine = create_engine(self.db_url)
        Base.metadata.create_all(engine)
        engine.dispose()

    def app(self, pool_size=None):
        if pool_size is not None:
            self._monkeypatch.setenv("TASKQ_DB_POOL_SIZE", pool_size)
        app = create_app(load_settings())
        self._apps.append(app)
        return app

    def close(self):
        for app in self._apps:
            app.state.session_factory.kw["bind"].dispose()


@pytest.fixture
def env(tmp_path, monkeypatch):
    environment = Env(tmp_path, monkeypatch)
    yield environment
    environment.close()


@pytest.fixture
def listen():
    """Register SQLAlchemy event listeners and remove them afterwards."""
    registered = []

    def add(target, name, handler):
        event.listen(target, name, handler)
        registered.append((target, name, handler))

    yield add
    for target, name, handler in registered:
        event.remove(target, name, handler)


def _new_task(name):
    return Task(
        id=str(uuid.uuid4()),
        name=name,
        command="echo hi",
        status=TaskStatus.PENDING,
        created_at=datetime.now(timezone.utc),
    )


def _task_count(app, name_prefix):
    statement = (
        select(func.count())
        .select_from(TaskRow)
        .where(TaskRow.name.startswith(name_prefix))
    )
    with app.state.session_factory() as session:
        return session.scalar(statement)


def _api_key(app, scope):
    with session_scope(app.state.session_factory) as uow:
        return auth.create_key(uow, scope)


def _trees(directory):
    sources = sorted(directory.rglob("*.py"))
    assert sources, f"nothing to scan under {directory}"
    return [(source, ast.parse(source.read_text())) for source in sources]


def _session_references(tree):
    """Yield every way a module can import or touch a ``Session``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
            yield from (n for n in names if n.split(".")[0] == "sqlalchemy")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] == "sqlalchemy":
                yield node.module
            yield from (a.name for a in node.names if a.name == "Session")
        elif isinstance(node, ast.Name) and node.id == "Session":
            yield node.id
        elif isinstance(node, ast.Attribute):
            if node.attr in {"Session", "_session"}:
                yield node.attr


def _literal_text(node):
    return " ".join(
        part.value
        for part in ast.walk(node)
        if isinstance(part, ast.Constant) and isinstance(part.value, str)
    )


def _is_built_string(node):
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, (ast.Add, ast.Mod))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr in {"format", "join"}
    return False


def _is_string_built_sql(node):
    if _is_built_string(node) and SQL_TEXT.search(_literal_text(node)):
        return True
    # Raw-SQL entry points accept only a literal statement.
    if isinstance(node, ast.Call) and node.args:
        callee = getattr(node.func, "id", getattr(node.func, "attr", None))
        if callee in {"text", "exec_driver_sql"}:
            return not isinstance(node.args[0], ast.Constant)
    return False


def _seed_tagged_tasks(app, row_count, tags_per_task):
    """Add tasks with tags and one result each; return one task's id."""
    now = datetime.now(timezone.utc)
    with app.state.session_factory.begin() as session:
        tags = [TagRow(name=f"tag-{n}") for n in range(tags_per_task)]
        session.add_all(tags)
        tasks = [
            TaskRow(
                id=str(uuid.uuid4()),
                name=f"seed-{n}",
                command="echo hi",
                status="done",
                created_at=now,
            )
            for n in range(row_count)
        ]
        session.add_all(tasks)
        session.flush()
        for task in tasks:
            session.add_all(TaskTagRow(task_id=task.id, tag_id=t.id) for t in tags)
        session.add_all(
            TaskResultRow(
                id=str(uuid.uuid4()),
                task_id=tasks[0].id,
                exit_code=0,
                stdout_tail="",
                stderr_tail="",
                duration_ms=1,
                finished_at=now,
            )
            for _ in range(row_count)
        )
        return tasks[0].id


def _statements_per_read(tmp_path, monkeypatch, listen, row_count, tags_per_task):
    """Count the SQL of the list and run-history reads over ``row_count`` rows."""
    directory = tmp_path / f"rows-{row_count}"
    directory.mkdir()
    environment = Env(directory, monkeypatch)
    app = environment.app()
    task_id = _seed_tagged_tasks(app, row_count, tags_per_task)
    headers = {"X-API-Key": _api_key(app, Scope.READ)}
    client = TestClient(app)
    statements = []
    listen(
        app.state.session_factory.kw["bind"],
        "before_cursor_execute",
        lambda *args: statements.append(args[2]),
    )
    counts = []
    for url in (TASKS_PATH, f"{TASKS_PATH}/{task_id}/runs"):
        statements.clear()
        response = client.get(url, headers=headers)
        assert response.status_code == 200
        assert len(response.json()["items"]) == row_count
        counts.append(len(statements))
    environment.close()
    return counts


def _concurrent_creates(app, api_key, count):
    async def run():
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            return await asyncio.gather(
                *(
                    client.post(
                        TASKS_PATH,
                        headers={"X-API-Key": api_key},
                        json={"name": f"parallel-{n}", "command": "echo hi"},
                    )
                    for n in range(count)
                )
            )

    return [response.status_code for response in asyncio.run(run())]


def test_fr06_service_layer_holds_no_session():
    scanned_dir, expected_hits = "taskq_api/service", "0"

    hits = [
        (source.name, reference)
        for source, tree in _trees(PACKAGE_DIR.parent / scanned_dir)
        for reference in _session_references(tree)
    ]
    result_session_reference_count = len(hits)

    assert result_session_reference_count == int(expected_hits), hits  # AC-6.1-none


def test_fr06_session_scope_commits_on_success(env):
    insert_count, expected_rows = "1", "1"
    app = env.app()

    with session_scope(app.state.session_factory) as uow:
        for n in range(int(insert_count)):
            uow.tasks.add(_new_task(f"commit-{n}"))

    result_row_count = _task_count(app, "commit-")

    assert result_row_count == int(expected_rows)  # AC-6.2-commit


def test_fr06_session_scope_rolls_back_on_exception(env):
    insert_count, raised, expected_rows = "1", "RuntimeError", "0"
    app = env.app()

    with pytest.raises(RuntimeError) as caught:
        with session_scope(app.state.session_factory) as uow:
            for n in range(int(insert_count)):
                uow.tasks.add(_new_task(f"rollback-{n}"))
            raise RuntimeError("abort")

    result_raised = caught.type.__name__
    result_row_count = _task_count(app, "rollback-")

    assert result_row_count == int(expected_rows)  # AC-6.2-rollback
    assert result_raised == raised  # AC-6.2-propagates


def test_fr06_no_string_built_sql():
    scanned_dir, expected_hits = "taskq_api", "0"

    hits = [
        f"{source.name}:{node.lineno}"
        for source, tree in _trees(PACKAGE_DIR.parent / scanned_dir)
        for node in ast.walk(tree)
        if _is_string_built_sql(node)
    ]
    result_hit_count = len(hits)

    assert result_hit_count == int(expected_hits), hits  # AC-6.3-none


def test_fr06_relationship_queries_eager_load_without_n_plus_1(
    tmp_path, monkeypatch, listen
):
    small_rows, large_rows, tags_per_task = "2", "20", "2"

    result_statement_count_small = _statements_per_read(
        tmp_path, monkeypatch, listen, int(small_rows), int(tags_per_task)
    )
    result_statement_count_large = _statements_per_read(
        tmp_path, monkeypatch, listen, int(large_rows), int(tags_per_task)
    )

    assert result_statement_count_small == result_statement_count_large  # AC-6.4-constant


def test_fr06_engine_pool_size_and_pre_ping_configured(env):
    db_pool_size, expected_pre_ping = "7", "True"

    engine = env.app(pool_size=db_pool_size).state.session_factory.kw["bind"]
    result_pool_size = engine.pool.size()
    # SQLAlchemy exposes no public accessor for the pre-ping flag.
    result_pre_ping = engine.pool._pre_ping

    assert result_pool_size == int(db_pool_size)  # AC-6.5-size
    assert result_pre_ping == (expected_pre_ping == "True")  # AC-6.5-pre-ping


def test_fr06_concurrent_requests_use_separate_sessions(env, listen):
    concurrent_requests, pool_size, expected_rows = "10", "2", "10"
    app = env.app(pool_size=pool_size)
    assert app.state.session_factory.kw["bind"].pool.size() == int(pool_size)
    api_key = _api_key(app, Scope.WRITE)
    # Holding the objects keeps their ids from being reused.
    inserting_sessions = []

    def record(session, flush_context):
        if any(isinstance(row, TaskRow) for row in session.new):
            inserting_sessions.append(session)

    listen(Session, "after_flush", record)

    statuses = _concurrent_creates(app, api_key, int(concurrent_requests))
    result_session_ids = [id(session) for session in inserting_sessions]
    result_row_count = _task_count(app, "parallel-")

    assert statuses == [201] * int(concurrent_requests)
    assert result_row_count == int(expected_rows)  # NP13-all-committed
    assert len(set(result_session_ids)) == int(concurrent_requests)  # NP13-distinct-sessions


def test_fr06_commit_failure_returns_500_and_no_row(env, listen):
    command, name, expected_status, expected_rows = "echo hi", "commit-fail", "500", "0"
    app = env.app()
    api_key = _api_key(app, Scope.WRITE)
    faults = []

    def mark(session, flush_context):
        if any(isinstance(row, TaskRow) for row in session.new):
            session.info["inserts_task"] = True

    def fail(session):
        if session.info.get("inserts_task"):
            faults.append(session)
            raise RuntimeError("commit_raises")

    listen(Session, "after_flush", mark)
    listen(Session, "before_commit", fail)

    response = TestClient(app, raise_server_exceptions=False).post(
        TASKS_PATH,
        headers={"X-API-Key": api_key},
        json={"name": name, "command": command},
    )
    result_fault_count = len(faults)
    result_status_code = response.status_code
    result_row_count = _task_count(app, name)

    assert result_fault_count == 1  # AC-6.2-commit-fault-fired
    assert result_status_code == int(expected_status)  # AC-6.2-commit-fault-status
    assert result_row_count == int(expected_rows)  # AC-6.2-commit-fault-no-row


@pytest.mark.parametrize(
    ("method", "path", "body", "expected_status"),
    [
        ("POST", TASKS_PATH, {"name": "second", "command": "echo hi"}, 201),
        ("GET", TASKS_PATH, None, 200),
        ("GET", TASKS_PATH + "/{id}", None, 200),
        ("POST", TASKS_PATH + "/{id}/run", None, 202),
        ("GET", TASKS_PATH + "/{id}/runs", None, 200),
        ("DELETE", TASKS_PATH + "/{id}", None, 204),
        ("GET", "/v1/metrics", None, 200),
    ],
)
def test_fr06_one_session_per_api_request(
    env, listen, monkeypatch, method, path, body, expected_status
):
    """SPEC.md#L125: authentication, rate limit and the work share one Session."""
    app = env.app()
    client = TestClient(app)
    headers = {"X-API-Key": _api_key(app, Scope.ADMIN)}
    created = client.post(
        TASKS_PATH, headers=headers, json={"name": "first", "command": "echo hi"}
    )
    task_id = created.json()["id"]
    # The run stays queued, so no background worker opens a session here.
    monkeypatch.setattr(app.state.executor, "submit", lambda *args: None)
    # Holding the objects keeps their ids from being reused.
    begun = []

    listen(Session, "after_begin", lambda session, *_: begun.append(session))

    response = client.request(
        method, path.format(id=task_id), headers=headers, json=body
    )

    assert response.status_code == expected_status
    assert len({id(session) for session in begun}) == 1


def test_fr06_sqlite_commits_to_a_write_ahead_log_and_stays_durable(env):
    """Every authenticated request commits the rate bucket (FR-05). With the
    rollback journal each commit syncs several times, and on a shared CI disk
    that alone pushed GET p95 past NFR-01. WAL syncs once per commit; FULL
    keeps a committed transaction through a power loss."""
    engine = env.app().state.session_factory.kw["bind"]

    with engine.connect() as connection:
        journal = connection.exec_driver_sql("PRAGMA journal_mode").scalar()
        synchronous = connection.exec_driver_sql("PRAGMA synchronous").scalar()

    assert journal == "wal"
    assert synchronous == 2  # FULL

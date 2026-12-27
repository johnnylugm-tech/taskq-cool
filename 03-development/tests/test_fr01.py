"""[FR-01] Task resource CRUD API (TDD-RED).

The app is driven in process with ``fastapi.testclient.TestClient``.
Authentication and rate limiting belong to FR-03..FR-05, so ``authorize`` is
replaced by a stub that records the scopes each route declares (SAD 3.2).

Contract GREEN must satisfy (beyond SAD section 2.2):

* ``taskq_api.app.create_app(settings)`` with ``load_settings()`` reading
  ``TASKQ_DB_URL``; routes declare ``Security(authorize, scopes=[...])``.
* ``taskq_api.repository.orm.Base`` maps tables ``tasks``, ``task_results``,
  ``tags`` (generated primary key, ``name``) and ``task_tags``
  (``task_id``, ``tag_id``).
* A list response is ``{"items": [...], "next_cursor": str | null}``.
* A cursor is URL-safe base64 of a JSON array or object holding exactly the
  two keyset values (created_at first, then id).
* Task status is stored as its lower-case value (``pending``, ``done``).
"""

import base64
import binascii
import json
import re
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.security import SecurityScopes
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, event, func, insert, select, update
from sqlalchemy.engine import Engine

from taskq_api.api.deps import authorize
from taskq_api.api.schemas import TaskCreate
from taskq_api.app import create_app
from taskq_api.config import load_settings
from taskq_api.repository.orm import Base

PROBLEM_MEDIA = "application/problem+json"


class Harness:
    """One isolated app, database and client."""

    def __init__(self, app, engine):
        self.app = app
        self.engine = engine
        self.client = TestClient(app, raise_server_exceptions=False)
        self.seen_scopes = []

    def create(self, name, command="echo hi"):
        return self.client.post("/v1/tasks", json={"name": name, "command": command})

    def seed(self, count, prefix="seed"):
        task_ids = []
        for index in range(count):
            response = self.create(f"{prefix}-{index}")
            assert response.status_code == 201, response.text
            task_ids.append(response.json()["id"])
        return task_ids

    def count(self, table_name, *criteria):
        table = Base.metadata.tables[table_name]
        statement = select(func.count()).select_from(table).where(*criteria)
        with self.engine.connect() as connection:
            return connection.execute(statement).scalar_one()

    def seed_children(self, task_id, result_rows, tag_links):
        tables = Base.metadata.tables
        with self.engine.begin() as connection:
            for _ in range(result_rows):
                connection.execute(
                    insert(tables["task_results"]).values(
                        id=str(uuid.uuid4()),
                        task_id=task_id,
                        exit_code=0,
                        stdout_tail="",
                        stderr_tail="",
                        duration_ms=1,
                        finished_at=datetime.now(timezone.utc),
                    )
                )
            for index in range(tag_links):
                created = connection.execute(
                    insert(tables["tags"]).values(name=f"tag-{index}")
                )
                connection.execute(
                    insert(tables["task_tags"]).values(
                        task_id=task_id, tag_id=created.inserted_primary_key[0]
                    )
                )

    def child_counts(self, task_id):
        tables = Base.metadata.tables
        return (
            self.count("tasks", tables["tasks"].c.id == task_id),
            self.count("task_results", tables["task_results"].c.task_id == task_id),
            self.count("task_tags", tables["task_tags"].c.task_id == task_id),
        )


@pytest.fixture
def harness(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'fr01.db'}"
    monkeypatch.setenv("TASKQ_DB_URL", db_url)
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    app = create_app(load_settings())
    instance = Harness(app, engine)

    def stub_authorize(security_scopes: SecurityScopes):
        instance.seen_scopes.append(list(security_scopes.scopes))

    app.dependency_overrides[authorize] = stub_authorize
    yield instance
    instance.client.close()
    engine.dispose()


def _is_valid_command(command):
    try:
        TaskCreate(name="candidate", command=command)
    except ValueError:  # pydantic.ValidationError is a ValueError
        return False
    return True


def _decode_cursor(cursor):
    padded = cursor + "=" * (-len(cursor) % 4)
    return json.loads(base64.urlsafe_b64decode(padded.encode()))


def _encode_cursor(payload, padded):
    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
    return encoded if padded else encoded.rstrip("=")


def test_fr01_create_task_validated_by_task_create_model(harness):
    command, name = "echo hi", "t1"
    expected_model, expected_status = "TaskCreate", "201"

    response = harness.create(name, command)
    result_status_code = response.status_code
    operation = harness.app.openapi()["paths"]["/v1/tasks"]["post"]
    schema_ref = operation["requestBody"]["content"]["application/json"]["schema"]
    result_validated_by = schema_ref["$ref"].rsplit("/", 1)[-1]

    assert result_status_code == int(expected_status)  # status-matches
    assert result_validated_by == expected_model  # AC-1.1-model-validated


def test_fr01_create_task_with_write_key_returns_201_and_id(harness):
    command, name, scope = "echo hi", "t2", "write"
    expected_status = "201"

    response = harness.create(name, command)
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_task_id = response.json()["id"]
    assert len(result_task_id) > 0  # AC-1.2-has-id
    assert harness.seen_scopes == [[scope]]


def test_fr01_get_task_returns_all_fields(harness):
    command, name = "echo hi", "t3"
    expected_status = "200"
    task_id = harness.create(name, command).json()["id"]

    response = harness.client.get(f"/v1/tasks/{task_id}")
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_body = response.json()
    assert all(
        k in result_body for k in ["id", "command", "name", "status", "created_at"]
    )  # AC-1.3-fields
    result_command = result_body["command"]
    assert result_command == command  # AC-1.3-command
    assert result_body["id"] == task_id
    assert result_body["name"] == name
    assert result_body["status"] == "pending"
    assert harness.seen_scopes[-1] == ["read"]


def test_fr01_list_tasks_filters_by_status(harness):
    pending_count, done_count, status_filter = "3", "2", "done"
    expected_status, expected_count = "200", "2"
    task_ids = harness.seed(int(pending_count) + int(done_count))
    done_ids = task_ids[: int(done_count)]
    tasks = Base.metadata.tables["tasks"]
    with harness.engine.begin() as connection:
        connection.execute(
            update(tasks).where(tasks.c.id.in_(done_ids)).values(status="done")
        )

    response = harness.client.get("/v1/tasks", params={"status": status_filter})
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    items = response.json()["items"]
    result_item_count = len(items)
    assert result_item_count == int(expected_count)  # AC-1.4-filter
    assert {item["id"] for item in items} == set(done_ids)
    assert harness.seen_scopes[-1] == ["read"]


def test_fr01_list_tasks_applies_limit_and_cursor(harness):
    row_count, limit = "5", "2"
    expected_status, expected_count = "200", "2"
    harness.seed(int(row_count))

    first = harness.client.get("/v1/tasks", params={"limit": limit})
    result_status_code = first.status_code
    assert result_status_code == int(expected_status)  # status-matches
    cursor = first.json()["next_cursor"]
    assert cursor
    second = harness.client.get("/v1/tasks", params={"limit": limit, "cursor": cursor})
    assert second.status_code == int(expected_status)

    result_page1_ids = [item["id"] for item in first.json()["items"]]
    result_page2_ids = [item["id"] for item in second.json()["items"]]
    result_item_count = len(result_page1_ids)
    assert result_item_count == int(expected_count)  # AC-1.4-limit
    assert len(result_page2_ids) == int(expected_count)
    assert all(i not in result_page1_ids for i in result_page2_ids)  # AC-1.4-no-overlap


def test_fr01_delete_task_removes_task_and_results_in_one_transaction(harness):
    seeded_result_rows, seeded_tag_links, scope = "2", "1", "admin"
    expected_status, expected_remaining = "204", "0"
    task_id = harness.seed(1)[0]
    harness.seed_children(task_id, int(seeded_result_rows), int(seeded_tag_links))
    assert harness.child_counts(task_id) == (1, 2, 1)

    commits = []

    def on_commit(connection):
        commits.append(connection)

    event.listen(Engine, "commit", on_commit)
    try:
        response = harness.client.delete(f"/v1/tasks/{task_id}")
    finally:
        event.remove(Engine, "commit", on_commit)
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_task_rows, result_result_rows, result_tag_link_rows = harness.child_counts(
        task_id
    )
    assert result_task_rows == int(expected_remaining)  # AC-1.5-no-task
    assert result_result_rows == int(expected_remaining)  # AC-1.5-no-results
    assert result_tag_link_rows == int(expected_remaining)  # AC-1.5-no-tag-links
    assert len(commits) == 1
    assert harness.seen_scopes[-1] == [scope]


def test_fr01_empty_command_rejected():
    command, expected_valid = "", "False"
    result_is_valid = _is_valid_command(command)
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-empty


def test_fr01_command_over_1000_chars_rejected():
    command_char, command_length, expected_valid = "a", "1001", "False"
    result_is_valid = _is_valid_command(command_char * int(command_length))
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-too-long


def test_fr01_command_at_1000_chars_accepted():
    command_char, command_length, expected_valid = "a", "1000", "True"
    result_is_valid = _is_valid_command(command_char * int(command_length))
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-at-limit


def test_fr01_command_with_blacklisted_injection_chars_rejected():
    command, expected_valid = "echo a; rm b", "False"
    result_is_valid = _is_valid_command(command)
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-blacklist


def test_fr01_invalid_body_returns_422_problem_json(harness):
    command, name = "", "bad"
    expected_status, expected_media = "422", PROBLEM_MEDIA

    response = harness.create(name, command)
    result_status_code = response.status_code
    result_content_type = response.headers["content-type"]

    assert result_status_code == int(expected_status)  # status-matches
    assert expected_media in result_content_type  # AC-1.6-media
    assert harness.count("tasks") == 0


def test_fr01_duplicate_name_returns_409(harness):
    name, command, create_count = "dup", "echo hi", "2"
    expected_status = "409"

    responses = [harness.create(name, command) for _ in range(int(create_count))]
    assert responses[0].status_code == 201
    result_status_code = responses[-1].status_code

    assert result_status_code == int(expected_status)  # status-matches
    assert PROBLEM_MEDIA in responses[-1].headers["content-type"]
    tasks = Base.metadata.tables["tasks"]
    result_rows_with_name = harness.count("tasks", tasks.c.name == name)
    assert result_rows_with_name == 1  # AC-1.7-single-row


def test_fr01_unknown_task_id_returns_404_problem_json(harness):
    task_id = "00000000-0000-0000-0000-000000000000"
    expected_status, expected_type = "404", "/errors/not-found"

    response = harness.client.get(f"/v1/tasks/{task_id}")
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    assert PROBLEM_MEDIA in response.headers["content-type"]
    result_type = response.json()["type"]
    assert result_type == expected_type  # AC-1.8-type
    assert harness.client.delete(f"/v1/tasks/{task_id}").status_code == 404


def test_fr01_list_pagination_is_cursor_based_not_offset(harness):
    row_count, limit, inserted_between_pages = "6", "2", "1"
    expected_status = "200"
    result_preexisting_ids = harness.seed(int(row_count))
    offsets = [0]

    def record_offset(conn, cursor, statement, parameters, context, executemany):
        for match in re.finditer(r"\bOFFSET\s+(\?|\d+)", statement, re.IGNORECASE):
            value = match.group(1)
            if value == "?":
                value = parameters[statement[: match.start(1)].count("?")]
            offsets.append(int(value))

    result_seen_ids = []
    event.listen(Engine, "before_cursor_execute", record_offset)
    try:
        params = {"limit": limit}
        for page_number in range(int(row_count) + 1):
            response = harness.client.get("/v1/tasks", params=params)
            result_status_code = response.status_code
            assert result_status_code == int(expected_status)  # status-matches
            body = response.json()
            result_seen_ids.extend(item["id"] for item in body["items"])
            if page_number == 0:
                harness.seed(int(inserted_between_pages), prefix="late")
            if not body["next_cursor"]:
                break
            params = {"limit": limit, "cursor": body["next_cursor"]}
        else:
            pytest.fail("pagination did not terminate")
    finally:
        event.remove(Engine, "before_cursor_execute", record_offset)

    result_max_offset_value = max(offsets)
    assert result_max_offset_value == 0  # AC-1.9-no-offset
    assert all(i in result_seen_ids for i in result_preexisting_ids)  # AC-1.9-no-skip
    assert len(set(result_seen_ids)) == len(result_seen_ids)  # AC-1.9-no-duplicates


def test_fr01_list_default_limit_is_50(harness):
    row_count, expected_status, expected_count = "60", "200", "50"
    harness.seed(int(row_count))

    response = harness.client.get("/v1/tasks")
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_item_count = len(response.json()["items"])
    assert result_item_count == int(expected_count)  # AC-1.10-default


def test_fr01_list_limit_200_accepted(harness):
    row_count, limit = "210", "200"
    expected_status, expected_count = "200", "200"
    harness.seed(int(row_count))

    response = harness.client.get("/v1/tasks", params={"limit": limit})
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_item_count = len(response.json()["items"])
    assert result_item_count == int(expected_count)  # AC-1.10-max


def test_fr01_list_limit_over_200_returns_422(harness):
    limit, expected_status = "201", "422"

    response = harness.client.get("/v1/tasks", params={"limit": limit})
    result_status_code = response.status_code
    result_content_type = response.headers["content-type"]

    assert result_status_code == int(expected_status)  # status-matches
    assert result_content_type == "application/problem+json"  # AC-1.10-over


def test_sec_t08_injection_input_treated_as_data(harness):
    status_filter, expected_status = "done' OR '1'='1", "422"
    harness.seed(2)
    result_task_rows_before = harness.count("tasks")

    response = harness.client.get("/v1/tasks", params={"status": status_filter})
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_task_rows = harness.count("tasks")
    assert result_task_rows == result_task_rows_before  # T-08-tables-intact


def test_fr01_delete_task_failure_keeps_task_results_and_tag_links(harness):
    fault, scope = "task_row_delete_raises", "admin"
    seeded_result_rows, seeded_tag_links, expected_status = "2", "1", "500"
    task_id = harness.seed(1)[0]
    harness.seed_children(task_id, int(seeded_result_rows), int(seeded_tag_links))
    deletes = []
    fired = []

    def fail_task_delete(conn, cursor, statement, parameters, context, executemany):
        match = re.match(r'\s*DELETE\s+FROM\s+"?(\w+)"?', statement, re.IGNORECASE)
        if not match:
            return
        deletes.append(match.group(1))
        if match.group(1) == "tasks":
            fired.append(fault)
            raise RuntimeError(fault)

    event.listen(Engine, "before_cursor_execute", fail_task_delete)
    try:
        response = harness.client.delete(f"/v1/tasks/{task_id}")
    finally:
        event.remove(Engine, "before_cursor_execute", fail_task_delete)
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    result_fault_count = len(fired)
    assert result_fault_count == 1  # AC-1.5-fault-fired
    # the child deletes must have run before the fault, per the SAD 3.3 order
    assert {"task_results", "task_tags"} <= set(deletes[:-1])
    result_task_rows, result_result_rows, result_tag_link_rows = harness.child_counts(
        task_id
    )
    assert result_task_rows == 1  # AC-1.5-task-kept
    assert result_result_rows == int(seeded_result_rows)  # AC-1.5-results-kept
    assert result_tag_link_rows == int(seeded_tag_links)  # AC-1.5-tag-links-kept
    assert harness.seen_scopes[-1] == [scope]


def test_fr01_undecodable_cursor_returns_422(harness):
    cursor = "%%%not-a-cursor"
    expected_status, expected_type = "422", "/errors/validation"
    harness.seed(2)

    response = harness.client.get("/v1/tasks", params={"cursor": cursor})
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    assert PROBLEM_MEDIA in response.headers["content-type"]
    result_type = response.json()["type"]
    assert result_type == expected_type  # T-08-cursor-type
    assert harness.count("tasks") == 2


def test_fr01_wrong_typed_cursor_returns_422(harness):
    cursor_created_at, cursor_id = "not-a-timestamp", "not-a-task-id"
    expected_status, expected_type = "422", "/errors/validation"
    harness.seed(2)
    real_cursor = harness.client.get("/v1/tasks", params={"limit": "1"}).json()[
        "next_cursor"
    ]
    try:
        payload = _decode_cursor(real_cursor)
    except (binascii.Error, ValueError):
        pytest.fail("cursor is not URL-safe base64 JSON (see module docstring)")
    assert len(payload) == 2
    if isinstance(payload, dict):
        forged = dict(zip(payload, [cursor_created_at, cursor_id]))
    else:
        forged = [cursor_created_at, cursor_id]
    cursor = _encode_cursor(forged, padded=real_cursor.endswith("="))

    response = harness.client.get("/v1/tasks", params={"cursor": cursor})
    result_status_code = response.status_code

    assert result_status_code == int(expected_status)  # status-matches
    assert PROBLEM_MEDIA in response.headers["content-type"]
    result_type = response.json()["type"]
    assert result_type == expected_type  # T-08-cursor-type


def test_fr01_command_with_blacklisted_injection_chars_rejected_pipe():
    command, expected_valid = "echo a | rm b", "False"
    result_is_valid = _is_valid_command(command)
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-blacklist


def test_fr01_command_with_blacklisted_injection_chars_rejected_ampersand():
    command, expected_valid = "echo a & rm b", "False"
    result_is_valid = _is_valid_command(command)
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-blacklist


def test_fr01_command_with_blacklisted_injection_chars_rejected_dollar():
    command, expected_valid = "echo $HOME", "False"
    result_is_valid = _is_valid_command(command)
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-blacklist


def test_fr01_command_with_blacklisted_injection_chars_rejected_greater_than():
    command, expected_valid = "echo a > b", "False"
    result_is_valid = _is_valid_command(command)
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-blacklist


def test_fr01_command_with_blacklisted_injection_chars_rejected_less_than():
    command, expected_valid = "echo a < b", "False"
    result_is_valid = _is_valid_command(command)
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-blacklist


def test_fr01_command_with_blacklisted_injection_chars_rejected_backtick():
    command, expected_valid = "echo `id`", "False"
    result_is_valid = _is_valid_command(command)
    assert result_is_valid == (expected_valid == "True")  # AC-1.6-blacklist


# Each example empties the table first, so sharing the fixture is safe.
@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
# Few distinct seconds, so rows often tie on created_at.
@given(
    seconds=st.lists(st.integers(min_value=0, max_value=3), max_size=12),
    limit=st.integers(min_value=1, max_value=13),
)
def test_fr01_pagination_pages_partition_property(harness, seconds, limit):
    table = Base.metadata.tables["tasks"]
    result_all_ids = [str(uuid.uuid4()) for _ in seconds]
    with harness.engine.begin() as connection:
        connection.execute(table.delete())
        for task_id, second in zip(result_all_ids, seconds):
            connection.execute(
                insert(table).values(
                    id=task_id,
                    name=task_id,
                    command="echo hi",
                    status="pending",
                    created_at=datetime(2026, 1, 1, 0, 0, second, tzinfo=timezone.utc),
                )
            )

    result_paged_ids = []
    params = {"limit": limit}
    for _ in range(len(seconds) + 1):
        response = harness.client.get("/v1/tasks", params=params)
        assert response.status_code == 200, response.text
        body = response.json()
        assert len(body["items"]) <= limit
        result_paged_ids.extend(item["id"] for item in body["items"])
        if not body["next_cursor"]:
            break
        params = {"limit": limit, "cursor": body["next_cursor"]}
    else:
        pytest.fail("pagination did not terminate")

    assert sorted(result_paged_ids) == sorted(result_all_ids)  # PROP-FR01-pages-partition

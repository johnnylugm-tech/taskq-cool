"""Requests that behaved differently on PostgreSQL. [FR-01] [FR-05] [FR-06]"""

import base64
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.exc import StatementError

LONG_NAME = "".join(chr(0x4E00 + n * 7919 % 20000) for n in range(1000))


def _create(client, name):
    return client.post("/v1/tasks", json={"name": name, "command": "true"})


def test_pg_long_names_are_stored_and_unique(service):
    """CR-05: the name did not fit the unique index."""
    client = service.start()

    created = _create(client, LONG_NAME)
    assert created.status_code == 201
    task = client.get(f"/v1/tasks/{created.json()['id']}").json()
    assert task["name"] == LONG_NAME
    assert _create(client, LONG_NAME).status_code == 409
    assert _create(client, LONG_NAME[:-1] + "x").status_code == 201


def test_pg_names_that_look_escaped_stay_different(service):
    """CR-05: the index hashes the name's own bytes, not an unescaped form."""
    client = service.start()
    names = ["A", "\\101", "\\x41", "\\\\101", "\\", "\\\\", "中", "\\344\\270\\255"]

    assert [_create(client, name).status_code for name in names] == [201] * len(names)
    assert [_create(client, name).status_code for name in names] == [409] * len(names)


def test_pg_one_of_many_concurrent_equal_names_wins(service):
    client = service.start(db_pool_size=10)

    with ThreadPoolExecutor(10) as pool:
        answers = list(pool.map(lambda _: _create(client, "same"), range(20)))

    assert sorted(a.status_code for a in answers) == [201] + [409] * 19


def test_pg_rate_limit_is_exact_under_concurrency(service):
    """The bucket row is locked, so concurrent requests cannot overspend it."""
    client = service.start(rate_burst=5, rate_per_sec=0.001, db_pool_size=10)

    with ThreadPoolExecutor(10) as pool:
        answers = list(pool.map(lambda _: client.get("/v1/tasks"), range(20)))

    assert sorted(a.status_code for a in answers) == [200] * 5 + [429] * 15


def test_pg_unstorable_input_is_refused(service):
    """CR-03: each of these gave 500."""
    client = service.start()
    cursor = base64.urlsafe_b64encode(
        json.dumps(["0001-01-01T00:00:00+23:59", "x"]).encode()
    ).decode()

    for name in ("a\\u0000b", "a\\ud800"):
        body = f'{{"name": "{name}", "command": "true"}}'
        assert client.post("/v1/tasks", content=body).status_code == 422
    assert client.get("/v1/tasks/%00").status_code == 404
    refused = client.get("/v1/tasks", params={"cursor": cursor.rstrip("=")})
    assert refused.status_code == 422


def test_pg_connection_broken_by_the_driver_is_not_reused(service):
    """CR-03: the next users of that connection read the wrong replies."""
    client = service.start(db_pool_size=1)
    engine = client.app.state.session_factory.kw["bind"]

    with pytest.raises((StatementError, UnicodeEncodeError)):
        with engine.connect() as connection:
            connection.execute(text("SELECT CAST(:v AS text)"), {"v": "\ud800"})

    assert [client.get("/v1/tasks").status_code for _ in range(3)] == [200] * 3


def test_pg_refused_connection_is_503_until_accepted_again(service):
    """CR-04: the driver reports a refusal like a wrong statement."""
    client = service.start()

    service.db.refuse()
    refused = [client.get(path).status_code for path in ("/v1/tasks", "/readyz")]
    service.db.accept()

    assert refused == [503, 503]
    assert client.get("/v1/tasks").status_code == 200


def test_pg_wrong_statement_is_still_500(service):
    """CR-04 counterexample: a defect must not look like an outage."""
    client = service.start()

    service.db.query("ALTER TABLE task_results RENAME TO gone")

    assert client.get("/v1/metrics").status_code == 500

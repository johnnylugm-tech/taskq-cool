"""Migrations on PostgreSQL: the v3 data move and the unique name index. [FR-07]"""

import json

from alembic import command
from alembic.config import Config

from taskq_api.repository import schema_state

STAMP = "2026-01-02T03:04:05.123456+00:00"
LONG_NAME = "".join(chr(0x4E00 + n * 7919 % 20000) for n in range(1000))


def _alembic(direction, revision):
    config = Config()
    config.set_main_option("script_location", "03-development/src/migrations")
    getattr(command, direction)(config, revision)


def _result(number, exit_code):
    return {
        "id": f"result-{number}",
        "exit_code": exit_code,
        "stdout_tail": f'結果 "{number}" \\ 100%\n',
        "stderr_tail": "",
        "duration_ms": number,
        "finished_at": STAMP,
    }


RESULTS = [_result(1, 0), _result(2, None), _result(3, -9)]


def _insert_task(db, task_id, name, result_json=None):
    db.query(
        "INSERT INTO tasks (id, name, command, status, created_at, result_json)"
        " VALUES (:id, :name, 'echo', 'done', :stamp, :result_json)",
        id=task_id,
        name=name,
        stamp=STAMP,
        result_json=result_json,
    )


def _stored_results(db):
    return db.query(
        "SELECT task_id, id, exit_code, stdout_tail, stderr_tail, duration_ms,"
        " finished_at = CAST(:stamp AS timestamptz) FROM task_results ORDER BY id",
        stamp=STAMP,
    )


def test_pg_v3_round_trip_keeps_every_column(db):
    _alembic("upgrade", "v1")
    _insert_task(db, "with", LONG_NAME, json.dumps(RESULTS))
    _insert_task(db, "without", "no results")

    _alembic("upgrade", "head")
    expected = [("with", *(r[k] for k in list(r)[:-1]), True) for r in RESULTS]
    assert _stored_results(db) == expected
    tasks = db.query("SELECT * FROM tasks ORDER BY id")
    assert [row[0] for row in tasks] == ["with", "without"]

    _alembic("downgrade", "-1")
    folded = dict(db.query("SELECT id, result_json FROM tasks"))
    assert folded["without"] is None
    assert len(json.loads(folded["with"])) == len(RESULTS)

    _alembic("upgrade", "head")
    assert _stored_results(db) == expected
    assert db.query("SELECT * FROM tasks ORDER BY id") == tasks


def test_pg_downgrade_to_base_leaves_no_application_table(db):
    schema_state.upgrade_head()

    _alembic("downgrade", "base")

    assert db.query("SELECT tablename FROM pg_tables WHERE schemaname = 'public'") == [
        ("alembic_version",)
    ]

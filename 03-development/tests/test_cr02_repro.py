"""CR-02 repro: the pinned runtime had no PostgreSQL driver. [FR-06] [FR-07]

SPEC 2 names PostgreSQL as the production database and ADR-004 names pg8000,
but requirements.txt did not list it, so no engine could be created.
"""

from pathlib import Path

from taskq_api.repository.session import make_session_factory

ROOT = Path(__file__).resolve().parents[2]


def test_cr02_postgresql_engine_can_be_created():
    factory = make_session_factory("postgresql+pg8000://u:p@db.invalid/taskq", 1)

    result_dialect = factory.kw["bind"].dialect

    assert (result_dialect.name, result_dialect.driver) == ("postgresql", "pg8000")


def test_cr02_postgresql_driver_is_a_pinned_runtime_dependency():
    for name in ("requirements.txt", "requirements.lock"):
        result_pins = (ROOT / name).read_text().splitlines()
        assert any(line.startswith("pg8000==") for line in result_pins), name

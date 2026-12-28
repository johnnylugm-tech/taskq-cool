"""CR-04 repro: a refused PostgreSQL connection gave 500, not 503. [FR-06]

``pg8000`` raises ``ProgrammingError`` both when the server refuses a
connection and when a statement is wrong. Only the first means not ready.
"""

import pytest
from pg8000.dbapi import ProgrammingError as DriverError
from sqlalchemy import event
from sqlalchemy.exc import ProgrammingError

from taskq_api.errors import NotReadyError
from taskq_api.repository.session import make_session_factory, session_scope


@pytest.mark.parametrize(
    "sqlstate",
    ["53300", "55000", "28P01", "3D000"],
    ids=["connection_limit", "refuses_connections", "wrong_password", "no_database"],
)
def test_cr04_refused_connection_is_not_ready(sqlstate):
    factory = make_session_factory("postgresql+pg8000://u:p@db.invalid/taskq", 1)

    def refuse(*args):
        raise DriverError({"C": sqlstate})

    event.listen(factory.kw["bind"], "do_connect", refuse)

    with pytest.raises(NotReadyError), session_scope(factory):
        pass


def test_cr04_wrong_statement_is_not_reported_as_not_ready(tmp_path):
    factory = make_session_factory(f"sqlite:///{tmp_path / 'cr04.db'}", 1)
    wrong = ProgrammingError("selec 1", {}, DriverError({"C": "42601"}))

    with pytest.raises(ProgrammingError), session_scope(factory):
        raise wrong

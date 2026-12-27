"""Run revisions against ``TASKQ_DB_URL``, one transaction each. [FR-07]

Citations: SPEC.md#L140-L143; 02-architecture/SAD.md#L245
"""

# pragma: no error-handling - a failed step must raise so Alembic rolls it back

from typing import Any

from alembic import context
from sqlalchemy import Connection, create_engine, event, pool

from taskq_api.config import load_settings


def _disable_driver_transactions(dbapi_connection: Any, record: Any) -> None:
    """Stop ``sqlite3`` managing transactions, which skips DDL. [FR-07]

    Citations: 02-architecture/SAD.md#L245
    """
    dbapi_connection.isolation_level = None


def _begin(connection: Connection) -> None:
    """Open the transaction that ``sqlite3`` no longer opens. [FR-07]

    Citations: 02-architecture/SAD.md#L245
    """
    connection.exec_driver_sql("BEGIN")


def _run(**target: Any) -> None:
    """Configure the context and run the pending revisions. [FR-07]

    Citations: 02-architecture/SAD.md#L245
    """
    context.configure(transactional_ddl=True, transaction_per_migration=True, **target)
    with context.begin_transaction():
        context.run_migrations()


def _run_online(url: str) -> None:
    """Apply revisions to the live database. [FR-07]

    Citations: SPEC.md#L140; 02-architecture/SAD.md#L245
    """
    engine = create_engine(url, poolclass=pool.NullPool)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _disable_driver_transactions)
        event.listen(engine, "begin", _begin)
    with engine.connect() as connection:
        _run(connection=connection)


if context.is_offline_mode():
    _run(url=load_settings().db_url)
else:
    _run_online(load_settings().db_url)

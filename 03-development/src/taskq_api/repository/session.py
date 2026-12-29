"""Engine and transaction boundary. [FR-01] [FR-06]

Citations: 02-architecture/SAD.md#L130; 02-architecture/SAD.md#L164
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, make_url, text
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session, sessionmaker

from taskq_api.errors import DatabaseUnavailableError, NotReadyError
from taskq_api.repository.key_repo import KeyRepository
from taskq_api.repository.lease_repo import LeaseRepository
from taskq_api.repository.rate_repo import RateRepository
from taskq_api.repository.result_repo import ResultRepository
from taskq_api.repository.task_repo import TaskRepository

SessionFactory = sessionmaker[Session]

_SYNC_COMMIT = text("PRAGMA synchronous=FULL")
_NO_SYNC_COMMIT = text("PRAGMA synchronous=NORMAL")


class UnitOfWork:
    """Repositories sharing one transaction. [FR-01] [FR-02] [FR-03] [FR-05]

    Citations: SPEC.md#L98; 02-architecture/SAD.md#L164
    """

    def __init__(self, session: Session) -> None:
        """Expose repositories over ``session``. [FR-01]

        Citations: 02-architecture/SAD.md#L164
        """
        self.tasks = TaskRepository(session)
        self.leases = LeaseRepository(session)
        self.results = ResultRepository(session)
        self.keys = KeyRepository(session)
        self.rates = RateRepository(session)


def _use_write_ahead_log(connection, record) -> None:
    """One sync per commit instead of several, without giving up durability."""
    cursor = connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=FULL")
    cursor.close()


def _drop_connection_left_mid_message(context) -> None:
    """Discard the connection when the driver itself failed, not the server.

    ``pg8000`` converts parameters after sending part of a statement; a failed
    conversion leaves the connection out of step, so its next user would read
    the wrong replies.
    """
    if not isinstance(context.original_exception, context.dialect.dbapi.Error):
        context.is_disconnect = True
        context.invalidate_pool_on_disconnect = False


def make_session_factory(
    db_url: str, pool_size: int, network_timeout: float | None = None
) -> SessionFactory:
    """Create the pooled engine and its session factory. [FR-01] [FR-06]

    Connections are pinged on checkout, so a dropped one is replaced. SQLite
    files are switched to write-ahead logging (NFR-01: every authenticated
    request commits). ``network_timeout`` bounds each wait on a PostgreSQL
    socket, so a connection that stops answering is replaced.

    Citations: SPEC.md#L128; 02-architecture/SAD.md#L130
    """
    options = {}
    if network_timeout and make_url(db_url).get_driver_name() == "pg8000":
        options["connect_args"] = {"timeout": network_timeout}
    engine = create_engine(db_url, pool_size=pool_size, pool_pre_ping=True, **options)
    event.listen(engine, "handle_error", _drop_connection_left_mid_message)
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _use_write_ahead_log)
    return sessionmaker(engine)


class RequestSession:
    """The one ``Session`` of an API request, used for its transactions. [FR-06]

    Citations: SPEC.md#L125; 02-architecture/SAD.md#L164
    """

    def __init__(self, session: Session) -> None:
        """Hold ``session``; no connection is taken until a transaction. [FR-06]

        Citations: SPEC.md#L125
        """
        self._session = session

    def _connect(self) -> None:
        """Take the connection now: any refusal means not ready. [FR-06]

        ``pg8000`` reports a server's refusal as ``ProgrammingError``, the class
        it also uses for a wrong statement, so the two are told apart by phase.

        Citations: SPEC.md#L343; 02-architecture/SAD.md#L274
        """
        try:
            self._session.connection()
        except DBAPIError as exc:
            raise DatabaseUnavailableError from exc

    @contextmanager
    def transaction(self, *, durable: bool = True) -> Iterator[UnitOfWork]:
        """Commit on success, roll back on any exception. [FR-01] [FR-05]

        Connection failures surface as ``NotReadyError``. With ``durable=False``
        a SQLite commit does not wait for the disk: a power loss may drop it.

        Citations: 01-requirements/SRS.md#L110; 02-architecture/SAD.md#L209;
        02-architecture/SAD.md#L274
        """
        try:
            with self._session.begin():
                self._connect()
                if self._session.get_bind().dialect.name == "sqlite":
                    self._session.execute(_SYNC_COMMIT if durable else _NO_SYNC_COMMIT)
                yield UnitOfWork(self._session)
        except (OperationalError, InterfaceError, PoolTimeoutError) as exc:
            raise NotReadyError from exc


@contextmanager
def request_session(factory: SessionFactory) -> Iterator[RequestSession]:
    """Open one ``Session`` and close it on exit. [FR-06]

    Citations: SPEC.md#L125; 02-architecture/SAD.md#L164
    """
    with factory() as session:
        yield RequestSession(session)


@contextmanager
def session_scope(factory: SessionFactory) -> Iterator[UnitOfWork]:
    """One transaction on its own ``Session``, outside a request. [FR-06]

    Citations: SPEC.md#L125; 02-architecture/SAD.md#L164
    """
    with request_session(factory) as session, session.transaction() as uow:
        yield uow

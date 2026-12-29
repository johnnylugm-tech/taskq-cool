"""Connectivity and schema revision checks. [FR-07] [FR-09]

Citations: SPEC.md#L152-L160; 02-architecture/SAD.md#L138; 02-architecture/SAD.md#L319
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.exc import SQLAlchemyError

from taskq_api.errors import DatabaseUnavailableError
from taskq_api.repository.session import SessionFactory

_SCRIPTS = Path(__file__).resolve().parents[2] / "migrations"


def _alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(_SCRIPTS))
    return config


def current_revision(factory: SessionFactory) -> str | None:
    """Ask the database for its applied revision; None before the first. [FR-09]

    One attempt: any database failure is reported, never retried.

    Citations: SPEC.md#L157; SPEC.md#L202
    """
    try:
        with factory() as session:
            return MigrationContext.configure(
                session.connection()
            ).get_current_revision()
    except SQLAlchemyError as exc:
        raise DatabaseUnavailableError from exc


def head_revision() -> str | None:
    """Return the newest revision shipped with the code. [FR-09]

    Citations: SPEC.md#L157; SPEC.md#L160
    """
    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def upgrade_head() -> None:
    """Upgrade the ``TASKQ_DB_URL`` database to the newest revision. [FR-07]

    Citations: SPEC.md#L140; 02-architecture/SAD.md#L319
    """
    command.upgrade(_alembic_config(), "head")

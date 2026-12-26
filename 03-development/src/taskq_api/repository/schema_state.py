"""Schema revision control through Alembic. [FR-07]

Citations: 02-architecture/SAD.md#L127; 02-architecture/SAD.md#L303
"""

from pathlib import Path

from alembic import command
from alembic.config import Config

_SCRIPTS = Path(__file__).resolve().parents[2] / "migrations"


def upgrade_head() -> None:
    """Upgrade the ``TASKQ_DB_URL`` database to the newest revision. [FR-07]

    Citations: SPEC.md#L140; 02-architecture/SAD.md#L303
    """
    config = Config()
    config.set_main_option("script_location", str(_SCRIPTS))
    command.upgrade(config, "head")

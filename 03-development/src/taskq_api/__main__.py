"""Management CLI composition root. [FR-03] [FR-07] [FR-09]

Citations: SPEC.md#L54; SPEC.md#L105; 02-architecture/SAD.md#L101; 02-architecture/SAD.md#L303
"""

import argparse
import sys

from taskq_api.config import load_settings
from taskq_api.errors import NotReadyError
from taskq_api.models.domain import Scope
from taskq_api.repository import schema_state
from taskq_api.repository.session import (
    SessionFactory,
    make_session_factory,
    session_scope,
)
from taskq_api.service import auth, health


def _session_factory() -> SessionFactory:
    """Open the configured database for one command."""
    settings = load_settings()
    return make_session_factory(settings.db_url, settings.db_pool_size)


def _migrate(args: argparse.Namespace) -> int:
    """Upgrade the database to the newest revision. [FR-07]

    Citations: 02-architecture/SAD.md#L303
    """
    schema_state.upgrade_head()
    return 0


def _create_key(args: argparse.Namespace) -> int:
    """Create a key; the plaintext is the only output. [FR-03]

    Citations: SPEC.md#L105
    """
    factory = _session_factory()
    with session_scope(factory) as uow:
        plaintext = auth.create_key(uow, Scope(args.scope))
    # Printed after the commit, so a shown key is always a stored one.
    sys.stdout.write(plaintext + "\n")
    return 0


def _healthcheck(args: argparse.Namespace) -> int:
    """Run the readiness check; 1 and the reason when it fails. [FR-09]

    Citations: SPEC.md#L54; SPEC.md#L157; 02-architecture/SAD.md#L303
    """
    factory = _session_factory()
    try:
        health.readiness(factory)
    except NotReadyError as exc:
        sys.stderr.write(exc.detail + "\n")
        return 1
    return 0


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="taskq_api")
    commands = parser.add_subparsers(required=True)
    migrate = commands.add_parser("migrate", help="upgrade the schema to head")
    migrate.set_defaults(handler=_migrate)
    key = commands.add_parser("key", help="manage API keys")
    actions = key.add_subparsers(required=True)
    create = actions.add_parser("create", help="create a key and print it once")
    create.add_argument("--scope", required=True, choices=[s.value for s in Scope])
    create.set_defaults(handler=_create_key)
    check = commands.add_parser("healthcheck", help="exit non-zero unless ready")
    check.set_defaults(handler=_healthcheck)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run ``migrate``, ``key create`` or ``healthcheck``. [FR-03] [FR-07] [FR-09]

    Citations: SPEC.md#L105; 02-architecture/SAD.md#L303
    """
    args = _parse(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())

"""Management CLI composition root. [FR-03]

Citations: SPEC.md#L105; 02-architecture/SAD.md#L101
"""

import argparse
import sys

from taskq_api.config import load_settings
from taskq_api.models.domain import Scope
from taskq_api.repository.session import make_session_factory, session_scope
from taskq_api.service import auth


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="taskq_api")
    commands = parser.add_subparsers(required=True)
    key = commands.add_parser("key", help="manage API keys")
    actions = key.add_subparsers(required=True)
    create = actions.add_parser("create", help="create a key and print it once")
    create.add_argument("--scope", required=True, choices=[s.value for s in Scope])
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run ``key create``; the plaintext is the only output. [FR-03]

    Citations: SPEC.md#L105
    """
    args = _parse(argv)
    settings = load_settings()
    factory = make_session_factory(settings.db_url, settings.db_pool_size)
    with session_scope(factory) as uow:
        plaintext = auth.create_key(uow, Scope(args.scope))
    # Printed after the commit, so a shown key is always a stored one.
    sys.stdout.write(plaintext + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

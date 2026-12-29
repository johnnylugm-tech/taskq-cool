"""Readiness decision. [FR-09]

Citations: SPEC.md#L157-L160; 02-architecture/SAD.md#L128
"""

# pragma: no error-handling - schema_state raises the typed not-ready error

from taskq_api.errors import MigrationPendingError
from taskq_api.repository import schema_state
from taskq_api.repository.session import SessionFactory


def readiness(factory: SessionFactory) -> None:
    """Raise a not-ready error naming the check that failed. [FR-09]

    Evaluated on every call, so a later downgrade is noticed.

    Citations: SPEC.md#L157; SPEC.md#L160; SPEC.md#L366-L367
    """
    if schema_state.current_revision(factory) != schema_state.head_revision():
        raise MigrationPendingError

"""Authorization gate and unit-of-work provider. [FR-01]

Citations: 02-architecture/SAD.md#L105; 02-architecture/SAD.md#L203
"""

from collections.abc import Iterator

from fastapi import Request
from fastapi.security import SecurityScopes

from taskq_api.errors import UnauthenticatedError
from taskq_api.repository.session import UnitOfWork, session_scope


def authorize(security_scopes: SecurityScopes) -> None:
    """Deny every request until FR-03 adds key verification. [FR-01]

    Citations: 02-architecture/SAD.md#L203
    """
    raise UnauthenticatedError


def get_uow(request: Request) -> Iterator[UnitOfWork]:
    """Provide one transaction per request. [FR-01]

    Citations: 02-architecture/SAD.md#L154; 02-architecture/SAD.md#L199
    """
    with session_scope(request.app.state.session_factory) as uow:
        yield uow

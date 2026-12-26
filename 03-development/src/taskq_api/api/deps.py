"""Authorization gate and unit-of-work provider. [FR-01] [FR-03] [FR-04]

Citations: 02-architecture/SAD.md#L105; 02-architecture/SAD.md#L203
"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Request, Security, params
from fastapi.security import APIKeyHeader, SecurityScopes

from taskq_api.errors import ForbiddenError
from taskq_api.models.domain import Scope
from taskq_api.repository.session import UnitOfWork, session_scope
from taskq_api.service import auth

# auto_error=False so a missing header gets the same problem+json as a bad one.
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def authorize(
    security_scopes: SecurityScopes,
    request: Request,
    api_key: Annotated[str | None, Security(_api_key_header)],
) -> None:
    """Require a valid API key with the declared scopes. [FR-03] [FR-04]

    The single authorization gate. It runs in its own short transaction,
    before any resource lookup, and denies a route that declares no scope.

    Citations: SPEC.md#L103-L106; SPEC.md#L111-L113; 02-architecture/SAD.md#L154;
    02-architecture/SAD.md#L203
    """
    with session_scope(request.app.state.session_factory) as uow:
        key = auth.authenticate(uow, api_key)
    if not security_scopes.scopes:
        raise ForbiddenError
    for scope in security_scopes.scopes:
        auth.require_scope(key.scope, Scope(scope))


def requires(scope: Scope) -> params.Security:
    """Declare the scope a route needs, enforced by ``authorize``. [FR-04]

    Citations: SPEC.md#L111-L113; 02-architecture/SAD.md#L203
    """
    return Security(authorize, scopes=[scope.value])


def get_uow(request: Request) -> Iterator[UnitOfWork]:
    """Provide one transaction per request. [FR-01]

    Citations: 02-architecture/SAD.md#L154; 02-architecture/SAD.md#L199
    """
    with session_scope(request.app.state.session_factory) as uow:
        yield uow

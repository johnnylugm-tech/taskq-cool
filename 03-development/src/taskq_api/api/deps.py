"""Authorization gate and unit-of-work provider. [FR-01]

Citations: 02-architecture/SAD.md#L105; 02-architecture/SAD.md#L203
"""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Request, Security
from fastapi.security import APIKeyHeader, SecurityScopes

from taskq_api.repository.session import UnitOfWork, session_scope
from taskq_api.service import auth

# auto_error=False so a missing header gets the same problem+json as a bad one.
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def authorize(
    security_scopes: SecurityScopes,
    request: Request,
    api_key: Annotated[str | None, Security(_api_key_header)],
) -> None:
    """Require a valid API key, in its own short transaction. [FR-03]

    Scope enforcement belongs to FR-04.

    Citations: SPEC.md#L103-L106; 02-architecture/SAD.md#L154;
    02-architecture/SAD.md#L203
    """
    with session_scope(request.app.state.session_factory) as uow:
        auth.authenticate(uow, api_key)


def get_uow(request: Request) -> Iterator[UnitOfWork]:
    """Provide one transaction per request. [FR-01]

    Citations: 02-architecture/SAD.md#L154; 02-architecture/SAD.md#L199
    """
    with session_scope(request.app.state.session_factory) as uow:
        yield uow

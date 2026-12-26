"""Authorization gate and unit-of-work provider. [FR-01] [FR-03] [FR-04] [FR-05]

Citations: 02-architecture/SAD.md#L105; 02-architecture/SAD.md#L203
"""

from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Request, Security, params
from fastapi.security import APIKeyHeader, SecurityScopes
from sqlalchemy.exc import OperationalError

from taskq_api.errors import ForbiddenError, NotReadyError, RateLimitedError
from taskq_api.models.domain import ApiKey, Scope
from taskq_api.repository.session import UnitOfWork, session_scope
from taskq_api.service import auth, ratelimit

# auto_error=False so a missing header gets the same problem+json as a bad one.
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _admit(request: Request, api_key: str | None) -> ApiKey:
    """Authenticate the key and charge its bucket in one transaction. [FR-05]

    Fails closed: without the database nothing is admitted.

    Citations: SPEC.md#L117-L119; 02-architecture/SAD.md#L203
    """
    settings = request.app.state.settings
    try:
        with session_scope(request.app.state.session_factory) as uow:
            key = auth.authenticate(uow, api_key)
            retry_after = ratelimit.consume_token(
                uow,
                key.id,
                burst=settings.rate_burst,
                rate_per_sec=settings.rate_per_sec,
                now=datetime.now(timezone.utc),
            )
    except OperationalError as exc:
        raise NotReadyError from exc
    # Raised after the commit, so the rejection stays counted.
    if retry_after:
        raise RateLimitedError(retry_after)
    return key


def authorize(
    security_scopes: SecurityScopes,
    request: Request,
    api_key: Annotated[str | None, Security(_api_key_header)],
) -> None:
    """Require a valid, in-budget API key with the declared scopes. [FR-03] [FR-05]

    The single authorization gate. It runs in its own short transaction,
    before any resource lookup, and denies a route that declares no scope.

    Citations: SPEC.md#L103-L106; SPEC.md#L111-L113; 02-architecture/SAD.md#L154;
    02-architecture/SAD.md#L203; SPEC.md#L117-L119
    """
    key = _admit(request, api_key)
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

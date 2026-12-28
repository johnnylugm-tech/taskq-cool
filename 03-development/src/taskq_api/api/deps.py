"""Authorization gate and unit-of-work provider. [FR-01] [FR-03] [FR-04] [FR-05]

Citations: 02-architecture/SAD.md#L105; 02-architecture/SAD.md#L203
"""

# pragma: no error-handling - errors propagate to the handlers in api/problems.py

from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, Request, Security, params
from fastapi.security import APIKeyHeader, SecurityScopes

from taskq_api.errors import ForbiddenError, RateLimitedError
from taskq_api.models.domain import ApiKey, Scope
from taskq_api.repository.session import RequestSession, UnitOfWork, request_session
from taskq_api.service import auth, ratelimit

# auto_error=False so a missing header gets the same problem+json as a bad one.
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_session(request: Request) -> Iterator[RequestSession]:
    """Provide the request's one ``Session``; FastAPI caches it. [FR-06]

    Citations: SPEC.md#L125; 02-architecture/SAD.md#L154
    """
    with request_session(request.app.state.session_factory) as session:
        yield session


# "function" scope closes before the response is sent.
CurrentSession = Annotated[RequestSession, Depends(get_session, scope="function")]


def _admit(request: Request, session: RequestSession, api_key: str | None) -> ApiKey:
    """Authenticate the key and charge its bucket in one transaction. [FR-05]

    Fails closed: without the database nothing is admitted. The commit does not
    wait for the disk (NFR-01); a power loss may refund the last tokens.

    Citations: SPEC.md#L117-L119; 02-architecture/SAD.md#L203
    """
    settings = request.app.state.settings
    with session.transaction(durable=False) as uow:
        key = auth.authenticate(uow, api_key)
        retry_after = ratelimit.consume_token(
            uow,
            key.id,
            burst=settings.rate_burst,
            rate_per_sec=settings.rate_per_sec,
            now=datetime.now(timezone.utc),
        )
    # Raised after the commit, so the rejection stays counted.
    if retry_after:
        raise RateLimitedError(retry_after)
    return key


def authorize(
    security_scopes: SecurityScopes,
    request: Request,
    session: CurrentSession,
    api_key: Annotated[str | None, Security(_api_key_header)],
) -> None:
    """Require a valid, in-budget API key with the declared scopes. [FR-03] [FR-05]

    The single authorization gate. It runs in its own short transaction,
    before any resource lookup, and denies a route that declares no scope.

    Citations: SPEC.md#L103-L106; SPEC.md#L111-L113; 02-architecture/SAD.md#L154;
    02-architecture/SAD.md#L203; SPEC.md#L117-L119
    """
    key = _admit(request, session, api_key)
    if not security_scopes.scopes:
        raise ForbiddenError
    for scope in security_scopes.scopes:
        auth.require_scope(key.scope, Scope(scope))


def requires(scope: Scope) -> params.Security:
    """Declare the scope a route needs, enforced by ``authorize``. [FR-04]

    Citations: SPEC.md#L111-L113; 02-architecture/SAD.md#L203
    """
    return Security(authorize, scopes=[scope.value])


def get_uow(session: CurrentSession) -> Iterator[UnitOfWork]:
    """Provide the request's business transaction. [FR-01]

    Citations: 02-architecture/SAD.md#L154; 02-architecture/SAD.md#L199
    """
    with session.transaction() as uow:
        yield uow

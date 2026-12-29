"""Map every error to problem+json. [FR-01] [FR-10]

Citations: SPEC.md#L162-L168; 01-requirements/SRS.md#L114-L116;
02-architecture/SAD.md#L112; 02-architecture/SAD.md#L276
"""

# pragma: no error-handling - these functions are the error handlers

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from taskq_api.api.middleware import CORRELATION_HEADER
from taskq_api.errors import FrameworkError, ProblemError, ValidationError

PROBLEM_MEDIA_TYPE = "application/problem+json"

_logger = logging.getLogger(__name__)


def problem_response(
    request: Request, error: ProblemError | type[ProblemError]
) -> JSONResponse:
    """Build the RFC 7807 response for ``error`` and log its id. [FR-10]

    Citations: SPEC.md#L162-L168; 02-architecture/SAD.md#L276
    """
    correlation_id = request.state.correlation_id
    body = {
        "type": error.type,
        "title": error.title,
        "status": error.status,
        "detail": error.detail,
        "instance": request.url.path,
        "correlation_id": correlation_id,
    }
    _logger.warning("status=%s correlation_id=%s", error.status, correlation_id)
    return JSONResponse(
        body,
        status_code=error.status,
        headers={**(error.headers or {}), CORRELATION_HEADER: correlation_id},
        media_type=PROBLEM_MEDIA_TYPE,
    )


async def _handle_problem(request: Request, exc: ProblemError) -> JSONResponse:
    return problem_response(request, exc)


async def _handle_validation(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return problem_response(request, ValidationError)


async def _handle_http(request: Request, exc: HTTPException) -> JSONResponse:
    return problem_response(request, FrameworkError(exc.status_code, exc.headers))


async def _handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
    # The exception text goes only to the redacting log. This handler runs
    # outside CorrelationIdMiddleware, so the message must carry the id itself.
    _logger.error(
        "unhandled error correlation_id=%s",
        request.state.correlation_id,
        exc_info=exc,
    )
    return problem_response(request, ProblemError)


def register_handlers(app: FastAPI) -> None:
    """Install the problem+json exception handlers. [FR-01] [FR-10]

    Citations: SPEC.md#L162-L168; 02-architecture/SAD.md#L112;
    02-architecture/SAD.md#L276
    """
    app.exception_handler(ProblemError)(_handle_problem)
    app.exception_handler(RequestValidationError)(_handle_validation)
    app.exception_handler(HTTPException)(_handle_http)
    app.exception_handler(Exception)(_handle_unexpected)

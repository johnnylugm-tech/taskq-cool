"""Map errors to problem+json. [FR-01]

Citations: 01-requirements/SRS.md#L114-L116; 02-architecture/SAD.md#L107
"""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from taskq_api.errors import ProblemError, ValidationError


def _problem(
    request: Request, error: ProblemError | type[ProblemError]
) -> JSONResponse:
    body = {
        "type": error.type,
        "title": error.title,
        "status": error.status,
        "detail": error.detail,
        "instance": request.url.path,
    }
    return JSONResponse(
        body,
        status_code=error.status,
        headers=error.headers,
        media_type="application/problem+json",
    )


async def _handle_problem(request: Request, exc: ProblemError) -> JSONResponse:
    return _problem(request, exc)


async def _handle_validation(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return _problem(request, ValidationError)


def register_handlers(app: FastAPI) -> None:
    """Install the problem+json exception handlers. [FR-01]

    Citations: 02-architecture/SAD.md#L107; 02-architecture/SAD.md#L262
    """
    app.exception_handler(ProblemError)(_handle_problem)
    app.exception_handler(RequestValidationError)(_handle_validation)

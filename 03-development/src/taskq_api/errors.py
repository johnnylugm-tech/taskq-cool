"""Domain errors with their problem+json metadata. [FR-01]

Citations: 01-requirements/SRS.md#L114-L116; 02-architecture/SAD.md#L249-L258
"""

# pragma: no error-handling - declarations or pure logic, no I/O to recover

import math
from collections.abc import Mapping
from http import HTTPStatus


class ProblemError(Exception):
    """Base class; ``detail`` is a fixed safe string per class. [FR-01]

    Citations: 02-architecture/SAD.md#L262
    """

    status = 500
    type = "/errors/internal"
    title = "Internal Server Error"
    detail = "An internal error occurred."
    headers: dict[str, str] | None = None


class FrameworkError(ProblemError):
    """A status raised by the web framework itself, such as 405. [FR-10]

    Citations: SPEC.md#L162-L168
    """

    def __init__(self, status: int, headers: Mapping[str, str] | None) -> None:
        """Describe ``status`` by its standard phrase, keeping ``headers``. [FR-10]

        Citations: SPEC.md#L162-L168
        """
        super().__init__()
        self.status = status
        self.title = HTTPStatus(status).phrase
        self.detail = f"{self.title}."
        self.type = (
            NotFoundError.type if status == HTTPStatus.NOT_FOUND else "about:blank"
        )
        self.headers = dict(headers or {})


class ValidationError(ProblemError):
    """Invalid input. [FR-01]

    Citations: 01-requirements/SRS.md#L114
    """

    status = 422
    type = "/errors/validation"
    title = "Validation Failed"
    detail = "The request is invalid."


class UnauthenticatedError(ProblemError):
    """No accepted credentials. [FR-01]

    Citations: 02-architecture/SAD.md#L252
    """

    status = 401
    type = "/errors/unauthenticated"
    title = "Unauthenticated"
    detail = "Authentication is required."


class ForbiddenError(ProblemError):
    """The key's scope is insufficient; says nothing of the resource. [FR-04]

    Citations: SPEC.md#L111-L112; 02-architecture/SAD.md#L249-L258
    """

    status = 403
    type = "/errors/forbidden"
    title = "Forbidden"
    detail = "The API key does not permit this operation."


class NotFoundError(ProblemError):
    """Unknown task. [FR-01]

    Citations: 01-requirements/SRS.md#L116
    """

    status = 404
    type = "/errors/not-found"
    title = "Not Found"
    detail = "The resource does not exist."


class ConflictError(ProblemError):
    """Duplicate task name or a run already active. [FR-01] [FR-02]

    Citations: 01-requirements/SRS.md#L115; 02-architecture/SAD.md#L226
    """

    status = 409
    type = "/errors/conflict"
    title = "Conflict"
    detail = "The request conflicts with an existing resource."


class RateLimitedError(ProblemError):
    """The key's token bucket is empty. [FR-05]

    Citations: SPEC.md#L118; 02-architecture/SAD.md#L256
    """

    status = 429
    type = "/errors/rate-limited"
    title = "Too Many Requests"
    detail = "The request rate limit was exceeded."

    def __init__(self, retry_after: float) -> None:
        """Advertise the wait in whole seconds, rounded up. [FR-05]

        Citations: SPEC.md#L118
        """
        super().__init__()
        self.headers = {"Retry-After": str(math.ceil(retry_after))}


class NotReadyError(ProblemError):
    """A required dependency is unavailable. [FR-05]

    Citations: SPEC.md#L119; 02-architecture/SAD.md#L249-L258
    """

    status = 503
    type = "/errors/not-ready"
    title = "Service Unavailable"
    detail = "The service is temporarily unavailable."


class DatabaseUnavailableError(NotReadyError):
    """The readiness database check failed. [FR-09]

    Citations: SPEC.md#L157; SPEC.md#L366
    """

    detail = "The database is unavailable."


class MigrationPendingError(NotReadyError):
    """The readiness migration check failed. [FR-09]

    Citations: SPEC.md#L160; SPEC.md#L367
    """

    detail = "The database migration is not at head."

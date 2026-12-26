"""Domain errors with their problem+json metadata. [FR-01]

Citations: 01-requirements/SRS.md#L114-L116; 02-architecture/SAD.md#L249-L258
"""


class ProblemError(Exception):
    """Base class; ``detail`` is a fixed safe string per class. [FR-01]

    Citations: 02-architecture/SAD.md#L262
    """

    status = 500
    type = "/errors/internal"
    title = "Internal Server Error"
    detail = "An internal error occurred."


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

"""Log handler with secret redaction. [FR-02] [NFR-04]

Citations: SPEC.md#L209-L211; 02-architecture/SAD.md#L104
"""

import logging
from contextvars import ContextVar

from taskq_api.models.redaction import redact

_FORMAT = "%(asctime)s %(levelname)s %(name)s [%(correlation_id)s] %(message)s"

# Set per request by the api middleware; "-" outside a request. [FR-10]
correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="-")


class _RedactingFilter(logging.Filter):
    """Rewrite a record so no later handler sees a secret."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if record.exc_info:
            message += "\n" + logging.Formatter().formatException(record.exc_info)
        record.msg = redact(message)
        record.args = record.exc_info = record.exc_text = None
        record.correlation_id = correlation_id_var.get()
        return True


def configure() -> None:
    """Install one redacting handler on the ``taskq_api`` logger. [FR-02]

    Calling it again adds nothing.

    Citations: SPEC.md#L209-L211; 02-architecture/SAD.md#L104
    """
    logger = logging.getLogger("taskq_api")
    if logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(_FORMAT))
    handler.addFilter(_RedactingFilter())
    logger.addHandler(handler)

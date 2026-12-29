"""Log handler with secret redaction. [FR-02] [NFR-04]

Citations: SPEC.md#L209-L211; 02-architecture/SAD.md#L110
"""

# pragma: no error-handling - in-process formatting and handler setup only

import json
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


class _JsonFormatter(logging.Formatter):
    """One JSON object per record; the message is already redacted."""

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "time": self.formatTime(record),
                "level": record.levelname,
                "logger": record.name,
                "correlation_id": correlation_id_var.get(),
                "message": record.getMessage(),
            }
        )


def configure(level: str = "INFO", log_format: str = "json") -> None:
    """Keep one redacting handler on the ``taskq_api`` logger. [FR-02]

    Calling it again adds nothing and applies the new level and format.

    Citations: SPEC.md#L209-L211; SPEC.md#L299-L300; 02-architecture/SAD.md#L110
    """
    logger = logging.getLogger("taskq_api")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(_RedactingFilter())
        logger.addHandler(handler)
    formatter = (
        logging.Formatter(_FORMAT) if log_format == "text" else _JsonFormatter()
    )
    logger.handlers[0].setFormatter(formatter)
    logger.setLevel(level)

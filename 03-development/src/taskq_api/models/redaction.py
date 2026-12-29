"""Pure line redaction of secrets. [FR-02] [NFR-04]

Citations: SPEC.md#L206-L211; 02-architecture/SAD.md#L139
"""

# pragma: no error-handling - declarations or pure logic, no I/O to recover

import re

REDACTED = "[REDACTED]"
_SECRET = re.compile(
    r"sk-[A-Za-z0-9_-]{8,}|token=\S+|Bearer\s+\S+"
    r"|postgres(ql)?://\S+|postgres(ql)?\+\w+://"
)


def redact(text: str) -> str:
    """Replace every line holding a secret with ``[REDACTED]``. [FR-02]

    Citations: SPEC.md#L209-L210; 02-architecture/SAD.md#L139
    """
    return "\n".join(
        REDACTED if _SECRET.search(line) else line for line in text.split("\n")
    )

"""Pure input rules. [FR-01]

Citations: 01-requirements/SRS.md#L114; 01-requirements/SRS.md#L501
"""

# pragma: no error-handling - declarations or pure logic, no I/O to recover

MAX_TEXT_LENGTH = 1000
FORBIDDEN_COMMAND_CHARS = frozenset(";|&$><`")


def validate_text(value: str) -> str:
    """Require storable, non-blank text of at most 1000 characters. [FR-01]

    Citations: 01-requirements/SRS.md#L114
    """
    if not value.strip():
        raise ValueError("must not be empty")
    if len(value) > MAX_TEXT_LENGTH:
        raise ValueError("is too long")
    if "\0" in value:
        raise ValueError("contains a NUL character")
    value.encode()  # a lone surrogate raises UnicodeEncodeError, a ValueError
    return value


def validate_command(value: str) -> str:
    """Apply the text rules and reject injection characters. [FR-01]

    Citations: 01-requirements/SRS.md#L501
    """
    validate_text(value)
    if FORBIDDEN_COMMAND_CHARS.intersection(value):
        raise ValueError("contains a forbidden character")
    return value

"""API key creation, verification and scope rules. [FR-03] [FR-04]

Citations: SPEC.md#L101-L113; 02-architecture/SAD.md#L126
"""

# pragma: no error-handling - database errors surface at RequestSession.transaction

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timezone

from taskq_api.errors import ForbiddenError, UnauthenticatedError
from taskq_api.models.domain import ApiKey, Scope
from taskq_api.repository.session import UnitOfWork

KEY_BYTES = 32
SCOPE_NAMES = tuple(scope.value for scope in Scope)
_SCOPE_RANK = {Scope.READ: 1, Scope.WRITE: 2, Scope.ADMIN: 3}


def _sha256_hex(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


def create_key(uow: UnitOfWork, scope: Scope | str) -> str:
    """Store a new key's digest and return the plaintext, once. [FR-03]

    Citations: SPEC.md#L104-L105
    """
    plaintext = secrets.token_urlsafe(KEY_BYTES)
    uow.keys.add(
        ApiKey(
            id=str(uuid.uuid4()),
            key_hash=_sha256_hex(plaintext),
            scope=Scope(scope),
            created_at=datetime.now(timezone.utc),
        )
    )
    return plaintext


def authenticate(uow: UnitOfWork, presented: str | None) -> ApiKey:
    """Return the known, unrevoked key for ``presented``, else raise. [FR-03]

    Citations: SPEC.md#L103-L106; 02-architecture/SAD.md#L266
    """
    if presented is None:
        raise UnauthenticatedError
    digest = _sha256_hex(presented)
    key = uow.keys.find_by_hash(digest)
    if (
        key is None
        or not hmac.compare_digest(key.key_hash, digest)
        or key.revoked_at is not None
    ):
        raise UnauthenticatedError
    return key


def require_scope(held: Scope, required: Scope) -> None:
    """Raise unless ``held`` includes ``required``. [FR-04]

    Citations: SPEC.md#L110-L111
    """
    if _SCOPE_RANK[held] < _SCOPE_RANK[required]:
        raise ForbiddenError

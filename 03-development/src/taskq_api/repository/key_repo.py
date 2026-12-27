"""API key lookup and insert. [FR-03]

Citations: SPEC.md#L101-L107; 02-architecture/SAD.md#L125
"""

# pragma: no error-handling - database errors surface at RequestSession.transaction

from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from taskq_api.models.domain import ApiKey, Scope
from taskq_api.repository.orm import ApiKeyRow


def _to_api_key(row: ApiKeyRow) -> ApiKey:
    """Convert a stored row to the domain type. [FR-03]

    Citations: 02-architecture/SAD.md#L125
    """
    return ApiKey(
        id=row.id,
        key_hash=row.key_hash,
        scope=Scope(row.scope),
        created_at=row.created_at,
        revoked_at=row.revoked_at,
    )


class KeyRepository:
    """``api_keys`` access bound to one session. [FR-03]

    Citations: 02-architecture/SAD.md#L125
    """

    def __init__(self, session: Session) -> None:
        """Bind to the unit of work's session. [FR-03]

        Citations: 02-architecture/SAD.md#L154
        """
        self._session = session

    def add(self, key: ApiKey) -> None:
        """Insert one key record. [FR-03]

        Citations: SPEC.md#L104-L105
        """
        self._session.add(ApiKeyRow(**asdict(key)))

    def find_by_hash(self, key_hash: str) -> ApiKey | None:
        """Fetch the key with this digest, revoked or not. [FR-03]

        Citations: SPEC.md#L104; 02-architecture/SAD.md#L189
        """
        statement = select(ApiKeyRow).where(ApiKeyRow.key_hash == key_hash)
        row = self._session.scalar(statement)
        return None if row is None else _to_api_key(row)

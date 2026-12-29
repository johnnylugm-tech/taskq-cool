"""Token bucket rows. [FR-05]

Citations: SPEC.md#L119; 02-architecture/SAD.md#L137; 02-architecture/SAD.md#L216
"""

# pragma: no error-handling - database errors surface at RequestSession.transaction

from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from taskq_api.repository.orm import RateBucketRow


class RateRepository:
    """``rate_buckets`` access bound to one session. [FR-05]

    Citations: SPEC.md#L119; 02-architecture/SAD.md#L137
    """

    def __init__(self, session: Session) -> None:
        """Bind to the unit of work's session. [FR-05]

        Citations: 02-architecture/SAD.md#L166
        """
        self._session = session

    def lock(self, key_id: str, burst: int, now: datetime) -> tuple[float, datetime]:
        """Lock the key's bucket and return ``(tokens, updated_at)``. [FR-05]

        One upsert creates a full bucket or rewrites the existing row in place,
        so the lock is held before the token count is read.

        Citations: SPEC.md#L119; 02-architecture/SAD.md#L216
        """
        name = self._session.get_bind().dialect.name
        insert = postgresql.insert if name == "postgresql" else sqlite.insert
        statement = (
            insert(RateBucketRow)
            .values(key_id=key_id, tokens=burst, updated_at=now, rejected_count=0)
            .on_conflict_do_update(
                index_elements=[RateBucketRow.key_id], set_={"key_id": key_id}
            )
            .returning(RateBucketRow.tokens, RateBucketRow.updated_at)
        )
        tokens, updated_at = self._session.execute(statement).one()
        # SQLite drops the zone; every stored instant is UTC.
        return tokens, updated_at.replace(tzinfo=updated_at.tzinfo or timezone.utc)

    def save(
        self, key_id: str, tokens: float, updated_at: datetime, rejected: bool
    ) -> None:
        """Store the new level of a locked bucket. [FR-05]

        Citations: SPEC.md#L119; 02-architecture/SAD.md#L217
        """
        statement = update(RateBucketRow).where(RateBucketRow.key_id == key_id)
        self._session.execute(
            statement.values(
                tokens=tokens,
                updated_at=updated_at,
                rejected_count=RateBucketRow.rejected_count + int(rejected),
            )
        )

    def rejected_total(self) -> int:
        """Sum the rejected requests of all keys. [FR-09]

        Citations: SPEC.md#L158
        """
        total = func.coalesce(func.sum(RateBucketRow.rejected_count), 0)
        return self._session.execute(select(total)).scalar_one()

"""Timezone helpers.

SQLite returns naive datetimes even for ``DateTime(timezone=True)`` columns,
while PostgreSQL returns aware ones. All persistence and comparison code goes
through these helpers so behaviour is identical on both backends.
"""

from __future__ import annotations

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def ensure_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def iso(value: datetime | None) -> str | None:
    aware = ensure_utc(value)
    return aware.isoformat() if aware else None


_EPOCH = datetime.min.replace(tzinfo=UTC)


def sort_key(value: datetime | None) -> datetime:
    """Ordering key that tolerates naive and aware datetimes in one list.

    Sorting ORM rows after a flush mixes datetimes produced in Python (aware)
    with ones reloaded from SQLite (naive); comparing them raises ``TypeError``.
    """
    return ensure_utc(value) or _EPOCH

"""Time helpers.

All timestamps are stored as naive UTC datetimes so behaviour is identical on
SQLite (which has no timezone support) and Postgres.
"""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)

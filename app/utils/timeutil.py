from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from app.config import get_settings


def display_zone() -> ZoneInfo:
    return ZoneInfo(get_settings().display_timezone)


def utc_now() -> datetime:
    return datetime.now(UTC)


def local_now() -> datetime:
    return datetime.now(display_zone())


def local_today() -> date:
    return local_now().date()


def local_to_utc(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=display_zone()).astimezone(UTC)


def to_local(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(display_zone())

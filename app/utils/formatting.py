"""Display formatting shared by templates and CSV exports. Never emits None/NaN/null."""

from datetime import date, datetime
from decimal import Decimal

from app.calculations.rates import format_percent
from app.utils.timeutil import to_local


def hours(minutes: int | None, empty: str = "—") -> str:
    if minutes is None:
        return empty
    return f"{Decimal(minutes) / Decimal(60):.2f}"


def hours_plain(minutes: int | None) -> str:
    """Hours for form inputs and CSV: 8, 7.5, 0.25."""
    if minutes is None:
        return ""
    value = (Decimal(minutes) / Decimal(60)).quantize(Decimal("0.01")).normalize()
    return f"{value:f}"


def bp_pct(value: int | None, empty: str = "Not applicable") -> str:
    if value is None:
        return empty
    return format_percent(Decimal(value) / Decimal(100), empty)


def bp_plain(value: int | None) -> str:
    if value is None:
        return ""
    return f"{(Decimal(value) / Decimal(100)).normalize():f}"


def pct(value: Decimal | float | None, empty: str = "Not applicable") -> str:
    return format_percent(value, empty)


def fmt_date(value: date | None, empty: str = "—") -> str:
    if value is None:
        return empty
    return value.strftime("%d %b %Y")


def fmt_datetime(value: datetime | None, empty: str = "—") -> str:
    local = to_local(value)
    if local is None:
        return empty
    return local.strftime("%d %b %Y %H:%M")


def text(value: object, empty: str = "—") -> str:
    if value is None or value == "":
        return empty
    return str(value)

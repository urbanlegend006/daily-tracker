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


def number(value: object) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


ENUM_KEYS = {
    "status",
    "category",
    "severity",
    "priority",
    "review_status",
    "root_cause_status",
    "job_function",
    "execution_type",
    "health",
    "day_status",
    "entry_status",
    "work_status",
    "account_status",
    "project_role",
    "leave_type",
    "day_portion",
}


def audit_value(
    value: object,
    key: str | None = None,
    users: dict[int, str] | None = None,
    projects: dict[int, str] | None = None,
) -> object:
    """Render an audit value as a label/name/date instead of a raw id or enum code."""
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if key:
        if key == "project_id" and projects:
            try:
                numeric = int(str(value))
            except (TypeError, ValueError):
                numeric = None
            return projects.get(numeric, value) if numeric is not None else value
        if key in {
            "user_id",
            "author_id",
            "reviewer_id",
            "owner_id",
            "lead_id",
            "engineering_lead_id",
            "manager_id",
            "project_manager_id",
            "validation_lead_id",
            "created_by_id",
            "updated_by_id",
            "actor_id",
            "approved_by_id",
            "assigned_to_id",
            "requested_by_id",
        } and users:
            try:
                numeric = int(str(value))
            except (TypeError, ValueError):
                numeric = None
            return users.get(numeric, value) if numeric is not None else value
        if key.endswith("_date"):
            try:
                return fmt_date(date.fromisoformat(str(value)[:10]))
            except ValueError:
                pass
        if key.endswith("_at") or key.endswith("_time"):
            try:
                parsed = datetime.fromisoformat(str(value))
            except ValueError:
                parsed = None
            if parsed is not None:
                return fmt_datetime(parsed)
        if key in ENUM_KEYS and isinstance(value, str):
            return value.replace("_", " ").capitalize()
    return value

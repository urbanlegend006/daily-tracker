"""Display formatting shared by templates and CSV exports. Never emits None/NaN/null."""

from __future__ import annotations

import ast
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


_HEALTH_BP_RULES = {"H-R1", "H-A1"}
_HEALTH_PCT_RULES = {"H-A5", "H-R6", "H-A6"}
_HEALTH_BOOL_RULES = {"H-R2", "H-R4", "H-A2", "H-A4", "H-A8"}


def _try_fmt_iso_date(value: str) -> str | None:
    try:
        return fmt_date(date.fromisoformat(value))
    except ValueError:
        return None


def health_rule_value(value: object, empty: str = "—", rule_code: str | None = None) -> str:
    """Render a health-rule observed/threshold value with explicit units per rule code.

    When ``rule_code`` is provided, formats percentages without dividing values >= 100,
    converts schedule-lag basis points to percentage points, renders boolean flags as
    Yes/None, and formats ISO date strings. When omitted, falls back to legacy formatting.
    """
    if value is None or value == "":
        return empty
    if isinstance(value, bool):
        return ("Yes" if value else "None") if rule_code in _HEALTH_BOOL_RULES else str(value)
    if rule_code and isinstance(value, str):
        formatted_date = _try_fmt_iso_date(value)
        if formatted_date is not None:
            return formatted_date
    try:
        number = Decimal(str(value))
    except (ArithmeticError, ValueError):
        return str(value)
    if not number.is_finite():
        return str(value)
    if rule_code in _HEALTH_PCT_RULES:
        return format_percent(number, empty)
    if rule_code in _HEALTH_BP_RULES:
        return f"{format_percent(number / Decimal(100), empty).rstrip('%')} pts"
    if rule_code in _HEALTH_BOOL_RULES:
        return "Yes" if number > 0 else "None"
    if rule_code == "H-R5" and number >= 100:
        return format_percent(number / Decimal(100), empty)
    if rule_code is None and number >= 100:
        return format_percent(number / Decimal(100), empty)
    if number == number.to_integral_value():
        return str(int(number))
    return f"{number.normalize():f}"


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
    "failure_category",
    "job_function",
    "execution_type",
    "health",
    "calculated_health",
    "effective_health",
    "day_status",
    "entry_status",
    "work_status",
    "account_status",
    "project_role",
    "leave_type",
    "day_portion",
}

USER_ID_KEYS = {
    "user_id",
    "author_id",
    "reviewer_id",
    "reviewed_by_id",
    "locked_by_id",
    "unlocked_by_id",
    "owner_id",
    "action_owner_id",
    "review_owner_id",
    "requester_id",
    "recipient_user_id",
    "lead_id",
    "engineering_lead_id",
    "manager_id",
    "project_manager_id",
    "validation_lead_id",
    "created_by_id",
    "updated_by_id",
    "actor_id",
    "approved_by_id",
    "assigned_by_id",
    "assigned_to_id",
    "requested_by_id",
    "override_by_id",
    "confirmed_by_id",
    "resolved_by_id",
    "closed_by_id",
    "submitted_by_id",
}


def _format_sequence(value: object) -> str | None:
    if isinstance(value, list | tuple):
        return ", ".join(str(item) for item in value) if value else "-"
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            try:
                parsed = ast.literal_eval(stripped)
            except (SyntaxError, ValueError):
                return None
            if isinstance(parsed, list | tuple):
                return ", ".join(str(item) for item in parsed) if parsed else "-"
    return None


def audit_value(
    value: object,
    key: str | None = None,
    users: dict[int, str] | None = None,
    projects: dict[int, str] | None = None,
) -> object:
    """Render an audit value as a label/name/date instead of a raw id or enum code."""
    if value is None or value == "":
        return "-"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    sequence = _format_sequence(value)
    if sequence is not None:
        return sequence
    if key:
        if key == "project_id" and projects:
            try:
                numeric = int(str(value))
            except (TypeError, ValueError):
                numeric = None
            return projects.get(numeric, value) if numeric is not None else value
        if key in USER_ID_KEYS and users:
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
        if key.endswith("_min"):
            try:
                minutes = Decimal(str(value))
            except (ArithmeticError, ValueError):
                minutes = None
            if minutes is not None and minutes.is_finite():
                return f"{hours(int(minutes))} h"
        if key.endswith("_bp"):
            try:
                basis_points = Decimal(str(value))
            except (ArithmeticError, ValueError):
                basis_points = None
            if basis_points is not None and basis_points.is_finite():
                return format_percent(basis_points / Decimal(100))
        if key in ENUM_KEYS and isinstance(value, str):
            return value.replace("_", " ").capitalize()
    if value in ("", "-", "—"):
        return "-"
    return value

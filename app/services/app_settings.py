"""Configurable thresholds stored in app_settings, with documented defaults.

Every business threshold is read through `load()` so it is defined in exactly one place.
"""

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.domain.errors import DomainError
from app.models import AppSetting, User
from app.models.base import utc_now


@dataclass(frozen=True)
class SettingSpec:
    default: Any
    kind: str  # number, integer, boolean, time, list, status_list
    description: str
    minimum: float | None = None
    maximum: float | None = None
    label: str = ""
    unit: str = ""


SPECS: dict[str, SettingSpec] = {
    "standard_workday_hours": SettingSpec(
        8.0,
        "number",
        "Default daily capacity when a user has no custom override.",
        0.5,
        24,
        label="Default daily capacity",
        unit="h",
    ),
    "hour_increment_minutes": SettingSpec(
        15,
        "integer",
        "Time entries snap to multiples of this many minutes.",
        1,
        60,
        label="Time entry increment",
        unit="min",
    ),
    "max_daily_hours": SettingSpec(
        24.0,
        "number",
        "Maximum recorded work plus leave in a single calendar day.",
        1,
        24,
        label="Maximum daily hours",
        unit="h",
    ),
    "overtime_explanation_threshold_hours": SettingSpec(
        2.0,
        "number",
        "Overtime above this amount requires an explanation on submission.",
        0,
        24,
        label="Overtime explanation threshold",
        unit="h",
    ),
    "max_future_days": SettingSpec(
        1,
        "integer",
        "How far ahead users may date a daily entry.",
        0,
        30,
        label="Max future entry window",
        unit="days",
    ),
    "back_entry_window_days": SettingSpec(
        90,
        "integer",
        "How far before a user's account creation date entries may be back-dated.",
        0,
        3650,
        label="Back-entry window",
        unit="days",
    ),
    "productive_meeting": SettingSpec(
        True,
        "boolean",
        "Count meeting hours toward productive time.",
        label="Meetings",
    ),
    "productive_training": SettingSpec(
        False,
        "boolean",
        "Count training hours toward productive time.",
        label="Training",
    ),
    "productive_admin": SettingSpec(
        False,
        "boolean",
        "Count administrative hours toward productive time.",
        label="Administrative",
    ),
    "productive_support": SettingSpec(
        True,
        "boolean",
        "Count support hours toward productive time.",
        label="Support",
    ),
    "productive_other": SettingSpec(
        False,
        "boolean",
        "Count other non-project hours toward productive time.",
        label="Other",
    ),
    "require_followup_for_failures": SettingSpec(
        False,
        "boolean",
        "Require a linked follow-up before submitting failed tests.",
        label="Require follow-up for failed tests",
    ),
    "require_assignment_confirmation": SettingSpec(
        False,
        "boolean",
        "Warn when logging work on an unassigned active project and ask a reviewer to confirm it.",
        label="Require unassigned-project confirmation",
    ),
    "working_weekdays": SettingSpec(
        [0, 1, 2, 3, 4],
        "list",
        "Days counted when checking for missing daily entries.",
        label="Working weekdays",
    ),
    "health_amber_lag_pp": SettingSpec(
        5.0,
        "number",
        "Turn Amber when actual progress is more than this many percentage points behind plan.",
        0,
        100,
        label="Amber progress lag",
        unit="pp",
    ),
    "health_red_lag_pp": SettingSpec(
        15.0,
        "number",
        "Turn Red when actual progress is more than this many percentage points behind plan.",
        0,
        100,
        label="Red progress lag",
        unit="pp",
    ),
    "health_failure_rate_pct": SettingSpec(
        20.0,
        "number",
        "Turn Amber when the recent test failure rate exceeds this value "
        "(no Red threshold for failure rate alone).",
        0,
        100,
        label="Amber test failure rate",
        unit="%",
    ),
    "health_failure_window_days": SettingSpec(
        14,
        "integer",
        "Look-back window used to calculate the recent test failure rate.",
        1,
        365,
        label="Failure rate window",
        unit="days",
    ),
    "health_failure_min_executed": SettingSpec(
        20,
        "integer",
        "Minimum executed tests inside the failure window before the failure-rate rule applies.",
        0,
        None,
        label="Minimum executed tests",
        unit="tests",
    ),
    "health_effort_amber_overrun_pct": SettingSpec(
        10.0,
        "number",
        "Turn Amber when actual effort exceeds estimated effort to date by more than this percent.",
        0,
        1000,
        label="Amber effort overrun",
        unit="%",
    ),
    "health_effort_red_overrun_pct": SettingSpec(
        15.0,
        "number",
        "Turn Red when actual effort exceeds estimated effort to date by more than this percent.",
        0,
        1000,
        label="Red effort overrun",
        unit="%",
    ),
    "health_effort_variance_pct": SettingSpec(
        10.0,
        "number",
        "Legacy amber effort variance threshold (kept for compatibility).",
        0,
        1000,
        label="Legacy effort variance",
        unit="%",
    ),
    "health_forecast_red_grace_days": SettingSpec(
        14,
        "integer",
        "Turn Red when forecast completion slips past the planned end date by this many days.",
        0,
        365,
        label="Forecast slip grace period",
        unit="days",
    ),
    "risk_band_low_max": SettingSpec(
        4,
        "integer",
        "Scores from 1 up to this value are rated Low.",
        1,
        25,
        label="Low maximum score",
        unit="1–25",
    ),
    "risk_band_medium_max": SettingSpec(
        9,
        "integer",
        "Scores above Low up to this value are rated Medium.",
        1,
        25,
        label="Medium maximum score",
        unit="1–25",
    ),
    "risk_band_high_max": SettingSpec(
        14,
        "integer",
        "Scores above Medium up to this value are rated High. Higher scores are Critical.",
        1,
        25,
        label="High maximum score",
        unit="1–25",
    ),
    "manual_minutes_per_test_case": SettingSpec(
        15,
        "integer",
        "Estimated manual execution minutes per test case.",
        1,
        480,
        label="Manual minutes per test case",
        unit="min",
    ),
    "automated_minutes_per_test_case": SettingSpec(
        1,
        "integer",
        "Estimated automated execution overhead minutes per test case.",
        0,
        120,
        label="Automated minutes per test case",
        unit="min",
    ),
    "max_report_range_days": SettingSpec(
        366,
        "integer",
        "Maximum date range allowed for reports and CSV exports.",
        1,
        3660,
        label="Max report & export range",
        unit="days",
    ),
    "end_of_day_time": SettingSpec(
        "22:00",
        "time",
        "After this time, today counts as a missing entry in reminders "
        "(stored as 24-hour HH:MM; displayed in your browser's local time format).",
        label="Daily entry reminder cutoff",
    ),
    "reportable_entry_statuses": SettingSpec(
        ["submitted", "reviewed", "locked"],
        "status_list",
        "Included in totals, charts, and reports. Draft and returned entries are always excluded.",
        label="Reportable entry statuses",
    ),
}

REPORTABLE_STATUS_CHOICES: tuple[tuple[str, str], ...] = (
    ("submitted", "Submitted"),
    ("reviewed", "Reviewed"),
    ("locked", "Locked"),
)


SETTING_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Capacity and workweek",
        (
            "standard_workday_hours",
            "hour_increment_minutes",
            "max_daily_hours",
            "overtime_explanation_threshold_hours",
            "max_future_days",
            "back_entry_window_days",
            "working_weekdays",
        ),
    ),
    (
        "Daily entry reminders and workflow flags",
        (
            "end_of_day_time",
            "require_followup_for_failures",
            "require_assignment_confirmation",
        ),
    ),
    (
        "Productive non-project time",
        (
            "productive_meeting",
            "productive_training",
            "productive_admin",
            "productive_support",
            "productive_other",
        ),
    ),
    (
        "Project health rules",
        (
            "health_amber_lag_pp",
            "health_red_lag_pp",
            "health_failure_rate_pct",
            "health_failure_window_days",
            "health_failure_min_executed",
            "health_effort_amber_overrun_pct",
            "health_effort_red_overrun_pct",
            "health_forecast_red_grace_days",
        ),
    ),
    (
        "Risk matrix bands (5×5 score: 1–25)",
        (
            "risk_band_low_max",
            "risk_band_medium_max",
            "risk_band_high_max",
        ),
    ),
    (
        "Reporting and exports",
        (
            "reportable_entry_statuses",
            "max_report_range_days",
        ),
    ),
    (
        "Automation savings estimate",
        (
            "manual_minutes_per_test_case",
            "automated_minutes_per_test_case",
        ),
    ),
)

GROUP_DESCRIPTIONS: dict[str, str] = {
    "Capacity and workweek": "Workday length, allowed entry dates, and active workdays.",
    "Daily entry reminders and workflow flags": (
        "When missing-entry reminders fire and extra checks required on submission."
    ),
    "Productive non-project time": (
        "Choose which non-project hour categories count toward productive utilization."
    ),
    "Project health rules": (
        "Thresholds that determine Green, Amber, and Red project health ratings."
    ),
    "Risk matrix bands (5×5 score: 1–25)": (
        "Score = Probability (1–5) × Impact (1–5). Scores above High are rated Critical."
    ),
    "Reporting and exports": "Which entry statuses and date ranges reports and CSV exports allow.",
    "Automation savings estimate": (
        "Used to calculate estimated hours saved from automated runs "
        "(e.g. at 15 min manual vs 1 min automated, 100 runs save ~23.3 h)."
    ),
}


def grouped_specs() -> list[tuple[str, list[tuple[str, SettingSpec]]]]:
    """Settings grouped into task-oriented sections for the admin page."""
    return [
        (title, [(key, SPECS[key]) for key in keys if key in SPECS])
        for title, keys in SETTING_GROUPS
    ]


@dataclass(frozen=True)
class RuntimeSettings:
    values: dict[str, Any]

    def __getattr__(self, name: str) -> Any:
        try:
            return self.values[name]
        except KeyError as error:
            raise AttributeError(name) from error

    @property
    def increment_min(self) -> int:
        return int(self.values["hour_increment_minutes"])

    @property
    def productive_flags(self) -> dict[str, bool]:
        return {
            "meeting_productive": bool(self.values["productive_meeting"]),
            "training_productive": bool(self.values["productive_training"]),
            "admin_productive": bool(self.values["productive_admin"]),
            "support_productive": bool(self.values["productive_support"]),
            "other_productive": bool(self.values["productive_other"]),
        }


def defaults() -> dict[str, Any]:
    values = {key: spec.default for key, spec in SPECS.items()}
    values["standard_workday_hours"] = get_settings().standard_workday_hours
    return values


DEFAULT_REPORTABLE_STATUSES: tuple[str, ...] = ("submitted", "reviewed", "locked")


def load(session: Session) -> RuntimeSettings:
    cached = session.info.get("_app_settings")
    if isinstance(cached, RuntimeSettings):
        return cached
    values = defaults()
    for row in session.scalars(select(AppSetting)).all():
        if row.key in SPECS:
            values[row.key] = row.value
    result = RuntimeSettings(values)
    session.info["_app_settings"] = result
    return result


def reportable_statuses(session: Session) -> tuple[str, ...]:
    """Return configured reportable entry statuses from session-cached settings."""
    configured = getattr(load(session), "reportable_entry_statuses", None)
    values = configured or DEFAULT_REPORTABLE_STATUSES
    return tuple(str(value) for value in values)


def coerce(key: str, raw: str) -> Any:
    spec = SPECS.get(key)
    if spec is None:
        raise DomainError("unknown_setting", f"Unknown setting {key}.", field=key)
    raw = raw.strip()
    try:
        if spec.kind == "boolean":
            if raw.lower() not in {"true", "false", "1", "0", "on", "off", "yes", "no"}:
                raise ValueError
            return raw.lower() in {"true", "1", "on", "yes"}
        if spec.kind == "list":
            values = sorted({int(part) for part in raw.split(",") if part.strip()})
            if not values or any(not 0 <= value <= 6 for value in values):
                raise ValueError
            return values
        if spec.kind == "time":
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", raw):
                raise ValueError
            return raw
        if spec.kind == "status_list":
            allowed = {code for code, _label in REPORTABLE_STATUS_CHOICES}
            chosen = sorted({part.strip() for part in raw.split(",") if part.strip()})
            if not chosen or any(item not in allowed for item in chosen):
                raise ValueError
            return chosen
        value: float | int = int(raw) if spec.kind == "integer" else float(raw)
    except ValueError as error:
        raise DomainError(
            "invalid_setting", f"Enter a valid {spec.kind} value.", field=key
        ) from error
    if spec.minimum is not None and value < spec.minimum:
        raise DomainError("invalid_setting", f"Must be at least {spec.minimum}.", field=key)
    if spec.maximum is not None and value > spec.maximum:
        raise DomainError("invalid_setting", f"Must be at most {spec.maximum}.", field=key)
    return value


def validate_combination(values: dict[str, Any]) -> None:
    if values["health_amber_lag_pp"] >= values["health_red_lag_pp"]:
        raise DomainError(
            "invalid_setting",
            "The amber progress threshold must be lower than the red threshold.",
            field="health_amber_lag_pp",
        )
    if values["health_effort_amber_overrun_pct"] >= values["health_effort_red_overrun_pct"]:
        raise DomainError(
            "invalid_setting",
            "The amber effort overrun threshold must be lower than the red threshold.",
            field="health_effort_amber_overrun_pct",
        )
    if not (
        values["risk_band_low_max"] < values["risk_band_medium_max"] < values["risk_band_high_max"]
    ):
        raise DomainError(
            "invalid_setting",
            "Risk bands must increase: Low < Medium < High.",
            field="risk_band_low_max",
        )


def update(session: Session, actor: User, key: str, raw: str) -> tuple[Any, Any]:
    """Validate and persist one setting; returns (previous, new) for auditing."""
    new_value = coerce(key, raw)
    current = load(session).values
    previous = current[key]
    validate_combination({**current, key: new_value})
    row = session.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key, value=new_value, description=SPECS[key].description)
        session.add(row)
    row.value = new_value
    row.updated_at = utc_now()
    row.updated_by_id = actor.id
    session.flush()
    session.info.pop("_app_settings", None)
    return previous, new_value

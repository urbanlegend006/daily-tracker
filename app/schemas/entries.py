from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.domain.choices import AUTOMATION_JOB_FUNCTIONS
from app.domain.errors import DomainError, FieldError

WorkStatus = Literal["not_started", "in_progress", "completed", "blocked", "on_hold", "cancelled"]
DayStatus = Literal["completed_as_planned", "partially_completed", "blocked", "on_leave"]
Severity = Literal["low", "medium", "high", "critical"]

COUNT_FIELDS = (
    "planned",
    "designed",
    "reviewed",
    "automation_candidates",
    "automated",
    "executed",
    "passed",
    "failed",
    "blocked",
    "skipped",
    "not_run",
    "defects_raised",
    "defects_retested",
    "defects_closed",
    "scripts_created",
    "scripts_updated",
    "scripts_executed",
)


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        return None
    return value.strip() if isinstance(value, str) else value


class MetricInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    testing_category_id: int = Field(gt=0)
    execution_type: Literal["manual", "automated", "mixed"] = "manual"
    test_suite: str | None = Field(default=None, max_length=120)
    module: str | None = Field(default=None, max_length=120)
    feature: str | None = Field(default=None, max_length=120)
    component: str | None = Field(default=None, max_length=120)
    planned: int = Field(default=0, ge=0, le=1_000_000)
    designed: int = Field(default=0, ge=0, le=1_000_000)
    reviewed: int = Field(default=0, ge=0, le=1_000_000)
    automation_candidates: int = Field(default=0, ge=0, le=1_000_000)
    automated: int = Field(default=0, ge=0, le=1_000_000)
    executed: int = Field(default=0, ge=0, le=1_000_000)
    passed: int = Field(default=0, ge=0, le=1_000_000)
    failed: int = Field(default=0, ge=0, le=1_000_000)
    blocked: int = Field(default=0, ge=0, le=1_000_000)
    skipped: int = Field(default=0, ge=0, le=1_000_000)
    not_run: int = Field(default=0, ge=0, le=1_000_000)
    defects_raised: int = Field(default=0, ge=0, le=1_000_000)
    defects_retested: int = Field(default=0, ge=0, le=1_000_000)
    defects_closed: int = Field(default=0, ge=0, le=1_000_000)
    scripts_created: int = Field(default=0, ge=0, le=1_000_000)
    scripts_updated: int = Field(default=0, ge=0, le=1_000_000)
    scripts_executed: int = Field(default=0, ge=0, le=1_000_000)
    notes: str | None = Field(default=None, max_length=4000)
    variance_explanation: str | None = Field(default=None, max_length=1000)

    _clean = field_validator(
        "test_suite",
        "module",
        "feature",
        "component",
        "notes",
        "variance_explanation",
        mode="before",
    )(_blank_to_none)

    @model_validator(mode="after")
    def outcomes_fit_execution(self) -> "MetricInput":
        if max(self.passed, self.failed, self.blocked, self.skipped) > self.executed:
            raise ValueError(
                "Passed, failed, blocked and skipped cannot individually exceed executed."
            )
        if self.passed + self.failed + self.blocked + self.skipped > self.executed:
            raise ValueError("Passed + failed + blocked + skipped cannot exceed executed.")
        return self


class WorkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    project_id: int = Field(gt=0)
    phase_id: int | None = None
    workstream: str | None = Field(default=None, max_length=120)
    module: str | None = Field(default=None, max_length=120)
    feature_component: str | None = Field(default=None, max_length=120)
    activity_type_id: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    hours: Decimal = Field(default=Decimal(0), ge=0, le=24)
    work_completed: str | None = Field(default=None, max_length=4000)
    work_pending: str | None = Field(default=None, max_length=4000)
    next_planned_activity: str | None = Field(default=None, max_length=4000)
    progress_made: str | None = Field(default=None, max_length=4000)
    work_item_progress_pct: Decimal | None = Field(default=None, ge=0, le=100)
    status: WorkStatus = "in_progress"
    has_blocker: bool = False
    has_risk: bool = False
    has_dependency: bool = False
    blocker_title: str | None = Field(default=None, max_length=200)
    blocker_severity: Severity = "medium"
    risk_title: str | None = Field(default=None, max_length=200)
    risk_impact: int = Field(default=3, ge=1, le=5)
    dependency_title: str | None = Field(default=None, max_length=500)
    dependency_required_by: date | None = None
    comments: str | None = Field(default=None, max_length=4000)
    metrics: list[MetricInput] = Field(default_factory=list)

    _clean = field_validator(
        "workstream",
        "module",
        "feature_component",
        "description",
        "work_completed",
        "work_pending",
        "next_planned_activity",
        "progress_made",
        "blocker_title",
        "risk_title",
        "dependency_title",
        "comments",
        "title",
        mode="before",
    )(_blank_to_none)

    @field_validator("phase_id", mode="before")
    @classmethod
    def _empty_phase(cls, value: Any) -> Any:
        return None if value in ("", None, 0, "0") else value

    @field_validator("dependency_required_by", mode="before")
    @classmethod
    def _empty_dep_date(cls, value: Any) -> Any:
        return None if value in ("", None) else value

    @field_validator("work_item_progress_pct", mode="before")
    @classmethod
    def _empty_progress(cls, value: Any) -> Any:
        return None if value in ("", None) else value


class DailyEntryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    work_date: date
    job_function: str = Field(min_length=1, max_length=100)
    standard_capacity_hours: Decimal = Field(ge=0, le=24)
    leave_hours: Decimal = Field(default=Decimal(0), ge=0, le=24)
    holiday_hours: Decimal = Field(default=Decimal(0), ge=0, le=24)
    training_hours: Decimal = Field(default=Decimal(0), ge=0, le=24)
    meeting_hours: Decimal = Field(default=Decimal(0), ge=0, le=24)
    admin_hours: Decimal = Field(default=Decimal(0), ge=0, le=24)
    support_hours: Decimal = Field(default=Decimal(0), ge=0, le=24)
    other_hours: Decimal = Field(default=Decimal(0), ge=0, le=24)
    day_status: DayStatus = "completed_as_planned"
    general_notes: str | None = Field(default=None, max_length=8000)
    overtime_explanation: str | None = Field(default=None, max_length=1000)
    version: int | None = None
    works: list[WorkInput] = Field(default_factory=list)

    @field_validator("job_function", mode="before")
    @classmethod
    def _automation_role(cls, value: Any, info: ValidationInfo) -> Any:
        text = str(value or "").strip()
        allowed = (info.context or {}).get("job_functions") or AUTOMATION_JOB_FUNCTIONS
        if text not in allowed:
            raise ValueError("Choose an automation role from the configured job functions.")
        return text

    _clean = field_validator("general_notes", "overtime_explanation", mode="before")(_blank_to_none)

    @model_validator(mode="after")
    def leave_within_capacity(self) -> "DailyEntryInput":
        if self.leave_hours + self.holiday_hours > self.standard_capacity_hours:
            raise ValueError("Leave and holiday hours cannot exceed standard capacity.")
        return self

    def hour_values(self) -> list[tuple[str, Decimal]]:
        values = [
            ("standard_capacity_hours", self.standard_capacity_hours),
            ("leave_hours", self.leave_hours),
            ("holiday_hours", self.holiday_hours),
            ("training_hours", self.training_hours),
            ("meeting_hours", self.meeting_hours),
            ("admin_hours", self.admin_hours),
            ("support_hours", self.support_hours),
            ("other_hours", self.other_hours),
        ]
        values.extend(
            (f"works[{index}].hours", work.hours) for index, work in enumerate(self.works)
        )
        return values


def _location(loc: tuple[int | str, ...]) -> str:
    parts: list[str] = []
    for item in loc:
        if isinstance(item, int):
            parts[-1] = f"{parts[-1]}[{item}]" if parts else f"[{item}]"
        else:
            parts.append(item)
    return ".".join(parts)


FIELD_LABELS = {
    "project_id": "Project",
    "activity_type_id": "Activity type",
    "title": "Activity title",
    "testing_category_id": "Testing category",
    "work_date": "Work date",
    "standard_capacity_hours": "Capacity",
    "leave_hours": "Leave hours",
    "holiday_hours": "Holiday hours",
    "training_hours": "Training hours",
    "meeting_hours": "Meetings hours",
    "admin_hours": "Administrative hours",
    "support_hours": "Support hours",
    "other_hours": "Other non-project hours",
    "hours": "Hours",
    "job_function": "Role or job function",
    "display_name": "Full name",
    "email": "Email",
    "role_code": "Role",
    "code": "Code",
    "label": "Label",
    "sort_order": "Order",
    "name": "Name",
    "start_date": "Start date",
    "planned_end_date": "Planned end date",
    "standard_daily_hours": "Standard daily hours",
    "reason": "Reason",
    "affected_tests": "Affected tests",
    "target_review_date": "Target review date",
    "failure_summary": "Follow-up summary",
    "failure_category": "Category",
    "review_owner_id": "Owner",
    "priority": "Priority",
    "description": "Description",
    "value": "Override value",
    "health": "Health",
    "target_date": "Target date",
    "identified_date": "Identified date",
    "closed_date": "Closed date",
    "probability": "Probability",
    "impact": "Impact",
}


def validation_details(error: ValidationError) -> list[FieldError]:
    details = []
    for item in error.errors():
        loc = tuple(part for part in item["loc"] if part not in ("body",))
        field_name = _location(loc) if loc else None
        message = str(item["msg"]).removeprefix("Value error, ")
        leaf = loc[-1] if loc else None
        label = FIELD_LABELS.get(leaf) if isinstance(leaf, str) else None
        if item["type"] in {"date_from_datetime_parsing", "date_parsing"}:
            message = f"{label}: enter a valid date." if label else "Enter a valid date."
        elif item["type"] in {"url_parsing", "url_scheme", "url_type"}:
            message = f"{label}: enter a valid URL." if label else "Enter a valid URL."
        elif item["type"] == "string_pattern_mismatch":
            message = (
                f"{label}: use only letters, numbers, dots, dashes or underscores."
                if label
                else "Use only letters, numbers, dots, dashes or underscores."
            )
        elif label and item["type"] in {
            "missing",
            "string_too_short",
            "string_type",
            "int_parsing",
            "int_type",
            "greater_than",
        }:
            message = f"{label} is required."
        elif label and item["type"] in {"literal_error", "enum"}:
            message = f"Choose a valid {label.lower()}."
        elif label and item["type"] == "greater_than_equal":
            message = f"{label} must be at least {item.get('ctx', {}).get('ge')}."
        elif label and item["type"] == "less_than_equal":
            message = f"{label} must be at most {item.get('ctx', {}).get('le')}."
        elif label:
            message = f"{label}: {message}"
        details.append(FieldError("validation_error", message, field_name))
    return details


def parse_entry(
    data: dict[str, Any], job_functions: list[str] | tuple[str, ...] | None = None
) -> DailyEntryInput:
    context = {"job_functions": list(job_functions)} if job_functions else None
    try:
        return DailyEntryInput.model_validate(data, context=context)
    except ValidationError as error:
        raise DomainError.many(validation_details(error)) from error

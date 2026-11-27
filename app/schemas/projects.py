from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Priority = Literal["low", "medium", "high", "critical"]


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    business_unit: str | None = Field(default=None, max_length=120)
    customer: str | None = Field(default=None, max_length=200)
    project_manager_id: int | None = None
    validation_lead_id: int | None = None
    engineering_lead_id: int | None = None
    start_date: date
    planned_end_date: date
    actual_end_date: date | None = None
    current_phase: str | None = Field(default=None, max_length=120)
    status: Literal["proposed", "onboarding", "active", "on_hold", "completed", "cancelled"] = (
        "onboarding"
    )
    priority: Priority = "medium"
    planned_effort_hours: Decimal = Field(default=Decimal(0), ge=0, le=1_000_000)
    planned_capacity_hours: Decimal = Field(default=Decimal(0), ge=0, le=1_000_000)
    planned_team_size: int = Field(default=0, ge=0, le=10_000)
    planned_test_cases: int = Field(default=0, ge=0)
    planned_ui_test_cases: int = Field(default=0, ge=0)
    planned_api_test_cases: int = Field(default=0, ge=0)
    planned_integration_test_cases: int = Field(default=0, ge=0)
    planned_automation_candidates: int = Field(default=0, ge=0)
    initial_scope: str | None = Field(default=None, max_length=8000)
    success_criteria: str | None = Field(default=None, max_length=8000)
    reporting_frequency: Literal["daily", "weekly", "biweekly", "monthly"] = "weekly"
    baseline_completion_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    version: int | None = None

    @model_validator(mode="after")
    def check_dates(self) -> "ProjectInput":
        if self.planned_end_date < self.start_date:
            raise ValueError("Planned end date must be on or after the start date.")
        if self.actual_end_date is not None and self.actual_end_date < self.start_date:
            raise ValueError("Actual end date must be on or after the start date.")
        return self


class AssignmentInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    user_id: int = Field(gt=0)
    project_role: Literal[
        "engineer",
        "automation_engineer",
        "validation_lead",
        "project_lead",
        "manager",
        "reviewer",
        "other",
    ] = "engineer"
    allocation_pct: Decimal = Field(default=Decimal(100), ge=0, le=100)
    planned_allocation_hours: Decimal | None = Field(default=None, ge=0)
    start_date: date
    end_date: date | None = None
    is_active: bool = True
    notes: str | None = Field(default=None, max_length=1000)
    version: int | None = None

    @model_validator(mode="after")
    def check_dates(self) -> "AssignmentInput":
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("Assignment end date must be on or after the start date.")
        return self


class PhaseInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    sequence: int = Field(ge=1, le=1000)
    planned_start_date: date | None = None
    planned_end_date: date | None = None
    actual_start_date: date | None = None
    actual_end_date: date | None = None
    progress_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    status: Literal["not_started", "in_progress", "completed", "on_hold", "cancelled"] = (
        "not_started"
    )
    version: int | None = None

    @model_validator(mode="after")
    def check_dates(self) -> "PhaseInput":
        for start, end in (
            (self.planned_start_date, self.planned_end_date),
            (self.actual_start_date, self.actual_end_date),
        ):
            if start and end and end < start:
                raise ValueError("Phase end dates must be on or after start dates.")
        return self


class MilestoneInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    phase_id: int | None = None
    planned_start_date: date | None = None
    planned_completion_date: date
    actual_completion_date: date | None = None
    weight_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    progress_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    status: Literal[
        "not_started", "in_progress", "completed", "delayed", "blocked", "on_hold", "cancelled"
    ] = "not_started"
    owner_id: int | None = None
    priority: Priority = "medium"
    depends_on_ids: list[int] = Field(default_factory=list)
    comments: str | None = Field(default=None, max_length=8000)
    version: int | None = None

    @model_validator(mode="after")
    def check(self) -> "MilestoneInput":
        if self.planned_start_date and self.planned_completion_date < self.planned_start_date:
            raise ValueError("Planned completion must be on or after the planned start.")
        if self.status == "completed":
            if self.actual_completion_date is None:
                raise ValueError("A completed milestone needs an actual completion date.")
            self.progress_pct = Decimal(100)
        return self


class DeliverableInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    milestone_id: int | None = None
    owner_id: int | None = None
    planned_date: date
    actual_date: date | None = None
    status: Literal[
        "not_started", "in_progress", "delivered", "accepted", "rejected", "cancelled"
    ] = "not_started"
    completion_pct: Decimal = Field(default=Decimal(0), ge=0, le=100)
    acceptance_criteria: str | None = Field(default=None, max_length=8000)
    acceptance_status: Literal["pending", "accepted", "rejected", "not_applicable"] = "pending"
    comments: str | None = Field(default=None, max_length=8000)
    version: int | None = None

    @model_validator(mode="after")
    def check(self) -> "DeliverableInput":
        if self.acceptance_status == "accepted" and self.status not in {"delivered", "accepted"}:
            raise ValueError("Only delivered deliverables can be accepted.")
        return self

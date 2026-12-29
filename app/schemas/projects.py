from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
    status: Literal["active", "archived"] = "active"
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

    @field_validator(
        "planned_effort_hours",
        "planned_capacity_hours",
        "planned_test_cases",
        "planned_automation_candidates",
        mode="before",
    )
    @classmethod
    def _blank_to_zero(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return 0
        return value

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
    project_role: Literal["engineer", "lead", "manager"] = "engineer"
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


class DeliverableInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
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

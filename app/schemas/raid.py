from datetime import date, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Priority = Literal["low", "medium", "high", "critical"]


class RiskInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    project_id: int = Field(gt=0)
    daily_entry_id: int | None = None
    work_entry_id: int | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    category: Literal[
        "schedule",
        "resource",
        "technical",
        "environment",
        "requirement",
        "quality",
        "vendor_external",
        "other",
    ] = "other"
    probability: int = Field(ge=1, le=5)
    impact: int = Field(ge=1, le=5)
    mitigation_plan: str | None = Field(default=None, max_length=8000)
    contingency_plan: str | None = Field(default=None, max_length=8000)
    owner_id: int | None = None
    target_date: date | None = None
    status: Literal["open", "monitoring", "mitigated", "occurred", "closed"] = "open"
    identified_date: date
    closed_date: date | None = None
    version: int | None = None

    @model_validator(mode="after")
    def check(self) -> "RiskInput":
        if self.target_date and self.target_date < self.identified_date:
            raise ValueError("Target date cannot be before the identified date.")
        if self.closed_date and self.closed_date < self.identified_date:
            raise ValueError("Closed date cannot be before the identified date.")
        return self


class BlockerInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    project_id: int = Field(gt=0)
    daily_entry_id: int | None = None
    work_entry_id: int | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    severity: Priority = "medium"
    owner_id: int | None = None
    identified_date: date
    target_resolution_date: date | None = None
    actual_resolution_date: date | None = None
    status: Literal["open", "in_progress", "resolved", "closed"] = "open"
    resolution: str | None = Field(default=None, max_length=8000)
    version: int | None = None

    @model_validator(mode="after")
    def check(self) -> "BlockerInput":
        if self.target_resolution_date and self.target_resolution_date < self.identified_date:
            raise ValueError("Target resolution date cannot be before the identified date.")
        if self.status in {"resolved", "closed"} and not self.resolution:
            raise ValueError("Describe the resolution when resolving a blocker.")
        return self


class DependencyInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    project_id: int = Field(gt=0)
    daily_entry_id: int | None = None
    work_entry_id: int | None = None
    dependency_type: Literal[
        "environment", "data", "team", "vendor", "approval", "build_release", "other"
    ] = "other"
    is_external: bool = False
    owner_id: int | None = None
    owner_text: str | None = Field(default=None, max_length=200)
    description: str = Field(min_length=1, max_length=8000)
    required_by_date: date
    status: Literal["open", "in_progress", "met", "late", "cancelled"] = "open"
    impact_if_delayed: str | None = Field(default=None, max_length=8000)
    comments: str | None = Field(default=None, max_length=8000)
    version: int | None = None

    @model_validator(mode="after")
    def check(self) -> "DependencyInput":
        if self.owner_id is None and not self.owner_text:
            raise ValueError("Give an internal owner or name the external owner.")
        return self


class ActionInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    project_id: int = Field(gt=0)
    daily_entry_id: int | None = None
    work_entry_id: int | None = None
    link: str | None = None  # "risk:3", "blocker:5", "followup:2", "dependency:4"
    description: str = Field(min_length=1, max_length=1000)
    owner_id: int = Field(gt=0)
    assigned_date: date
    due_date: date
    priority: Priority = "medium"
    status: Literal["open", "in_progress", "done", "cancelled"] = "open"
    completion_date: date | None = None
    closure_evidence: str | None = Field(default=None, max_length=1000)
    comments: str | None = Field(default=None, max_length=8000)
    version: int | None = None

    @model_validator(mode="after")
    def check(self) -> "ActionInput":
        if self.due_date < self.assigned_date:
            raise ValueError("Due date cannot be before the assigned date.")
        if self.status == "done" and self.completion_date is None:
            raise ValueError("A completed action needs a completion date.")
        return self


class FollowUpInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    metric_id: int | None = None
    project_id: int | None = None
    daily_entry_id: int | None = None
    work_entry_id: int | None = None
    failure_summary: str = Field(min_length=10, max_length=1000)
    affected_tests: int = Field(default=0, ge=0, le=100_000)
    failure_category: Literal[
        "product_defect_suspected",
        "script_failure",
        "test_data",
        "environment",
        "requirement_gap",
        "configuration",
        "unknown",
    ]
    root_cause_status: Literal[
        "not_started",
        "under_investigation",
        "product_defect",
        "test_script_defect",
        "test_data_issue",
        "environment_issue",
        "requirement_issue",
        "configuration_issue",
        "expected_behavior",
        "other",
        "confirmed",
        "resolved",
    ] = "not_started"
    review_status: Literal[
        "open",
        "review",
        "in_progress",
        "closed",
    ] = "open"
    review_owner_id: int = Field(gt=0)
    action_owner_id: int | None = None
    target_review_date: date
    target_review_time: time | None = None
    priority: Priority = "medium"
    resolution: str | None = Field(default=None, max_length=8000)
    reference_link: str | None = Field(default=None, max_length=500)
    comments: str | None = Field(default=None, max_length=8000)
    version: int | None = None

    @model_validator(mode="after")
    def check(self) -> "FollowUpInput":
        if not self.project_id and not self.work_entry_id:
            raise ValueError("Choose a project or project work entry.")
        if self.review_status == "closed" and not self.resolution:
            raise ValueError("Record the resolution before closing a follow-up.")
        if self.reference_link and not self.reference_link.lower().startswith(
            ("http://", "https://", "\\\\", "file:")
        ):
            raise ValueError("Reference link must be an http(s) URL or a network path.")
        return self

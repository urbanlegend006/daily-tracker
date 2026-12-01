"""Pydantic response schemas for the JSON API (/api/v1)."""

from datetime import date, datetime, time
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PageOut(BaseModel, Generic[T]):
    items: list[T]
    page: int
    page_size: int
    total: int


class RoleOut(Out):
    id: int
    code: str
    name: str


class UserOut(Out):
    id: int
    username: str
    display_name: str
    job_title: str | None
    is_active: bool
    standard_daily_hours_min: int | None
    roles: list[RoleOut]


class TeamOut(Out):
    id: int
    code: str
    name: str
    lead_user_id: int | None
    manager_user_id: int | None
    is_active: bool


class GrantOut(BaseModel):
    permission: str
    scope: str


class RoleDetailOut(RoleOut):
    grants: list[GrantOut]


class ProjectOut(Out):
    id: int
    code: str
    name: str
    description: str | None
    business_unit: str | None
    customer: str | None
    project_manager_id: int | None
    validation_lead_id: int | None
    engineering_lead_id: int | None
    start_date: date
    planned_end_date: date
    actual_end_date: date | None
    current_phase: str | None
    status: str
    current_health: str
    priority: str
    planned_effort_min: int
    planned_capacity_min: int
    planned_team_size: int
    planned_test_cases: int
    planned_ui_test_cases: int
    planned_api_test_cases: int
    planned_integration_test_cases: int
    planned_automation_candidates: int
    baseline_completion_bp: int
    reporting_frequency: str
    archived_at: datetime | None
    version: int


class AssignmentOut(Out):
    id: int
    project_id: int
    user_id: int
    project_role: str
    allocation_bp: int
    planned_allocation_min: int | None
    start_date: date
    end_date: date | None
    is_active: bool
    notes: str | None
    version: int


class PhaseOut(Out):
    id: int
    project_id: int
    name: str
    sequence: int
    planned_start_date: date | None
    planned_end_date: date | None
    actual_start_date: date | None
    actual_end_date: date | None
    progress_bp: int
    status: str
    version: int


class MilestoneOut(Out):
    id: int
    project_id: int
    phase_id: int | None
    name: str
    planned_start_date: date | None
    planned_completion_date: date
    actual_completion_date: date | None
    weight_bp: int
    progress_bp: int
    status: str
    owner_id: int | None
    priority: str
    version: int


class DeliverableOut(Out):
    id: int
    project_id: int
    milestone_id: int | None
    name: str
    owner_id: int | None
    planned_date: date
    actual_date: date | None
    status: str
    completion_bp: int
    acceptance_status: str
    version: int


class MetricOut(Out):
    id: int
    testing_category_id: int
    execution_type: str
    test_suite: str | None
    module: str | None
    feature: str | None
    component: str | None
    planned: int
    designed: int
    reviewed: int
    automation_candidates: int
    automated: int
    executed: int
    passed: int
    failed: int
    blocked: int
    skipped: int
    not_run: int
    defects_raised: int
    defects_retested: int
    defects_closed: int
    scripts_created: int
    scripts_updated: int
    scripts_executed: int
    notes: str | None
    variance_explanation: str | None
    rates: dict[str, float | None] = {}


class WorkOut(Out):
    id: int
    project_id: int
    phase_id: int | None
    activity_type_id: int
    title: str
    description: str | None
    hours_min: int
    status: str
    workstream: str | None
    module: str | None
    feature_component: str | None
    work_completed: str | None
    work_pending: str | None
    next_planned_activity: str | None
    progress_made: str | None
    work_item_progress_bp: int | None
    has_blocker: bool
    has_risk: bool
    has_dependency: bool
    assignment_warning: bool
    comments: str | None
    metrics: list[MetricOut]


class EntryOut(Out):
    id: int
    user_id: int
    team_id: int
    work_date: date
    job_function: str
    status: str
    day_status: str
    standard_capacity_min: int
    leave_min: int
    holiday_min: int
    training_min: int
    meeting_min: int
    admin_min: int
    support_min: int
    other_non_project_min: int
    calc_project_min: int
    calc_non_project_min: int
    calc_total_recorded_min: int
    calc_available_min: int
    calc_productive_min: int
    calc_overtime_min: int
    calc_unaccounted_min: int
    capacity_utilization_pct: float | None = None
    project_allocation_utilization_pct: float | None = None
    general_notes: str | None
    overtime_explanation: str | None
    submitted_at: datetime | None
    reviewed_at: datetime | None
    reviewed_by_id: int | None
    review_comments: str | None
    version: int
    works: list[WorkOut] = []


class FollowUpOut(Out):
    id: int
    project_id: int
    daily_entry_id: int | None
    work_entry_id: int | None
    metric_id: int | None
    failure_summary: str
    affected_tests: int
    failure_category: str
    root_cause_status: str
    review_status: str
    review_owner_id: int
    action_owner_id: int | None
    target_review_date: date
    target_review_time: time
    due_at: datetime
    completed_at: datetime | None
    priority: str
    resolution: str | None
    is_overdue: bool = False
    version: int


class SnapshotOut(Out):
    id: int
    project_id: int
    snapshot_date: date
    planned_bp: int | None
    calculated_bp: int | None
    approved_bp: int | None
    test_design_bp: int | None
    test_execution_bp: int | None
    automation_bp: int | None
    defect_resolution_bp: int | None
    actual_effort_min: int
    planned_effort_to_date_min: int | None
    effort_remaining_min: int | None
    schedule_variance_bp: int | None
    effort_variance_min: int | None
    forecast_completion_date: date | None
    is_override: bool
    override_reason: str | None
    rule_version: str


class HealthOut(Out):
    id: int
    project_id: int
    as_of_date: date
    calculated_health: str
    effective_health: str
    is_override: bool
    override_reason: str | None
    override_expires_on: date | None
    trigger_source: str
    rule_version: str
    rules: list[dict[str, object]] = []


class RaidOut(Out):
    id: int
    project_id: int
    status: str
    owner_id: int | None
    title: str | None = None
    description: str | None = None
    severity: str | None = None
    priority: str | None = None
    risk_score: int | None = None
    due: date | None = None
    is_overdue: bool = False
    version: int


class AuditOut(Out):
    id: int
    occurred_at: datetime
    actor_user_id: int | None
    actor_name: str | None = None
    actor_role: str | None = None
    entity_type: str
    entity_id: int | None
    action: str
    changed_fields: dict[str, object] | None
    previous_values: dict[str, object] | None
    new_values: dict[str, object] | None
    reason: str | None
    correlation_id: str


class TransitionIn(BaseModel):
    action: str
    comment: str | None = None
    version: int | None = None
    confirmed_work_ids: list[int] = []


class SettingIn(BaseModel):
    value: str


class OverrideIn(BaseModel):
    value_pct: float | None = None
    health: str | None = None
    reason: str
    until: date


class SnapshotIn(BaseModel):
    snapshot_date: date | None = None
    manual_values_pct: dict[str, float] = {}
    accomplishments: str | None = None
    work_pending: str | None = None
    next_steps: str | None = None

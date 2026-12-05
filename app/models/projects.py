from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin, VersionMixin

PRIORITY_CHECK = "priority IN ('low','medium','high','critical')"


class Project(TimestampMixin, VersionMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("planned_end_date >= start_date", name="project_dates"),
        CheckConstraint(
            "actual_end_date IS NULL OR actual_end_date >= start_date", name="project_actual_end"
        ),
        CheckConstraint(
            "status IN ('pending','active','archived')",
            name="project_status",
        ),
        CheckConstraint(
            "current_health IN ('not_assessed','green','amber','red','on_hold','completed')",
            name="project_health",
        ),
        CheckConstraint(PRIORITY_CHECK, name="project_priority"),
        CheckConstraint(
            "reporting_frequency IN ('daily','weekly','biweekly','monthly')",
            name="project_reporting_frequency",
        ),
        CheckConstraint(
            "planned_effort_min >= 0 AND planned_capacity_min >= 0 AND planned_team_size >= 0 "
            "AND planned_test_cases >= 0 AND planned_ui_test_cases >= 0 "
            "AND planned_api_test_cases >= 0 AND planned_integration_test_cases >= 0 "
            "AND planned_automation_candidates >= 0",
            name="project_plan_nonnegative",
        ),
        CheckConstraint("baseline_completion_bp BETWEEN 0 AND 10000", name="project_baseline"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    business_unit: Mapped[str | None] = mapped_column(String(120))
    customer: Mapped[str | None] = mapped_column(String(200))
    project_manager_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    validation_lead_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    engineering_lead_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    planned_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    actual_end_date: Mapped[date | None] = mapped_column(Date)
    current_phase: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False, index=True)
    on_hold: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    on_hold_reason: Mapped[str | None] = mapped_column(Text)
    current_health: Mapped[str] = mapped_column(
        String(32), default="not_assessed", nullable=False, index=True
    )
    priority: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    planned_effort_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    planned_capacity_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    planned_team_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    planned_test_cases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    planned_ui_test_cases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    planned_api_test_cases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    planned_integration_test_cases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    planned_automation_candidates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    baseline_completion_bp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    initial_scope: Mapped[str | None] = mapped_column(Text)
    success_criteria: Mapped[str | None] = mapped_column(Text)
    reporting_frequency: Mapped[str] = mapped_column(String(16), default="weekly", nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    assignments: Mapped[list["ProjectAssignment"]] = relationship(back_populates="project")
    phases: Mapped[list["ProjectPhase"]] = relationship(
        back_populates="project", order_by="ProjectPhase.sequence"
    )


class ProjectStatusHistory(Base):
    __tablename__ = "project_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500))
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProjectAssignment(TimestampMixin, VersionMixin, Base):
    __tablename__ = "project_assignments"
    __table_args__ = (
        CheckConstraint("allocation_bp BETWEEN 0 AND 10000", name="allocation_range"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="assignment_dates"),
        CheckConstraint(
            "planned_allocation_min IS NULL OR planned_allocation_min >= 0",
            name="assignment_planned_hours",
        ),
        Index("ix_assign_user_dates", "user_id", "start_date", "end_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    project_role: Mapped[str] = mapped_column(String(32), default="engineer", nullable=False)
    allocation_bp: Mapped[int] = mapped_column(Integer, default=10000, nullable=False)
    planned_allocation_min: Mapped[int | None] = mapped_column(Integer)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    notes: Mapped[str | None] = mapped_column(String(1000))
    project: Mapped[Project] = relationship(back_populates="assignments")


class ProjectPhase(TimestampMixin, VersionMixin, Base):
    __tablename__ = "project_phases"
    __table_args__ = (
        UniqueConstraint("project_id", "sequence", name="uq_phase_sequence"),
        CheckConstraint("progress_bp BETWEEN 0 AND 10000", name="phase_progress"),
        CheckConstraint(
            "planned_end_date IS NULL OR planned_start_date IS NULL "
            "OR planned_end_date >= planned_start_date",
            name="phase_planned_dates",
        ),
        CheckConstraint(
            "actual_end_date IS NULL OR actual_start_date IS NULL "
            "OR actual_end_date >= actual_start_date",
            name="phase_actual_dates",
        ),
        CheckConstraint(
            "status IN ('not_started','in_progress','completed','on_hold','cancelled')",
            name="phase_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    planned_start_date: Mapped[date | None] = mapped_column(Date)
    planned_end_date: Mapped[date | None] = mapped_column(Date)
    actual_start_date: Mapped[date | None] = mapped_column(Date)
    actual_end_date: Mapped[date | None] = mapped_column(Date)
    progress_bp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="not_started", nullable=False)
    project: Mapped[Project] = relationship(back_populates="phases")


milestone_dependencies = Table(
    "milestone_dependencies",
    Base.metadata,
    Column(
        "milestone_id",
        ForeignKey("project_milestones.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "depends_on_milestone_id",
        ForeignKey("project_milestones.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    CheckConstraint(
        "milestone_id <> depends_on_milestone_id", name="milestone_dependency_not_self"
    ),
)


class ProjectMilestone(TimestampMixin, VersionMixin, Base):
    __tablename__ = "project_milestones"
    __table_args__ = (
        CheckConstraint("weight_bp BETWEEN 0 AND 10000", name="milestone_weight"),
        CheckConstraint("progress_bp BETWEEN 0 AND 10000", name="milestone_progress"),
        CheckConstraint(
            "status IN ('not_started','in_progress','completed','delayed','blocked','on_hold',"
            "'cancelled')",
            name="milestone_status",
        ),
        CheckConstraint(PRIORITY_CHECK, name="milestone_priority"),
        CheckConstraint(
            "planned_start_date IS NULL OR planned_completion_date >= planned_start_date",
            name="milestone_dates",
        ),
        Index("ix_milestone_overdue", "project_id", "planned_completion_date", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    phase_id: Mapped[int | None] = mapped_column(ForeignKey("project_phases.id"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    planned_start_date: Mapped[date | None] = mapped_column(Date)
    planned_completion_date: Mapped[date] = mapped_column(Date, nullable=False)
    actual_completion_date: Mapped[date | None] = mapped_column(Date)
    weight_bp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    progress_bp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="not_started", nullable=False, index=True
    )
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    priority: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    comments: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    depends_on: Mapped[list["ProjectMilestone"]] = relationship(
        secondary=milestone_dependencies,
        primaryjoin=lambda: ProjectMilestone.id == milestone_dependencies.c.milestone_id,
        secondaryjoin=lambda: (
            ProjectMilestone.id == milestone_dependencies.c.depends_on_milestone_id
        ),
    )


class ProjectDeliverable(TimestampMixin, VersionMixin, Base):
    __tablename__ = "project_deliverables"
    __table_args__ = (
        CheckConstraint("completion_bp BETWEEN 0 AND 10000", name="deliverable_completion"),
        CheckConstraint(
            "status IN ('not_started','in_progress','delivered','accepted','rejected','cancelled')",
            name="deliverable_status",
        ),
        CheckConstraint(
            "acceptance_status IN ('pending','accepted','rejected','not_applicable')",
            name="deliverable_acceptance_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    milestone_id: Mapped[int | None] = mapped_column(ForeignKey("project_milestones.id"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    planned_date: Mapped[date] = mapped_column(Date, nullable=False)
    actual_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(32), default="not_started", nullable=False)
    completion_bp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    acceptance_criteria: Mapped[str | None] = mapped_column(Text)
    acceptance_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    comments: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProjectProgressConfiguration(TimestampMixin, VersionMixin, Base):
    """Progress method and dimension weights; the row with project_id NULL is the default."""

    __tablename__ = "project_progress_configurations"
    __table_args__ = (CheckConstraint("method IN ('weighted_dimensions')", name="progress_method"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), unique=True
    )
    method: Mapped[str] = mapped_column(String(32), default="weighted_dimensions", nullable=False)
    weights: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    rule_version: Mapped[str] = mapped_column(String(32), default="progress-v1", nullable=False)
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class ProjectProgressSnapshot(TimestampMixin, Base):
    __tablename__ = "project_progress_snapshots"
    __table_args__ = (
        CheckConstraint(
            "is_override = 0 OR (override_reason IS NOT NULL "
            "AND length(trim(override_reason)) >= 10 AND override_value_bp IS NOT NULL)",
            name="snapshot_override_reason",
        ),
        Index("ix_snapshot_project_date", "project_id", "snapshot_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    planned_bp: Mapped[int | None] = mapped_column(Integer)
    calculated_bp: Mapped[int | None] = mapped_column(Integer)
    approved_bp: Mapped[int | None] = mapped_column(Integer)
    phase_progress_bp: Mapped[int | None] = mapped_column(Integer)
    milestone_progress_bp: Mapped[int | None] = mapped_column(Integer)
    test_planning_bp: Mapped[int | None] = mapped_column(Integer)
    test_design_bp: Mapped[int | None] = mapped_column(Integer)
    test_execution_bp: Mapped[int | None] = mapped_column(Integer)
    automation_bp: Mapped[int | None] = mapped_column(Integer)
    defect_resolution_bp: Mapped[int | None] = mapped_column(Integer)
    manual_dimension_values: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    planned_effort_to_date_min: Mapped[int | None] = mapped_column(Integer)
    actual_effort_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    effort_remaining_min: Mapped[int | None] = mapped_column(Integer)
    schedule_variance_bp: Mapped[int | None] = mapped_column(Integer)
    effort_variance_min: Mapped[int | None] = mapped_column(Integer)
    forecast_completion_date: Mapped[date | None] = mapped_column(Date)
    accomplishments: Mapped[str | None] = mapped_column(Text)
    work_pending: Mapped[str | None] = mapped_column(Text)
    next_steps: Mapped[str | None] = mapped_column(Text)
    rule_version: Mapped[str] = mapped_column(String(32), default="progress-v1", nullable=False)
    is_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    override_value_bp: Mapped[int | None] = mapped_column(Integer)
    override_reason: Mapped[str | None] = mapped_column(String(1000))
    override_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    overridden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    override_review_date: Mapped[date | None] = mapped_column(Date)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class ProjectHealthHistory(TimestampMixin, Base):
    __tablename__ = "project_health_history"
    __table_args__ = (
        CheckConstraint(
            "is_override = 0 OR (override_reason IS NOT NULL "
            "AND length(trim(override_reason)) >= 10 AND override_health IS NOT NULL)",
            name="health_override_reason",
        ),
        CheckConstraint(
            "trigger_source IN ('snapshot','manual','override')", name="health_trigger_source"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    calculated_health: Mapped[str] = mapped_column(String(32), nullable=False)
    effective_health: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    triggered_rules: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    thresholds_used: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    rule_version: Mapped[str] = mapped_column(String(32), default="health-v1", nullable=False)
    trigger_source: Mapped[str] = mapped_column(String(16), default="manual", nullable=False)
    is_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    override_health: Mapped[str | None] = mapped_column(String(32))
    override_reason: Mapped[str | None] = mapped_column(String(1000))
    override_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    override_expires_on: Mapped[date | None] = mapped_column(Date)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class ProjectRequest(TimestampMixin, VersionMixin, Base):
    __tablename__ = "project_requests"
    __table_args__ = (
        CheckConstraint("request_type IN ('create','archive')", name="project_request_type"),
        CheckConstraint("status IN ('pending','approved')", name="project_request_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    request_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    requester_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    target_version: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)

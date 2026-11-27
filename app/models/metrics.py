from datetime import date, datetime, time
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin, VersionMixin

if TYPE_CHECKING:
    from app.models.daily import DailyEntry, ProjectWorkEntry
    from app.models.identity import User
    from app.models.lookups import TestingCategory
    from app.models.projects import Project

COUNT_COLUMNS = (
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

ROOT_CAUSE_STATUSES = (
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
)

REVIEW_STATUSES = (
    "not_required",
    "pending_engineer_review",
    "pending_validation_lead_review",
    "pending_project_team_review",
    "under_investigation",
    "action_identified",
    "resolved",
    "closed",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({','.join(repr(value) for value in values)})"


class TestMetricEntry(TimestampMixin, VersionMixin, Base):
    __tablename__ = "test_metric_entries"
    __test__ = False  # not a pytest test class
    __table_args__ = (
        CheckConstraint(
            " AND ".join(f"{column} >= 0" for column in COUNT_COLUMNS),
            name="metric_nonnegative",
        ),
        CheckConstraint(
            "passed + failed + blocked + skipped <= executed", name="metric_outcomes_le_executed"
        ),
        CheckConstraint(
            "execution_type IN ('manual','automated','mixed')", name="metric_execution_type"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    work_entry_id: Mapped[int] = mapped_column(
        ForeignKey("project_work_entries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    testing_category_id: Mapped[int] = mapped_column(
        ForeignKey("testing_categories.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    execution_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    test_suite: Mapped[str | None] = mapped_column(String(120))
    module: Mapped[str | None] = mapped_column(String(120))
    feature: Mapped[str | None] = mapped_column(String(120))
    component: Mapped[str | None] = mapped_column(String(120))
    planned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    designed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reviewed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    automation_candidates: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    automated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    executed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    passed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    blocked: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    not_run: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    defects_raised: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    defects_retested: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    defects_closed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    scripts_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    scripts_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    scripts_executed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    variance_explanation: Mapped[str | None] = mapped_column(String(1000))
    notes: Mapped[str | None] = mapped_column(Text)
    work_entry: Mapped["ProjectWorkEntry"] = relationship(back_populates="metrics")
    testing_category: Mapped["TestingCategory"] = relationship()
    followups: Mapped[list["FailureFollowUp"]] = relationship(back_populates="metric")


class FailureFollowUp(TimestampMixin, VersionMixin, Base):
    __tablename__ = "failure_follow_ups"
    __table_args__ = (
        CheckConstraint("affected_tests >= 1", name="followup_affected_tests"),
        CheckConstraint(_in("review_status", REVIEW_STATUSES), name="followup_review_status"),
        CheckConstraint(
            _in("root_cause_status", ROOT_CAUSE_STATUSES), name="followup_root_cause_status"
        ),
        CheckConstraint("priority IN ('low','medium','high','critical')", name="followup_priority"),
        CheckConstraint(
            "review_status NOT IN ('resolved','closed') OR resolution IS NOT NULL",
            name="followup_resolution_required",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    daily_entry_id: Mapped[int] = mapped_column(
        ForeignKey("daily_entries.id"), nullable=False, index=True
    )
    work_entry_id: Mapped[int] = mapped_column(
        ForeignKey("project_work_entries.id"), nullable=False
    )
    metric_id: Mapped[int | None] = mapped_column(ForeignKey("test_metric_entries.id"))
    failure_summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    affected_tests: Mapped[int] = mapped_column(Integer, nullable=False)
    failure_category: Mapped[str] = mapped_column(String(80), nullable=False)
    root_cause_status: Mapped[str] = mapped_column(
        String(32), default="not_started", nullable=False
    )
    review_status: Mapped[str] = mapped_column(
        String(40), default="pending_validation_lead_review", nullable=False, index=True
    )
    review_owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action_owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    target_review_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_review_time: Mapped[time] = mapped_column(Time, default=time(22, 0), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    priority: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    resolution: Mapped[str | None] = mapped_column(Text)
    reference_link: Mapped[str | None] = mapped_column(String(500))
    comments: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metric: Mapped[TestMetricEntry | None] = relationship(back_populates="followups")
    project: Mapped["Project"] = relationship()
    daily_entry: Mapped["DailyEntry"] = relationship()
    work_entry: Mapped["ProjectWorkEntry"] = relationship()
    review_owner: Mapped["User"] = relationship(foreign_keys=[review_owner_id])
    action_owner: Mapped["User | None"] = relationship(foreign_keys=[action_owner_id])

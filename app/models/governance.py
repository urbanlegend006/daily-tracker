from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin, VersionMixin

if TYPE_CHECKING:
    from app.models.identity import User
    from app.models.projects import Project

SEVERITY_CHECK = "severity IN ('low','medium','high','critical')"
PRIORITY_CHECK = "priority IN ('low','medium','high','critical')"


class Risk(TimestampMixin, VersionMixin, Base):
    __tablename__ = "risks"
    __table_args__ = (
        CheckConstraint(
            "probability BETWEEN 1 AND 5 AND impact BETWEEN 1 AND 5", name="risk_scale"
        ),
        CheckConstraint("risk_score = probability * impact", name="risk_score_formula"),
        CheckConstraint(SEVERITY_CHECK, name="risk_severity"),
        CheckConstraint(
            "status IN ('open','monitoring','mitigated','occurred','closed')", name="risk_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    daily_entry_id: Mapped[int | None] = mapped_column(ForeignKey("daily_entries.id"))
    work_entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_work_entries.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default="other", nullable=False)
    probability: Mapped[int] = mapped_column(Integer, nullable=False)
    impact: Mapped[int] = mapped_column(Integer, nullable=False)
    risk_score: Mapped[int] = mapped_column(Integer, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    mitigation_plan: Mapped[str | None] = mapped_column(Text)
    contingency_plan: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    target_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False, index=True)
    identified_date: Mapped[date] = mapped_column(Date, nullable=False)
    closed_date: Mapped[date | None] = mapped_column(Date)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project: Mapped["Project"] = relationship()
    owner: Mapped["User | None"] = relationship(foreign_keys=[owner_id])


class Blocker(TimestampMixin, VersionMixin, Base):
    __tablename__ = "blockers"
    __table_args__ = (
        CheckConstraint(SEVERITY_CHECK, name="blocker_severity"),
        CheckConstraint(
            "status IN ('open','in_progress','resolved','closed')", name="blocker_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    daily_entry_id: Mapped[int | None] = mapped_column(ForeignKey("daily_entries.id"))
    work_entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_work_entries.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    identified_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_resolution_date: Mapped[date | None] = mapped_column(Date)
    actual_resolution_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False, index=True)
    resolution: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project: Mapped["Project"] = relationship()
    owner: Mapped["User | None"] = relationship(foreign_keys=[owner_id])


class Dependency(TimestampMixin, VersionMixin, Base):
    __tablename__ = "dependencies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open','in_progress','met','late','cancelled')", name="dependency_status"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    daily_entry_id: Mapped[int | None] = mapped_column(ForeignKey("daily_entries.id"))
    work_entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_work_entries.id", ondelete="SET NULL")
    )
    dependency_type: Mapped[str] = mapped_column(String(80), nullable=False)
    is_external: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    owner_text: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    required_by_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False, index=True)
    impact_if_delayed: Mapped[str | None] = mapped_column(Text)
    comments: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project: Mapped["Project"] = relationship()
    owner: Mapped["User | None"] = relationship(foreign_keys=[owner_id])


class ActionItem(TimestampMixin, VersionMixin, Base):
    __tablename__ = "action_items"
    __table_args__ = (
        CheckConstraint(PRIORITY_CHECK, name="action_priority"),
        CheckConstraint(
            "status IN ('open','in_progress','done','cancelled')", name="action_status"
        ),
        CheckConstraint(
            "(risk_id IS NOT NULL) + (blocker_id IS NOT NULL) + (followup_id IS NOT NULL) "
            "+ (milestone_id IS NOT NULL) + (dependency_id IS NOT NULL) <= 1",
            name="action_single_link",
        ),
        CheckConstraint(
            "status <> 'done' OR completion_date IS NOT NULL", name="action_completion_date"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    daily_entry_id: Mapped[int | None] = mapped_column(ForeignKey("daily_entries.id"))
    work_entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_work_entries.id", ondelete="SET NULL")
    )
    risk_id: Mapped[int | None] = mapped_column(ForeignKey("risks.id"))
    blocker_id: Mapped[int | None] = mapped_column(ForeignKey("blockers.id"))
    followup_id: Mapped[int | None] = mapped_column(ForeignKey("failure_follow_ups.id"))
    milestone_id: Mapped[int | None] = mapped_column(ForeignKey("project_milestones.id"))
    dependency_id: Mapped[int | None] = mapped_column(ForeignKey("dependencies.id"))
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    assigned_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    priority: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False, index=True)
    completion_date: Mapped[date | None] = mapped_column(Date)
    closure_evidence: Mapped[str | None] = mapped_column(String(1000))
    comments: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project: Mapped["Project"] = relationship()
    owner: Mapped["User"] = relationship(foreign_keys=[owner_id])

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin, VersionMixin, utc_now

if TYPE_CHECKING:
    from app.models.identity import Team, User
    from app.models.lookups import ActivityType
    from app.models.metrics import TestMetricEntry
    from app.models.projects import Project, ProjectPhase


class DailyEntry(TimestampMixin, VersionMixin, Base):
    __tablename__ = "daily_entries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','submitted','reviewed','returned','locked')", name="entry_status"
        ),
        CheckConstraint(
            "day_status IN ('completed_as_planned','partially_completed','blocked','on_leave')",
            name="day_status",
        ),
        CheckConstraint(
            "reviewed_by_id IS NULL OR reviewed_by_id <> user_id", name="entry_no_self_review"
        ),
        CheckConstraint(
            "standard_capacity_min >= 0 AND leave_min >= 0 AND holiday_min >= 0 "
            "AND training_min >= 0 AND meeting_min >= 0 AND admin_min >= 0 "
            "AND support_min >= 0 AND other_non_project_min >= 0",
            name="entry_hours_nonnegative",
        ),
        CheckConstraint(
            "leave_min + holiday_min <= standard_capacity_min", name="entry_leave_le_capacity"
        ),
        Index(
            "uq_daily_user_date_active",
            "user_id",
            "work_date",
            unique=True,
            sqlite_where=text("archived_at IS NULL"),
        ).ddl_if(dialect="sqlite"),
        Index(
            "uq_daily_user_date_active_mysql",
            "user_id",
            "active_work_date",
            unique=True,
        ).ddl_if(dialect="mysql"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    team_id: Mapped[int] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    work_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    job_function: Mapped[str] = mapped_column(String(100), nullable=False)
    standard_capacity_min: Mapped[int] = mapped_column(Integer, nullable=False, default=480)
    leave_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    holiday_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    training_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    meeting_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    admin_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    support_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    other_non_project_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overtime_explanation: Mapped[str | None] = mapped_column(String(1000))
    day_status: Mapped[str] = mapped_column(
        String(32), default="completed_as_planned", nullable=False
    )
    general_notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False, index=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    review_comments: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active_work_date: Mapped[date | None] = mapped_column(
        Date,
        Computed("CASE WHEN archived_at IS NULL THEN work_date ELSE NULL END", persisted=False),
        nullable=True,
    )
    calc_project_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    calc_non_project_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    calc_total_recorded_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    calc_available_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    calc_productive_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    calc_overtime_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    calc_unaccounted_min: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    assignment_warning: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    works: Mapped[list["ProjectWorkEntry"]] = relationship(
        back_populates="daily_entry", cascade="all, delete-orphan", order_by="ProjectWorkEntry.id"
    )
    user: Mapped["User"] = relationship(foreign_keys=[user_id])
    team: Mapped["Team"] = relationship()
    reviewed_by: Mapped["User | None"] = relationship(foreign_keys=[reviewed_by_id])
    comments: Mapped[list["ReviewComment"]] = relationship(
        back_populates="daily_entry", cascade="all, delete-orphan", order_by="ReviewComment.id"
    )


class ProjectWorkEntry(TimestampMixin, VersionMixin, Base):
    __tablename__ = "project_work_entries"
    __table_args__ = (
        CheckConstraint("hours_min >= 0 AND hours_min <= 1440", name="work_hours"),
        CheckConstraint(
            "work_item_progress_bp IS NULL OR work_item_progress_bp BETWEEN 0 AND 10000",
            name="work_progress",
        ),
        CheckConstraint(
            "status IN ('not_started','in_progress','completed','blocked','on_hold','cancelled')",
            name="work_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    daily_entry_id: Mapped[int] = mapped_column(
        ForeignKey("daily_entries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    phase_id: Mapped[int | None] = mapped_column(ForeignKey("project_phases.id"), index=True)
    workstream: Mapped[str | None] = mapped_column(String(120))
    module: Mapped[str | None] = mapped_column(String(120))
    feature_component: Mapped[str | None] = mapped_column(String(120))
    activity_type_id: Mapped[int] = mapped_column(
        ForeignKey("activity_types.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    hours_min: Mapped[int] = mapped_column(Integer, nullable=False)
    work_completed: Mapped[str | None] = mapped_column(Text)
    work_pending: Mapped[str | None] = mapped_column(Text)
    next_planned_activity: Mapped[str | None] = mapped_column(Text)
    progress_made: Mapped[str | None] = mapped_column(Text)
    work_item_progress_bp: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(16), default="in_progress", nullable=False, index=True
    )
    has_blocker: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_risk: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_dependency: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    assignment_warning: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    assignment_confirmed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    comments: Mapped[str | None] = mapped_column(Text)
    daily_entry: Mapped[DailyEntry] = relationship(back_populates="works")
    project: Mapped["Project"] = relationship()
    phase: Mapped["ProjectPhase | None"] = relationship()
    activity_type: Mapped["ActivityType"] = relationship()
    metrics: Mapped[list["TestMetricEntry"]] = relationship(
        back_populates="work_entry", cascade="all, delete-orphan", order_by="TestMetricEntry.id"
    )


class ReviewComment(Base):
    __tablename__ = "review_comments"
    __table_args__ = (
        CheckConstraint(
            "action IN ('comment','return','review','lock','unlock')",
            name="review_comment_action",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    daily_entry_id: Mapped[int] = mapped_column(
        ForeignKey("daily_entries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    daily_entry: Mapped[DailyEntry] = relationship(back_populates="comments")
    author: Mapped["User"] = relationship()

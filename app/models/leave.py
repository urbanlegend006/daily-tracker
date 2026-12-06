"""Planned employee leave records (no approval workflow)."""

from datetime import date

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import TimestampMixin, VersionMixin


class LeavePlan(TimestampMixin, VersionMixin, Base):
    """A self-service planned leave or time-off entry for a user."""

    __tablename__ = "leave_plans"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="leave_plan_dates"),
        CheckConstraint(
            "leave_type IN ('planned_leave','pto','sick','optional_holiday','other')",
            name="leave_plan_type",
        ),
        CheckConstraint(
            "day_portion IN ('full','half_am','half_pm')",
            name="leave_plan_portion",
        ),
        Index("ix_leave_plans_user_dates", "user_id", "start_date", "end_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    leave_type: Mapped[str] = mapped_column(String(32), default="planned_leave", nullable=False)
    day_portion: Mapped[str] = mapped_column(String(16), default="full", nullable=False)
    notes: Mapped[str | None] = mapped_column(String(500))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    user = relationship("User", foreign_keys=[user_id])

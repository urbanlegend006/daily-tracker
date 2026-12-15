from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import TimestampMixin, VersionMixin


class LookupMixin(TimestampMixin, VersionMixin):
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)


class ActivityType(LookupMixin, Base):
    __tablename__ = "activity_types"

    is_testing: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class TestingCategory(LookupMixin, Base):
    __tablename__ = "testing_categories"
    __test__ = False  # not a pytest test class


class JobFunction(LookupMixin, Base):
    __tablename__ = "job_functions"

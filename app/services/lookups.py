from typing import Any, TypeVar

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.domain.errors import DomainError
from app.models import ActivityType, JobFunction, TestingCategory

LookupT = TypeVar("LookupT", ActivityType, TestingCategory, JobFunction)
_CACHE_KEY = "_active_lookups"

DEFAULT_ACTIVITY_TYPES: tuple[tuple[str, str, bool], ...] = (
    ("requirement_analysis", "Requirement analysis", False),
    ("test_planning", "Test planning", True),
    ("test_case_design", "Test-case design", True),
    ("test_case_review", "Test-case review", True),
    ("manual_test_execution", "Manual test execution", True),
    ("ui_automation", "UI automation", True),
    ("api_automation", "API automation", True),
    ("automation_maintenance", "Automation maintenance", True),
    ("defect_reproduction", "Defect reproduction", True),
    ("defect_validation", "Defect validation", True),
    ("regression_testing", "Regression testing", True),
    ("smoke_testing", "Smoke testing", True),
    ("integration_testing", "Integration testing", True),
    ("database_testing", "Database testing", True),
    ("performance_testing", "Performance testing", True),
    ("validation_review", "Validation review", False),
    ("documentation", "Documentation", False),
    ("environment_setup", "Environment setup", False),
    ("test_data_preparation", "Test-data preparation", False),
    ("project_meeting", "Project meeting", False),
    ("training", "Training", False),
    ("production_support", "Production support", False),
    ("administrative_activity", "Administrative activity", False),
    ("other", "Other", False),
)

DEFAULT_TESTING_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("ui", "UI"),
    ("api", "API"),
    ("integration", "Integration"),
    ("database", "Database"),
    ("mobile", "Mobile"),
    ("performance", "Performance"),
    ("security", "Security"),
    ("accessibility", "Accessibility"),
    ("other", "Other"),
)

DEFAULT_JOB_FUNCTIONS: tuple[str, ...] = (
    "Automation Engineer",
    "Automation Lead",
    "Automation Manager",
    "Admin",
)

LOOKUP_MODELS: dict[str, type[ActivityType] | type[TestingCategory] | type[JobFunction]] = {
    "activity-types": ActivityType,
    "testing-categories": TestingCategory,
    "job-functions": JobFunction,
}


def ensure_defaults(session: Session) -> None:
    for order, (code, label, is_testing) in enumerate(DEFAULT_ACTIVITY_TYPES):
        if session.scalar(select(ActivityType.id).where(ActivityType.code == code)) is None:
            session.add(
                ActivityType(code=code, label=label, is_testing=is_testing, sort_order=order)
            )
    for order, (code, label) in enumerate(DEFAULT_TESTING_CATEGORIES):
        if session.scalar(select(TestingCategory.id).where(TestingCategory.code == code)) is None:
            session.add(TestingCategory(code=code, label=label, sort_order=order))
    for order, label in enumerate(DEFAULT_JOB_FUNCTIONS):
        code = label.lower().replace(" ", "_")
        if session.scalar(select(JobFunction.id).where(JobFunction.code == code)) is None:
            session.add(JobFunction(code=code, label=label, sort_order=order))
    session.flush()


def invalidate_cache(session: Session) -> None:
    """Clear per-session cached active lookup lists after admin edits or flushes."""
    session.info.pop(_CACHE_KEY, None)


@event.listens_for(Session, "after_flush")
def _clear_lookup_cache_after_flush(session: Session, _flush_context: object) -> None:
    invalidate_cache(session)


def _cached_active(session: Session, model: type[LookupT]) -> list[LookupT]:
    cache: dict[str, list[Any]] = session.info.setdefault(_CACHE_KEY, {})
    name = model.__name__
    cached = cache.get(name)
    if cached is not None:
        return list(cached)
    rows = list(
        session.scalars(
            select(model).where(model.is_active.is_(True)).order_by(model.sort_order, model.label)
        ).all()
    )
    cache[name] = rows
    return list(rows)


def active_job_functions(session: Session) -> list[JobFunction]:
    return _cached_active(session, JobFunction)


def active_activity_types(session: Session) -> list[ActivityType]:
    return _cached_active(session, ActivityType)


def active_testing_categories(session: Session) -> list[TestingCategory]:
    return _cached_active(session, TestingCategory)


def activity_type_by_code(session: Session, code: str) -> ActivityType:
    found = session.scalar(select(ActivityType).where(ActivityType.code == code))
    if found is None:
        raise DomainError("lookup_not_found", f"Unknown activity type {code}.")
    return found


def testing_category_by_code(session: Session, code: str) -> TestingCategory:
    found = session.scalar(select(TestingCategory).where(TestingCategory.code == code))
    if found is None:
        raise DomainError("lookup_not_found", f"Unknown testing category {code}.")
    return found

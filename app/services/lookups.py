from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.errors import DomainError
from app.models import ActivityType, JobFunction, TestingCategory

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


def active_job_functions(session: Session) -> list[JobFunction]:
    return list(
        session.scalars(
            select(JobFunction)
            .where(JobFunction.is_active.is_(True))
            .order_by(JobFunction.sort_order, JobFunction.label)
        ).all()
    )


def active_activity_types(session: Session) -> list[ActivityType]:
    return list(
        session.scalars(
            select(ActivityType)
            .where(ActivityType.is_active.is_(True))
            .order_by(ActivityType.sort_order, ActivityType.label)
        ).all()
    )


def active_testing_categories(session: Session) -> list[TestingCategory]:
    return list(
        session.scalars(
            select(TestingCategory)
            .where(TestingCategory.is_active.is_(True))
            .order_by(TestingCategory.sort_order, TestingCategory.label)
        ).all()
    )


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

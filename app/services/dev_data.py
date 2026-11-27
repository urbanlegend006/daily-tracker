"""Development data: remove the seeded sample data, and create a realistic test account and data.

Both run only when APP_ENV=development (enforced by the CLI) and are idempotent.
"""

from dataclasses import dataclass, field
from datetime import date, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import service as accounts
from app.domain.errors import DomainError
from app.models import (
    ActivityType,
    DailyEntry,
    FailureFollowUp,
    Project,
    Risk,
    TestingCategory,
    TestMetricEntry,
    User,
)
from app.permissions.catalog import ROLE_NAMES
from app.schemas.entries import parse_entry
from app.schemas.projects import AssignmentInput, ProjectInput
from app.schemas.raid import FollowUpInput, RiskInput
from app.services import projects as project_service
from app.services.daily_entries import save_entry
from app.services.followups import save_followup
from app.services.raid import save_risk
from app.services.seed import (
    SAMPLE_EMAIL_SUFFIX,
    SAMPLE_PROJECT_CODES,
    SAMPLE_USERNAMES,
    default_team,
)
from app.utils.timeutil import local_today

TEST_USER_EMAIL = "anitkumar.sarkar@pfizer.com"
TEST_USER_NAME = "Anitkumar Sarkar"


# --- sample data removal ---------------------------------------------------------------------


@dataclass
class RemovalReport:
    users: list[str] = field(default_factory=list)
    projects: list[str] = field(default_factory=list)
    rows: dict[str, int] = field(default_factory=dict)


def _ids(session: Session, sql: str, **params: Any) -> list[int]:
    return [int(row[0]) for row in session.execute(text(sql), params).all()]


def _delete(
    session: Session, report: RemovalReport, table: str, where: str, ids: list[int]
) -> None:
    if not ids:
        return
    placeholders = ", ".join(f":id{index}" for index in range(len(ids)))
    result = session.execute(
        text(f"DELETE FROM {table} WHERE {where} IN ({placeholders})"),
        {f"id{index}": value for index, value in enumerate(ids)},
    )
    count = int(getattr(result, "rowcount", 0) or 0)
    if count:
        report.rows[table] = report.rows.get(table, 0) + count


def _nullify(session: Session, table: str, column: str, ids: list[int]) -> None:
    if not ids:
        return
    placeholders = ", ".join(f":id{index}" for index in range(len(ids)))
    session.execute(
        text(f"UPDATE {table} SET {column} = NULL WHERE {column} IN ({placeholders})"),
        {f"id{index}": value for index, value in enumerate(ids)},
    )


def remove_sample_data(session: Session) -> RemovalReport:
    """Delete the seeded sample users, projects and their data in the caller's transaction.

    Only seeded rows are touched: sample usernames without a real email (no email, or the
    `.sample@` test address) and the sample projects P1 "Project 1" and P2 "Project 2". Audit
    history is kept. Raises DomainError, and changes nothing once the caller rolls back, if real
    data still depends on the samples.
    """
    report = RemovalReport()
    users = session.scalars(
        select(User).where(
            User.username.in_(SAMPLE_USERNAMES),
            or_(User.email.is_(None), User.email == User.username + SAMPLE_EMAIL_SUFFIX),
        )
    ).all()
    projects = session.scalars(
        select(Project).where(
            Project.code.in_(SAMPLE_PROJECT_CODES),
            Project.name.in_([f"Project {code[1:]}" for code in SAMPLE_PROJECT_CODES]),
        )
    ).all()
    user_ids = [user.id for user in users]
    project_ids = [project.id for project in projects]
    report.users = sorted(user.username for user in users)
    report.projects = sorted(project.code for project in projects)
    if not user_ids and not project_ids:
        return report

    def in_list(ids: list[int]) -> str:
        return ", ".join(str(int(value)) for value in ids) or "NULL"

    foreign_work = _ids(
        session,
        "SELECT w.id FROM project_work_entries w JOIN daily_entries d ON d.id = w.daily_entry_id "
        f"WHERE w.project_id IN ({in_list(project_ids)}) "
        f"AND d.user_id NOT IN ({in_list(user_ids)})",
    )
    if foreign_work:
        raise DomainError(
            "sample_data_in_use",
            "Real daily entries record work against the sample projects; nothing was removed.",
            status_code=409,
        )
    entry_ids = _ids(
        session, f"SELECT id FROM daily_entries WHERE user_id IN ({in_list(user_ids)})"
    )
    work_ids = _ids(
        session,
        f"SELECT id FROM project_work_entries WHERE daily_entry_id IN ({in_list(entry_ids)}) "
        f"OR project_id IN ({in_list(project_ids)})",
    )
    followup_ids = _ids(
        session,
        "SELECT id FROM failure_follow_ups WHERE "
        f"daily_entry_id IN ({in_list(entry_ids)}) OR project_id IN ({in_list(project_ids)})",
    )
    _delete(session, report, "action_items", "followup_id", followup_ids)
    _delete(session, report, "action_items", "project_id", project_ids)
    _delete(session, report, "failure_follow_ups", "id", followup_ids)
    _delete(session, report, "blockers", "daily_entry_id", entry_ids)
    for table in ("blockers", "dependencies", "risks"):
        _delete(session, report, table, "project_id", project_ids)
    _delete(session, report, "test_metric_entries", "work_entry_id", work_ids)
    _delete(session, report, "project_work_entries", "id", work_ids)
    _delete(session, report, "review_comments", "daily_entry_id", entry_ids)
    _delete(session, report, "daily_entries", "id", entry_ids)
    for table in (
        "project_health_history",
        "project_progress_snapshots",
        "project_deliverables",
        "project_milestones",
        "project_phases",
        "project_assignments",
        "project_progress_configurations",
        "project_status_history",
    ):
        _delete(session, report, table, "project_id", project_ids)
    _delete(session, report, "projects", "id", project_ids)
    for column in ("lead_user_id", "manager_user_id"):
        _nullify(session, "teams", column, user_ids)
    _nullify(session, "app_settings", "updated_by_id", user_ids)
    _nullify(session, "project_progress_configurations", "updated_by_id", user_ids)
    for table in ("user_team_assignments", "form_submission_tokens", "user_credentials"):
        _delete(session, report, table, "user_id", user_ids)
    _delete(session, report, "user_roles", "user_id", user_ids)
    try:
        _delete(session, report, "users", "id", user_ids)
    except IntegrityError as error:
        raise DomainError(
            "sample_user_in_use",
            "A sample user is still referenced by real data; nothing was removed.",
            status_code=409,
        ) from error
    return report


# --- realistic development data -------------------------------------------------------------


def _ensure_test_user(session: Session, admin: User) -> tuple[User, str | None]:
    user = session.scalar(select(User).where(func.lower(User.email) == TEST_USER_EMAIL))
    if user is not None:
        return user, None
    user = User(
        username=accounts.unique_username(session, TEST_USER_EMAIL),
        display_name=TEST_USER_NAME,
        email=TEST_USER_EMAIL,
        job_title=ROLE_NAMES["engineer"],
        account_status="active",
        is_active=True,
        roles=[accounts.role_by_code(session, "engineer")],
        version=1,
    )
    session.add(user)
    session.flush()
    accounts.join_default_team(session, user)
    session.flush()
    return user, accounts.issue_temporary_password(session, None, admin, user)


def _lookup(session: Session, model: Any, code: str) -> int:
    value = session.scalar(select(model.id).where(model.code == code))
    if value is None:
        raise DomainError("setup_incomplete", f"Lookup {code!r} is missing; run the seed first.")
    return int(value)


PROJECTS = (
    {
        "code": "LIMS-UPG",
        "name": "LIMS 9 Upgrade Validation",
        "description": "Validation of the laboratory information management system upgrade.",
        "business_unit": "Quality Operations",
        "priority": "high",
        "planned_test_cases": 180,
        "planned_ui_test_cases": 140,
        "planned_api_test_cases": 40,
        "planned_effort_hours": Decimal(900),
        "current_phase": "Test Execution",
    },
    {
        "code": "CDP-API",
        "name": "Clinical Data Platform API Automation",
        "description": "Automated regression suite for the clinical data platform APIs.",
        "business_unit": "Digital Engineering",
        "priority": "medium",
        "planned_test_cases": 120,
        "planned_ui_test_cases": 0,
        "planned_api_test_cases": 120,
        "planned_effort_hours": Decimal(600),
        "current_phase": "Test Design",
    },
)


def _ensure_projects(session: Session, admin: User, user: User, today: date) -> dict[str, Project]:
    result: dict[str, Project] = {}
    start = today - timedelta(days=60)
    for spec in PROJECTS:
        project = session.scalar(select(Project).where(Project.code == spec["code"]))
        if project is None:
            project = project_service.save_project(
                session,
                None,
                admin,
                ProjectInput(
                    **spec,
                    start_date=start,
                    planned_end_date=start + timedelta(days=180),
                    status="active",
                    reporting_frequency="weekly",
                    planned_capacity_hours=spec["planned_effort_hours"],
                    planned_team_size=3,
                ),
                create_default_phases=True,
            )
            project_service.save_assignment(
                session,
                None,
                admin,
                project,
                AssignmentInput(
                    user_id=user.id,
                    project_role="automation_engineer",
                    allocation_pct=Decimal(60 if spec["code"] == "LIMS-UPG" else 40),
                    start_date=start,
                ),
            )
        result[str(spec["code"])] = project
    return result


def _metric(category: int, execution: str, **counts: int) -> dict[str, Any]:
    return {"testing_category_id": category, "execution_type": execution, **counts}


def _week_plan(ids: dict[str, int], projects: dict[str, Project]) -> list[list[dict[str, Any]]]:
    lims, cdp = projects["LIMS-UPG"].id, projects["CDP-API"].id
    ui, api = ids["ui"], ids["api"]
    return [
        [
            {
                "project_id": lims,
                "activity_type_id": ids["manual_test_execution"],
                "title": "Execute sample-management test scripts",
                "hours": "5",
                "status": "completed",
                "work_completed": "Executed 18 of 20 planned scripts.",
                "metrics": [_metric(ui, "manual", planned=20, executed=18, passed=17, failed=1)],
            },
            {
                "project_id": cdp,
                "activity_type_id": ids["api_automation"],
                "title": "Automate study-subject endpoints",
                "hours": "2",
                "status": "completed",
                "metrics": [_metric(api, "automated", planned=30, executed=30, passed=30)],
            },
        ],
        [
            {
                "project_id": lims,
                "activity_type_id": ids["ui_automation"],
                "title": "Run UI automation for instrument booking",
                "hours": "5",
                "status": "completed",
                "work_pending": "Analyse three login-timeout failures.",
                "metrics": [_metric(ui, "automated", planned=25, executed=25, passed=22, failed=3)],
            },
            {
                "project_id": cdp,
                "activity_type_id": ids["api_automation"],
                "title": "Extend visit-schedule API tests",
                "hours": "2",
                "status": "in_progress",
                "metrics": [
                    _metric(api, "automated", planned=30, executed=30, passed=28, failed=2)
                ],
            },
        ],
        [
            {
                "project_id": lims,
                "activity_type_id": ids["regression_testing"],
                "title": "Regression of result-entry module",
                "hours": "6",
                "status": "completed",
                "metrics": [_metric(ui, "mixed", planned=40, executed=40, passed=40)],
            },
            {
                "project_id": cdp,
                "activity_type_id": ids["automation_maintenance"],
                "title": "Update API test data builders",
                "hours": "1",
                "status": "completed",
                "metrics": [_metric(api, "automated", scripts_updated=6)],
            },
        ],
        [
            {
                "project_id": lims,
                "activity_type_id": ids["defect_validation"],
                "title": "Retest fixed audit-trail defects",
                "hours": "4",
                "status": "completed",
                "metrics": [
                    _metric(
                        ui,
                        "manual",
                        planned=6,
                        executed=6,
                        passed=5,
                        failed=1,
                        defects_retested=6,
                        defects_closed=5,
                    )
                ],
            },
            {
                "project_id": cdp,
                "activity_type_id": ids["api_automation"],
                "title": "Automate adverse-event endpoints",
                "hours": "3",
                "status": "in_progress",
                "metrics": [_metric(api, "automated", planned=20, executed=12, passed=12)],
            },
        ],
        [
            {
                "project_id": lims,
                "activity_type_id": ids["test_case_design"],
                "title": "Design stability-study test cases",
                "hours": "4",
                "status": "in_progress",
                "metrics": [_metric(ui, "manual", planned=15, designed=9)],
            },
            {
                "project_id": cdp,
                "activity_type_id": ids["documentation"],
                "title": "Document API automation framework",
                "hours": "3",
                "status": "in_progress",
            },
        ],
    ]


def seed_dev_data(session: Session, today: date | None = None) -> dict[str, str]:
    """Create the test account and realistic data; return any new temporary passwords."""
    today = today or local_today()
    passwords: dict[str, str] = {}
    admin, admin_password = accounts.ensure_admin(session)
    if admin_password:
        passwords[admin.username] = admin_password
    user, user_password = _ensure_test_user(session, admin)
    if user_password:
        passwords[TEST_USER_EMAIL] = user_password
    projects = _ensure_projects(session, admin, user, today)
    ids = {
        code: _lookup(session, ActivityType, code)
        for code in (
            "manual_test_execution",
            "ui_automation",
            "api_automation",
            "regression_testing",
            "automation_maintenance",
            "defect_validation",
            "test_case_design",
            "documentation",
        )
    }
    ids.update({code: _lookup(session, TestingCategory, code) for code in ("ui", "api")})
    team = default_team(session)
    monday = today - timedelta(days=today.weekday() + 7)
    for offset, works in enumerate(_week_plan(ids, projects)):
        work_date = monday + timedelta(days=offset)
        exists = session.scalar(
            select(DailyEntry.id).where(
                DailyEntry.user_id == user.id, DailyEntry.work_date == work_date
            )
        )
        if exists is not None:
            continue
        payload = parse_entry(
            {
                "work_date": work_date,
                "job_function": user.job_title or ROLE_NAMES["engineer"],
                "standard_capacity_hours": "8",
                "meeting_hours": "1",
                "day_status": "completed_as_planned",
                "works": works,
            }
        )
        save_entry(session, None, user, team.id, payload, submit=offset < 4)
    session.flush()
    _ensure_followup_and_risk(session, admin, user, projects, monday)
    return passwords


def _ensure_followup_and_risk(
    session: Session, admin: User, user: User, projects: dict[str, Project], monday: date
) -> None:
    lims = projects["LIMS-UPG"]
    tuesday = monday + timedelta(days=1)
    metric = session.scalar(
        select(TestMetricEntry)
        .join(TestMetricEntry.work_entry)
        .join(DailyEntry)
        .where(
            DailyEntry.user_id == user.id,
            DailyEntry.work_date == tuesday,
            TestMetricEntry.failed > 0,
        )
        .order_by(TestMetricEntry.id)
    )
    if metric is not None and (
        session.scalar(select(FailureFollowUp.id).where(FailureFollowUp.metric_id == metric.id))
        is None
    ):
        save_followup(
            session,
            None,
            user,
            FollowUpInput(
                metric_id=metric.id,
                work_entry_id=metric.work_entry_id,
                failure_summary="Three instrument-booking UI tests fail on the login timeout.",
                affected_tests=3,
                failure_category="script_failure",
                root_cause_status="under_investigation",
                review_status="pending_validation_lead_review",
                review_owner_id=admin.id,
                action_owner_id=user.id,
                target_review_date=tuesday + timedelta(days=2),
                target_review_time=time(17, 0),
                priority="high",
            ),
        )
    if session.scalar(select(Risk.id).where(Risk.project_id == lims.id)) is None:
        save_risk(
            session,
            None,
            user,
            RiskInput(
                project_id=lims.id,
                title="Shared validation environment availability",
                description="The LIMS validation environment is shared with data migration.",
                category="environment",
                probability=3,
                impact=4,
                mitigation_plan="Book weekly environment slots and keep a fallback test window.",
                owner_id=user.id,
                target_date=monday + timedelta(days=21),
                identified_date=monday,
            ),
        )

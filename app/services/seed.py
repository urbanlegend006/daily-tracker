"""Idempotent seed of roles, permissions, lookups and settings. Safe to run repeatedly.

`seed_samples` adds the sample users and acceptance scenario used by the automated tests only;
the CLI never creates sample users.
"""

from datetime import UTC, date, datetime, time

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.calculations.capacity import calculate_capacity
from app.domain.choices import DEFAULT_PHASES
from app.models import (
    AppSetting,
    DailyEntry,
    FailureFollowUp,
    Permission,
    Project,
    ProjectAssignment,
    ProjectMilestone,
    ProjectPhase,
    ProjectProgressConfiguration,
    ProjectStatusHistory,
    ProjectWorkEntry,
    Role,
    RolePermission,
    Team,
    TestMetricEntry,
    User,
    UserCredential,
    UserTeamAssignment,
    user_roles,
)
from app.permissions.catalog import PERMISSIONS, ROLE_DESCRIPTIONS, ROLE_GRANTS, ROLE_NAMES
from app.services import app_settings
from app.services.lookups import activity_type_by_code, ensure_defaults, testing_category_by_code
from app.services.progress import DEFAULT_WEIGHTS

# Bump when ROLE_GRANTS changes so existing databases receive the new default matrix once.
PERMISSION_CATALOG_VERSION = 4
CATALOG_MARKER = "_permission_catalog_version"

# Sample data for automated tests; `app.cli remove-sample-data` removes it from a live database.
SAMPLE_USERNAMES = ("admin1", "admin2", "validation-lead", "manager", "john", "engineer2")
SAMPLE_PROJECT_CODES = ("P1", "P2")
SAMPLE_EMAIL_SUFFIX = ".sample@pfizer.com"


def ensure_user(
    session: Session,
    *,
    username: str,
    display_name: str,
    role_codes: tuple[str, ...],
    password_hash: str,
) -> User:
    user = session.scalar(select(User).where(User.username == username))
    if user is not None:
        return user
    roles = [
        role
        for code in role_codes
        if (role := session.scalar(select(Role).where(Role.code == code))) is not None
    ]
    user = User(
        username=username,
        display_name=display_name,
        email=f"{username}{SAMPLE_EMAIL_SUFFIX}",
        job_title=ROLE_NAMES[role_codes[0]],
        account_status="active",
        roles=roles,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    user.credential = UserCredential(password_hash=password_hash)
    session.add(user)
    session.flush()
    return user


def _sync_permissions(session: Session) -> None:
    for code, name in ROLE_NAMES.items():
        description = ROLE_DESCRIPTIONS[code]
        role = session.scalar(select(Role).where(Role.code == code))
        if role is None:
            session.add(Role(code=code, name=name, description=description, is_system=True))
        else:
            role.name = name
            role.description = description
    for obsolete_role in session.scalars(
        select(Role).where(Role.is_system.is_(True), Role.code.not_in(tuple(ROLE_NAMES)))
    ).all():
        session.execute(delete(user_roles).where(user_roles.c.role_id == obsolete_role.id))
        session.execute(delete(RolePermission).where(RolePermission.role_id == obsolete_role.id))
        session.delete(obsolete_role)
    session.flush()

    created: set[str] = set()
    for code, (description, requires_admin) in PERMISSIONS.items():
        permission = session.scalar(select(Permission).where(Permission.code == code))
        if permission is None:
            session.add(
                Permission(
                    code=code,
                    description=description,
                    requires_admin=requires_admin,
                )
            )
            created.add(code)
        else:
            permission.description = description
            permission.requires_admin = requires_admin
    session.flush()

    obsolete = session.scalars(
        select(Permission).where(Permission.code.not_in(tuple(PERMISSIONS)))
    ).all()
    for permission in obsolete:
        session.execute(delete(RolePermission).where(RolePermission.permission_id == permission.id))
        session.delete(permission)
    session.flush()

    marker = session.get(AppSetting, CATALOG_MARKER)
    full_resync = marker is None or int(str(marker.value)) < PERMISSION_CATALOG_VERSION
    permissions = {p.code: p for p in session.scalars(select(Permission)).all()}
    for role_code, grants in ROLE_GRANTS.items():
        role = session.scalar(select(Role).where(Role.code == role_code))
        if role is None:
            continue
        if full_resync:
            session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
            session.flush()
        for code, scope in grants.items():
            if not full_resync and code not in created and role_code != "admin":
                continue
            permission = permissions[code]
            existing = session.scalar(
                select(RolePermission).where(
                    RolePermission.role_id == role.id,
                    RolePermission.permission_id == permission.id,
                )
            )
            if existing is None:
                session.add(
                    RolePermission(role_id=role.id, permission_id=permission.id, scope=scope)
                )
            elif role_code == "admin":
                existing.scope = scope
    if marker is None:
        session.add(
            AppSetting(
                key=CATALOG_MARKER,
                value=PERMISSION_CATALOG_VERSION,
                description="Internal: version of the default permission matrix applied.",
            )
        )
    else:
        marker.value = PERMISSION_CATALOG_VERSION
    session.flush()


def _ensure_settings(session: Session) -> None:
    for key, spec in app_settings.SPECS.items():
        if session.get(AppSetting, key) is None:
            session.add(
                AppSetting(
                    key=key,
                    value=app_settings.defaults()[key],
                    description=spec.description,
                )
            )
    if (
        session.scalar(
            select(ProjectProgressConfiguration.id).where(
                ProjectProgressConfiguration.project_id.is_(None)
            )
        )
        is None
    ):
        session.add(
            ProjectProgressConfiguration(
                project_id=None, method="weighted_dimensions", weights=dict(DEFAULT_WEIGHTS)
            )
        )
    session.flush()


def default_team(session: Session) -> Team:
    team = session.scalar(select(Team).where(Team.code == "DEFAULT"))
    if team is None:
        team = Team(code="DEFAULT", name="Engineering Team")
        session.add(team)
        session.flush()
    return team


def seed_defaults(session: Session) -> None:
    """Roles, permissions, lookups, settings and the default team. No users."""
    _sync_permissions(session)
    ensure_defaults(session)
    _ensure_settings(session)
    default_team(session)
    session.flush()


def seed_samples(session: Session, *, password_hash: str, include_acceptance: bool = True) -> None:
    """Sample users (all sharing `password_hash`) and the John acceptance scenario, for tests."""
    users = {
        username: ensure_user(
            session,
            username=username,
            display_name=display_name,
            role_codes=(role,),
            password_hash=password_hash,
        )
        for username, display_name, role in (
            ("admin1", "Administrator 1", "admin"),
            ("admin2", "Administrator 2", "admin"),
            ("validation-lead", "Validation Lead", "lead"),
            ("manager", "Team Manager", "manager"),
            ("john", "John", "engineer"),
            ("engineer2", "Engineer Two", "engineer"),
        )
    }
    lead, manager = users["validation-lead"], users["manager"]
    team = default_team(session)
    team.lead_user_id = team.lead_user_id or lead.id
    team.manager_user_id = team.manager_user_id or manager.id
    for user in users.values():
        exists = session.scalar(
            select(UserTeamAssignment.id).where(UserTeamAssignment.user_id == user.id)
        )
        if exists is None:
            session.add(
                UserTeamAssignment(
                    user_id=user.id,
                    team_id=team.id,
                    start_date=date(2020, 1, 1),
                    is_primary=True,
                )
            )
    session.flush()
    if include_acceptance:
        _seed_acceptance(
            session,
            team=team,
            lead=lead,
            manager=manager,
            john=users["john"],
            additional=users["engineer2"],
        )


def _seed_acceptance(
    session: Session, *, team: Team, lead: User, manager: User, john: User, additional: User
) -> None:
    projects = []
    for code, name, planned in (("P1", "Project 1", 4), ("P2", "Project 2", 25)):
        project = session.scalar(select(Project).where(Project.code == code))
        if project is None:
            project = Project(
                code=code,
                name=name,
                description=f"Acceptance-scenario project {code}.",
                business_unit="Engineering",
                start_date=date(2026, 1, 1),
                planned_end_date=date(2026, 12, 31),
                status="active",
                priority="high",
                project_manager_id=manager.id,
                validation_lead_id=lead.id,
                engineering_lead_id=lead.id,
                planned_test_cases=planned,
                planned_ui_test_cases=planned if code == "P1" else 20,
                planned_api_test_cases=0 if code == "P1" else 5,
                planned_effort_min=48000,
                planned_capacity_min=48000,
                planned_team_size=4,
                reporting_frequency="weekly",
                current_phase="Test Execution",
                created_by_id=manager.id,
            )
            session.add(project)
            session.flush()
            session.add(
                ProjectStatusHistory(
                    project_id=project.id,
                    from_status=None,
                    to_status="active",
                    reason="Seeded acceptance project.",
                    changed_by_id=manager.id,
                    changed_at=datetime(2026, 1, 1, tzinfo=UTC),
                )
            )
            for sequence, phase_name in enumerate(DEFAULT_PHASES, start=1):
                session.add(
                    ProjectPhase(
                        project_id=project.id,
                        name=phase_name,
                        sequence=sequence,
                        status="completed"
                        if sequence < 5
                        else "in_progress"
                        if sequence == 5
                        else "not_started",
                        progress_bp=10000 if sequence < 5 else 5000 if sequence == 5 else 0,
                    )
                )
            for milestone_name, completion, weight in (
                ("Test plan approved", date(2026, 3, 31), 2500),
                ("Test design complete", date(2026, 6, 30), 2500),
                ("Execution complete", date(2026, 11, 30), 3000),
                ("Validation sign-off", date(2026, 12, 31), 2000),
            ):
                session.add(
                    ProjectMilestone(
                        project_id=project.id,
                        name=milestone_name,
                        planned_completion_date=completion,
                        weight_bp=weight,
                        status="completed" if completion < date(2026, 7, 1) else "in_progress",
                        progress_bp=10000 if completion < date(2026, 7, 1) else 4000,
                        actual_completion_date=completion
                        if completion < date(2026, 7, 1)
                        else None,
                        owner_id=lead.id,
                        priority="high",
                    )
                )
            session.flush()
        projects.append(project)

    for project in projects:
        for user, role in ((john, "automation_engineer"), (additional, "engineer")):
            if (
                session.scalar(
                    select(ProjectAssignment.id).where(
                        ProjectAssignment.project_id == project.id,
                        ProjectAssignment.user_id == user.id,
                        ProjectAssignment.is_active.is_(True),
                    )
                )
                is None
            ):
                session.add(
                    ProjectAssignment(
                        project_id=project.id,
                        user_id=user.id,
                        project_role=role,
                        allocation_bp=5000,
                        start_date=date(2026, 1, 1),
                    )
                )
    session.flush()

    if (
        session.scalar(
            select(DailyEntry.id).where(
                DailyEntry.user_id == john.id, DailyEntry.work_date == date(2026, 11, 16)
            )
        )
        is not None
    ):
        return
    totals = calculate_capacity(standard_min=480, project_min=480)
    entry = DailyEntry(
        user_id=john.id,
        team_id=team.id,
        work_date=date(2026, 11, 16),
        job_function="Automation Engineer",
        standard_capacity_min=480,
        status="submitted",
        submitted_at=datetime(2026, 11, 16, 10, 0, tzinfo=UTC),
        day_status="completed_as_planned",
        calc_project_min=totals.project_min,
        calc_non_project_min=totals.non_project_min,
        calc_total_recorded_min=totals.total_recorded_min,
        calc_available_min=totals.available_min,
        calc_productive_min=totals.productive_min,
        calc_overtime_min=totals.overtime_min,
        calc_unaccounted_min=totals.unaccounted_min,
    )
    session.add(entry)
    session.flush()
    p1_work = ProjectWorkEntry(
        daily_entry_id=entry.id,
        project_id=projects[0].id,
        activity_type_id=activity_type_by_code(session, "ui_automation").id,
        title="Project 1 automated test execution",
        hours_min=240,
        status="completed",
        work_completed="Executed the Project 1 automated UI suite.",
        work_pending="Analyse the failing UI test.",
    )
    p2_work = ProjectWorkEntry(
        daily_entry_id=entry.id,
        project_id=projects[1].id,
        activity_type_id=activity_type_by_code(session, "regression_testing").id,
        title="Project 2 UI and API test execution",
        hours_min=240,
        status="completed",
        work_completed="Executed Project 2 UI and API regression suites.",
    )
    session.add_all((p1_work, p2_work))
    session.flush()
    ui = testing_category_by_code(session, "ui").id
    api = testing_category_by_code(session, "api").id
    p1_metric = TestMetricEntry(
        work_entry_id=p1_work.id,
        testing_category_id=ui,
        execution_type="automated",
        planned=4,
        designed=4,
        executed=4,
        passed=3,
        failed=1,
    )
    session.add_all(
        [
            p1_metric,
            TestMetricEntry(
                work_entry_id=p2_work.id,
                testing_category_id=ui,
                execution_type="automated",
                planned=20,
                designed=20,
                executed=20,
                passed=5,
                failed=15,
            ),
            TestMetricEntry(
                work_entry_id=p2_work.id,
                testing_category_id=api,
                execution_type="automated",
                planned=5,
                designed=5,
                executed=5,
                passed=5,
                failed=0,
            ),
        ]
    )
    session.flush()
    session.add(
        FailureFollowUp(
            project_id=projects[0].id,
            daily_entry_id=entry.id,
            work_entry_id=p1_work.id,
            metric_id=p1_metric.id,
            failure_summary="One automated UI test fails on the expected results assertion.",
            affected_tests=1,
            failure_category="product_defect_suspected",
            root_cause_status="under_investigation",
            review_status="pending_validation_lead_review",
            review_owner_id=lead.id,
            action_owner_id=john.id,
            target_review_date=date(2026, 11, 16),
            target_review_time=time(22, 0),
            due_at=datetime(2026, 11, 16, 16, 30, tzinfo=UTC),
            priority="high",
            comments="Review the failure logs with the validation lead.",
            created_by_id=john.id,
        )
    )
    session.flush()

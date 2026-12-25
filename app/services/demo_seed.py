"""Standalone development/demo data seeder (5 users, 12 projects, 2 months of history).

Invoked explicitly via `python -m app.cli seed-demo` / `scripts/seed.ps1` / `scripts/seed.bat`.
Never runs automatically during normal app startup.
"""

import random
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import passwords
from app.auth import service as accounts
from app.models import (
    ActionItem,
    ActivityType,
    Blocker,
    DailyEntry,
    Dependency,
    FailureFollowUp,
    LeavePlan,
    NonWorkingDay,
    Project,
    ProjectAssignment,
    ProjectHealthHistory,
    ProjectPhase,
    ProjectProgressSnapshot,
    ProjectWorkEntry,
    Risk,
    Role,
    TestingCategory,
    TestMetricEntry,
    User,
    UserCredential,
    UserTeamAssignment,
)
from app.permissions.catalog import ROLE_NAMES
from app.schemas.entries import parse_entry
from app.schemas.projects import AssignmentInput, ProjectInput
from app.schemas.raid import ActionInput, BlockerInput, DependencyInput, FollowUpInput, RiskInput
from app.services import health as health_service
from app.services import projects as project_service
from app.services.daily_entries import save_entry
from app.services.followups import save_followup
from app.services.leaves import save_leave_plan
from app.services.raid import save_action, save_blocker, save_dependency, save_risk
from app.services.seed import default_team
from app.utils.timeutil import local_today

DEMO_PASSWORD = "Demo-Pass-123"

DEMO_USERS: tuple[tuple[str, str, str, str], ...] = (
    ("demo.manager", "Demo Manager", "demo.manager@pfizer.com", "manager"),
    ("demo.lead", "Demo Lead", "demo.lead@pfizer.com", "lead"),
    ("demo.eng1", "Demo Engineer 1", "demo.eng1@pfizer.com", "engineer"),
    ("demo.eng2", "Demo Engineer 2", "demo.eng2@pfizer.com", "engineer"),
)

DEMO_PROJECTS: tuple[dict[str, Any], ...] = (
    {
        "code": "LIMS-MOD",
        "name": "LIMS 9 Modernization",
        "description": "End-to-end sample workflow UI and API automation.",
        "business_unit": "Lab Operations",
        "priority": "high",
        "planned_test_cases": 240,
        "planned_ui_test_cases": 160,
        "planned_api_test_cases": 60,
        "planned_integration_test_cases": 20,
        "planned_automation_candidates": 180,
        "planned_effort_hours": Decimal(960),
        "current_phase": "Test Automation Execution",
    },
    {
        "code": "CDP-API",
        "name": "Clinical Data Platform API",
        "description": "REST and integration test automation for clinical trial ingestion.",
        "business_unit": "Clinical Systems",
        "priority": "critical",
        "planned_test_cases": 200,
        "planned_ui_test_cases": 20,
        "planned_api_test_cases": 150,
        "planned_integration_test_cases": 30,
        "planned_automation_candidates": 170,
        "planned_effort_hours": Decimal(820),
        "current_phase": "Test Automation Execution",
    },
    {
        "code": "ELN-AUTO",
        "name": "Electronic Lab Notebook Suite",
        "description": "Regression and smoke automation for notebook authoring.",
        "business_unit": "Lab Operations",
        "priority": "high",
        "planned_test_cases": 180,
        "planned_ui_test_cases": 130,
        "planned_api_test_cases": 50,
        "planned_integration_test_cases": 0,
        "planned_automation_candidates": 140,
        "planned_effort_hours": Decimal(720),
        "current_phase": "Test Design",
    },
    {
        "code": "SAP-VAL",
        "name": "SAP Quality Release Validation",
        "description": "Automated batch release and compliance checks.",
        "business_unit": "Quality & Compliance",
        "priority": "medium",
        "planned_test_cases": 150,
        "planned_ui_test_cases": 90,
        "planned_api_test_cases": 30,
        "planned_integration_test_cases": 30,
        "planned_automation_candidates": 100,
        "planned_effort_hours": Decimal(640),
        "current_phase": "Test Execution",
    },
    {
        "code": "VEEVA-REG",
        "name": "Veeva Vault Regulatory QA",
        "description": "Document control and submission validation.",
        "business_unit": "Quality & Compliance",
        "priority": "high",
        "planned_test_cases": 160,
        "planned_ui_test_cases": 120,
        "planned_api_test_cases": 40,
        "planned_integration_test_cases": 0,
        "planned_automation_candidates": 110,
        "planned_effort_hours": Decimal(680),
        "current_phase": "Test Automation Execution",
    },
    {
        "code": "LAB-IOT",
        "name": "Instrument Telemetry Connector",
        "description": "Automated device-gateway ingestion and alert validation.",
        "business_unit": "Lab Operations",
        "priority": "medium",
        "planned_test_cases": 130,
        "planned_ui_test_cases": 30,
        "planned_api_test_cases": 70,
        "planned_integration_test_cases": 30,
        "planned_automation_candidates": 100,
        "planned_effort_hours": Decimal(540),
        "current_phase": "Test Automation Development",
    },
    {
        "code": "PV-SAFETY",
        "name": "Pharmacovigilance Case Portal",
        "description": "Safety intake UI and workflow validation.",
        "business_unit": "Clinical Systems",
        "priority": "critical",
        "planned_test_cases": 220,
        "planned_ui_test_cases": 140,
        "planned_api_test_cases": 50,
        "planned_integration_test_cases": 30,
        "planned_automation_candidates": 160,
        "planned_effort_hours": Decimal(900),
        "current_phase": "Test Automation Execution",
    },
    {
        "code": "QMS-DOC",
        "name": "QMS Training & CAPA Portal",
        "description": "CAPA lifecycle and audit-trail verification.",
        "business_unit": "Quality & Compliance",
        "priority": "low",
        "planned_test_cases": 110,
        "planned_ui_test_cases": 80,
        "planned_api_test_cases": 30,
        "planned_integration_test_cases": 0,
        "planned_automation_candidates": 75,
        "planned_effort_hours": Decimal(480),
        "current_phase": "Test Design",
    },
    {
        "code": "BIO-DATA",
        "name": "Biomarker Analytics Pipeline",
        "description": "Data quality and API contract automation.",
        "business_unit": "Digital Engineering",
        "priority": "high",
        "planned_test_cases": 170,
        "planned_ui_test_cases": 40,
        "planned_api_test_cases": 90,
        "planned_integration_test_cases": 40,
        "planned_automation_candidates": 145,
        "planned_effort_hours": Decimal(760),
        "current_phase": "Test Automation Execution",
    },
    {
        "code": "MES-CORE",
        "name": "Manufacturing Execution Core",
        "description": "Shop-floor electronic batch record validation.",
        "business_unit": "Manufacturing IT",
        "priority": "high",
        "planned_test_cases": 210,
        "planned_ui_test_cases": 130,
        "planned_api_test_cases": 40,
        "planned_integration_test_cases": 40,
        "planned_automation_candidates": 150,
        "planned_effort_hours": Decimal(880),
        "current_phase": "Test Execution",
    },
    {
        "code": "ERP-INT",
        "name": "Supply Chain ERP Integration",
        "description": "Order-to-release interface automation.",
        "business_unit": "Digital Engineering",
        "priority": "medium",
        "planned_test_cases": 140,
        "planned_ui_test_cases": 30,
        "planned_api_test_cases": 60,
        "planned_integration_test_cases": 50,
        "planned_automation_candidates": 110,
        "planned_effort_hours": Decimal(600),
        "current_phase": "Test Automation Development",
    },
    {
        "code": "CLOUD-MIG",
        "name": "Cloud Auth & SSO Migration",
        "description": "Identity provider and session resilience testing.",
        "business_unit": "Digital Engineering",
        "priority": "medium",
        "planned_test_cases": 125,
        "planned_ui_test_cases": 55,
        "planned_api_test_cases": 50,
        "planned_integration_test_cases": 20,
        "planned_automation_candidates": 95,
        "planned_effort_hours": Decimal(520),
        "current_phase": "Test Closure",
    },
)


def _ensure_demo_user(
    session: Session,
    *,
    username: str,
    display_name: str,
    email: str,
    role_code: str,
    password_hash: str,
    team_id: int,
) -> User:
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        role = session.scalar(select(Role).where(Role.code == role_code))
        user = User(
            username=username,
            display_name=display_name,
            email=email,
            job_title=ROLE_NAMES[role_code],
            account_status="active",
            is_active=True,
            roles=[role] if role is not None else [],
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        user.credential = UserCredential(
            password_hash=password_hash,
            must_change_password=False,
        )
        session.add(user)
        session.flush()
    has_team = session.scalar(
        select(UserTeamAssignment.id).where(
            UserTeamAssignment.user_id == user.id,
            UserTeamAssignment.team_id == team_id,
            UserTeamAssignment.end_date.is_(None),
        )
    )
    if has_team is None:
        session.add(
            UserTeamAssignment(
                user_id=user.id,
                team_id=team_id,
                start_date=date(2026, 1, 1),
                is_primary=True,
            )
        )
        session.flush()
    return user


def _ensure_projects(
    session: Session,
    admin: User,
    lead: User,
    users_by_role: dict[str, User],
    today: date,
) -> tuple[list[Project], dict[int, list[Project]]]:
    start = today - timedelta(days=75)
    projects: list[Project] = []
    eng1, eng2, manager = (
        users_by_role["demo.eng1"],
        users_by_role["demo.eng2"],
        users_by_role["demo.manager"],
    )
    user_projects: dict[int, list[Project]] = {
        eng1.id: [],
        eng2.id: [],
        lead.id: [],
        manager.id: [],
    }
    rng = random.SystemRandom()
    for idx, spec in enumerate(DEMO_PROJECTS):
        project = session.scalar(select(Project).where(Project.code == spec["code"]))
        if project is None:
            project = project_service.save_project(
                session,
                None,
                admin,
                ProjectInput(
                    **spec,
                    engineering_lead_id=lead.id,
                    start_date=start,
                    planned_end_date=start + timedelta(days=195),
                    status="active",
                    reporting_frequency="weekly",
                    planned_capacity_hours=spec["planned_effort_hours"],
                    planned_team_size=4,
                ),
                create_default_phases=True,
            )
        projects.append(project)

        # Assign random overlapping subsets so each resource sees a varied project mix
        assigned: list[tuple[User, str, int]] = [(lead, "lead", rng.choice((20, 25, 30)))]
        if idx < 4 or rng.random() < 0.65:
            assigned.append((eng1, "engineer", rng.choice((30, 40, 50))))
        if idx >= 8 or rng.random() < 0.65:
            assigned.append((eng2, "engineer", rng.choice((30, 40, 50))))
        if idx % 2 == 0 or rng.random() < 0.5:
            assigned.append((manager, "manager", rng.choice((10, 15, 20))))
        for assignee, proj_role, alloc in assigned:
            user_projects[assignee.id].append(project)
            exists = session.scalar(
                select(ProjectAssignment.id).where(
                    ProjectAssignment.project_id == project.id,
                    ProjectAssignment.user_id == assignee.id,
                    ProjectAssignment.is_active.is_(True),
                )
            )
            if exists is None:
                project_service.save_assignment(
                    session,
                    None,
                    admin,
                    project,
                    AssignmentInput(
                        user_id=assignee.id,
                        project_role=proj_role,
                        allocation_pct=Decimal(alloc),
                        start_date=start,
                    ),
                )
    return projects, user_projects


def _ensure_holidays(session: Session, today: date) -> set[date]:
    candidates = [today - timedelta(days=25), today + timedelta(days=18)]
    holidays: set[date] = set()
    for idx, day in enumerate(candidates):
        while day.weekday() >= 5:
            day += timedelta(days=1)
        if session.scalar(select(NonWorkingDay.id).where(NonWorkingDay.work_date == day)) is None:
            session.add(
                NonWorkingDay(
                    work_date=day,
                    label="Company Engineering Holiday" if idx == 0 else "Upcoming Team Holiday",
                )
            )
        holidays.add(day)
    for row in session.scalars(select(NonWorkingDay)).all():
        holidays.add(row.work_date)
    session.flush()
    return holidays


def _seed_entries(
    session: Session,
    *,
    users: list[User],
    lead: User,
    manager: User,
    user_projects: dict[int, list[Project]],
    holidays: set[date],
    team_id: int,
    today: date,
) -> None:
    rng = random.SystemRandom()
    activities = {
        a.code: a.id
        for a in session.scalars(select(ActivityType).where(ActivityType.is_active.is_(True))).all()
    }
    project_ids = {project.id for projects in user_projects.values() for project in projects}
    phase_rows = session.scalars(
        select(ProjectPhase)
        .where(ProjectPhase.project_id.in_(project_ids))
        .order_by(ProjectPhase.project_id, ProjectPhase.sequence)
    ).all()
    phases_by_project: dict[int, list[ProjectPhase]] = {}
    for phase in phase_rows:
        phases_by_project.setdefault(phase.project_id, []).append(phase)
    categories = {
        c.code: c.id
        for c in session.scalars(
            select(TestingCategory).where(TestingCategory.is_active.is_(True))
        ).all()
    }
    ui_cat = categories.get("ui") or next(iter(categories.values()))
    api_cat = categories.get("api") or ui_cat
    int_cat = categories.get("integration") or api_cat
    cat_pool = [ui_cat, api_cat, int_cat]

    workdays: list[date] = []
    cursor = today - timedelta(days=60)
    while cursor <= today:
        if cursor.weekday() < 5 and cursor not in holidays:
            workdays.append(cursor)
        cursor += timedelta(days=1)

    test_act_codes = [
        c
        for c in (
            "ui_automation",
            "api_automation",
            "manual_test_execution",
            "regression_testing",
            "test_case_design",
            "automation_maintenance",
            "defect_validation",
            "documentation",
        )
        if c in activities
    ]

    for u_idx, user in enumerate(users):
        assigned = user_projects[user.id]
        # Pick 2-3 random weekdays as leave days per user
        leave_count = rng.randint(2, 3)
        leave_candidates = workdays[2:-2] if len(workdays) > 6 else workdays
        leave_days = set(rng.sample(leave_candidates, k=min(leave_count, len(leave_candidates))))

        # Record LeavePlan rows for those historical leaves + 1 upcoming leave for Leave Tracker
        for l_day in sorted(leave_days):
            if (
                session.scalar(
                    select(LeavePlan.id).where(
                        LeavePlan.user_id == user.id,
                        LeavePlan.start_date <= l_day,
                        LeavePlan.end_date >= l_day,
                    )
                )
                is None
            ):
                save_leave_plan(
                    session,
                    None,
                    user,
                    start_date=l_day,
                    end_date=l_day,
                    leave_type=rng.choice(("pto", "planned_leave", "sick")),
                    day_portion="full",
                    notes="Demo seeded leave day.",
                )
        upcoming = today + timedelta(days=4 + u_idx * 3)
        while upcoming.weekday() >= 5 or upcoming in holidays:
            upcoming += timedelta(days=1)
        if (
            session.scalar(
                select(LeavePlan.id).where(
                    LeavePlan.user_id == user.id,
                    LeavePlan.start_date <= upcoming,
                    LeavePlan.end_date >= upcoming,
                )
            )
            is None
        ):
            save_leave_plan(
                session,
                None,
                user,
                start_date=upcoming,
                end_date=upcoming + timedelta(days=1)
                if (upcoming + timedelta(days=1)).weekday() < 5
                else upcoming,
                leave_type="planned_leave",
                day_portion="half_am" if u_idx == 3 else "full",
                notes="Upcoming planned time off.",
            )

        for d_idx, day in enumerate(workdays):
            if (
                session.scalar(
                    select(DailyEntry.id).where(
                        DailyEntry.user_id == user.id, DailyEntry.work_date == day
                    )
                )
                is not None
            ):
                continue

            if day in leave_days:
                payload = parse_entry(
                    {
                        "work_date": day,
                        "job_function": user.job_title or "Automation Engineer",
                        "standard_capacity_hours": "8",
                        "leave_hours": "8",
                        "day_status": "on_leave",
                        "general_notes": "Planned leave.",
                        "works": [],
                    }
                )
                entry = save_entry(session, None, user, team_id, payload, submit=True).entry
                if (today - day).days > 7:
                    now_utc = datetime.now(UTC)
                    reviewer = manager if user.id == lead.id else lead
                    entry.status = "locked"
                    entry.reviewed_by_id = reviewer.id
                    entry.reviewed_at = now_utc
                else:
                    entry.status = "submitted"
                continue

            # Non-project hours mix (meetings, trainings, documentation/admin)
            non_project_day = rng.random() < 0.14
            meeting_h = (
                Decimal("1.5")
                if non_project_day
                else (Decimal("1.0") if rng.random() < 0.45 else Decimal("0"))
            )
            training_h = (
                Decimal("2.5")
                if non_project_day
                else (Decimal("1.5") if rng.random() < 0.15 else Decimal("0"))
            )
            admin_h = (
                Decimal("1.5")
                if non_project_day
                else (Decimal("0.5") if rng.random() < 0.25 else Decimal("0"))
            )
            non_proj_total = meeting_h + training_h + admin_h

            target_total = Decimal(rng.choice(("7.5", "8.0", "8.5")))
            remaining_project_h = max(Decimal("2.0"), target_total - non_proj_total)

            num_works = rng.randint(1, min(4, len(assigned)))
            chosen_projects = rng.sample(assigned, k=num_works)
            # Split remaining hours in 0.5h increments cleanly
            half_units = max(num_works, int(remaining_project_h * 2))
            splits = [1] * num_works
            for _ in range(half_units - num_works):
                splits[rng.randrange(num_works)] += 1

            works: list[dict[str, Any]] = []
            # Growth factor over 2 months so trend charts climb naturally
            week_factor = 1 + (d_idx // 5) * 0.12
            for p_idx, proj in enumerate(chosen_projects):
                act_code = rng.choice(test_act_codes)
                hrs = Decimal(splits[p_idx]) / 2
                proj_phases = phases_by_project.get(proj.id, [])
                work_dict: dict[str, Any] = {
                    "project_id": proj.id,
                    "phase_id": rng.choice(proj_phases).id if proj_phases else None,
                    "activity_type_id": activities[act_code],
                    "title": f"{proj.code} {act_code.replace('_', ' ')}",
                    "hours": str(hrs),
                    "status": "completed" if rng.random() < 0.75 else "in_progress",
                    "work_completed": f"Worked on {proj.name} ({act_code.replace('_', ' ')}).",
                }
                if act_code != "documentation":
                    cat_id = rng.choice(cat_pool)
                    exec_type = (
                        "automated"
                        if act_code in ("ui_automation", "api_automation", "automation_maintenance")
                        else "manual"
                    )
                    base_exec = int(rng.randint(8, 22) * week_factor)
                    failed = rng.randint(0, max(1, base_exec // 7))
                    blocked = 1 if rng.random() < 0.15 else 0
                    skipped = 1 if rng.random() < 0.1 and (failed + blocked + 1) < base_exec else 0
                    passed = max(0, base_exec - failed - blocked - skipped)
                    defects_raised = max(0, failed - (1 if rng.random() < 0.4 else 0))
                    defects_closed = min(defects_raised, rng.randint(0, defects_raised))
                    is_auto = exec_type == "automated"
                    work_dict["metrics"] = [
                        {
                            "testing_category_id": cat_id,
                            "execution_type": exec_type,
                            "planned": base_exec + rng.randint(0, 5),
                            "designed": base_exec + rng.randint(0, 4),
                            "reviewed": base_exec,
                            "automation_candidates": rng.randint(2, 6)
                            if not is_auto
                            else base_exec,
                            "automated": rng.randint(2, 6) if is_auto else 0,
                            "executed": base_exec,
                            "passed": passed,
                            "failed": failed,
                            "blocked": blocked,
                            "skipped": skipped,
                            "defects_raised": defects_raised,
                            "defects_retested": defects_closed,
                            "defects_closed": defects_closed,
                            "scripts_created": rng.randint(1, 4) if is_auto else 0,
                            "scripts_updated": rng.randint(0, 3) if is_auto else 0,
                            "scripts_executed": base_exec if is_auto else 0,
                        }
                    ]
                works.append(work_dict)

            is_recent_draft = day == workdays[-1] and u_idx == 2
            payload = parse_entry(
                {
                    "work_date": day,
                    "job_function": user.job_title or "Automation Engineer",
                    "standard_capacity_hours": "8",
                    "meeting_hours": str(meeting_h),
                    "training_hours": str(training_h),
                    "admin_hours": str(admin_h),
                    "day_status": "completed_as_planned",
                    "general_notes": "Meetings, training & documentation included."
                    if non_project_day
                    else None,
                    "works": works,
                }
            )
            entry = save_entry(
                session, None, user, team_id, payload, submit=not is_recent_draft
            ).entry
            if not is_recent_draft:
                age = (today - day).days
                now_utc = datetime.now(UTC)
                reviewer = manager if user.id == lead.id else lead
                if age > 14:
                    entry.status = "locked"
                    entry.reviewed_by_id = reviewer.id
                    entry.reviewed_at = now_utc
                elif age > 6:
                    entry.status = "reviewed"
                    entry.reviewed_by_id = reviewer.id
                    entry.reviewed_at = now_utc
    session.flush()


def _seed_snapshots_health_and_raid(
    session: Session,
    *,
    projects: list[Project],
    admin: User,
    lead: User,
    eng1: User,
    eng2: User,
    today: date,
) -> None:
    rng = random.SystemRandom()
    for p_idx, project in enumerate(projects):
        # Weekly progress snapshots over 6 weeks
        if (
            session.scalar(
                select(ProjectProgressSnapshot.id).where(
                    ProjectProgressSnapshot.project_id == project.id
                )
            )
            is None
        ):
            for w in range(6):
                snap_date = today - timedelta(days=(5 - w) * 7)
                planned_bp = min(10000, 1500 + w * 1100)
                drift = (p_idx % 3 - 1) * 450
                calc_bp = max(500, min(10000, planned_bp + drift))
                session.add(
                    ProjectProgressSnapshot(
                        project_id=project.id,
                        snapshot_date=snap_date,
                        planned_bp=planned_bp,
                        calculated_bp=calc_bp,
                        approved_bp=calc_bp,
                        schedule_variance_bp=calc_bp - planned_bp,
                        actual_effort_min=(w + 1) * 3200,
                        planned_effort_to_date_min=(w + 1) * 3600,
                        effort_variance_min=-400,
                        forecast_completion_date=project.planned_end_date,
                        accomplishments=f"Completed sprint {w + 1} milestones.",
                        created_by_id=lead.id,
                    )
                )

        # Health history
        if (
            session.scalar(
                select(ProjectHealthHistory.id).where(ProjectHealthHistory.project_id == project.id)
            )
            is None
        ):
            health_seq = (
                ("green", "amber", "green")
                if p_idx % 3 == 0
                else ("green", "amber")
                if p_idx % 3 == 1
                else ("amber", "red")
            )
            for h_idx, h_val in enumerate(health_seq):
                session.add(
                    ProjectHealthHistory(
                        project_id=project.id,
                        as_of_date=today - timedelta(days=(len(health_seq) - h_idx) * 14),
                        calculated_health=h_val,
                        effective_health=h_val,
                        is_override=False,
                        triggered_rules="[]",
                        trigger_source="manual",
                        created_by_id=lead.id,
                    )
                )
            project.current_health = health_seq[-1]

        # Deliberate RAID distribution so most project dashboards have data while
        # one project (index 11) stays empty to keep the empty-state UI exercisable.
        # Risks: 9 projects; actions: 8; blockers: 4; dependencies: 4.
        if (
            session.scalar(select(Risk.id).where(Risk.project_id == project.id)) is None
            and p_idx % 5 != 1
        ):
            save_risk(
                session,
                None,
                lead,
                RiskInput(
                    project_id=project.id,
                    title=f"{project.code} test environment instability",
                    probability=rng.randint(2, 4),
                    impact=rng.randint(2, 5),
                    owner_id=lead.id,
                    identified_date=today - timedelta(days=20),
                    target_date=today + timedelta(days=10 + p_idx),
                    status="open" if p_idx % 2 == 0 else "monitoring",
                ),
            )
        if (
            session.scalar(select(ActionItem.id).where(ActionItem.project_id == project.id)) is None
            and p_idx % 4 != 2
            and p_idx != 11
        ):
            assigned_dt = today - timedelta(days=10)
            is_done = p_idx % 3 == 0
            save_action(
                session,
                None,
                lead,
                ActionInput(
                    project_id=project.id,
                    description=f"Stabilize flaky suite in {project.code}",
                    owner_id=eng1.id if p_idx % 2 == 0 else eng2.id,
                    priority="high" if p_idx % 2 == 0 else "medium",
                    assigned_date=assigned_dt,
                    due_date=today + timedelta(days=5 - (p_idx % 4) * 3),
                    status="done" if is_done else "open",
                    completion_date=today - timedelta(days=1) if is_done else None,
                ),
            )
        if (
            session.scalar(select(Blocker.id).where(Blocker.project_id == project.id)) is None
            and p_idx % 3 == 0
        ):
            save_blocker(
                session,
                None,
                lead,
                BlockerInput(
                    project_id=project.id,
                    title=f"{project.code} staging credentials pending",
                    severity="high" if p_idx == 0 else "medium",
                    owner_id=admin.id,
                    identified_date=today - timedelta(days=7),
                    target_resolution_date=today + timedelta(days=4),
                    status="open",
                ),
            )
        if (
            session.scalar(select(Dependency.id).where(Dependency.project_id == project.id)) is None
            and p_idx % 3 == 1
        ):
            external = p_idx % 2 == 1
            save_dependency(
                session,
                None,
                lead,
                DependencyInput(
                    project_id=project.id,
                    dependency_type="vendor" if external else "environment",
                    is_external=external,
                    owner_id=None if external else lead.id,
                    owner_text="External vendor integration team" if external else None,
                    description=f"{project.code} external interface availability",
                    required_by_date=today + timedelta(days=15 + p_idx),
                    status="open" if p_idx % 2 == 0 else "in_progress",
                    impact_if_delayed=(
                        "Blocks end-to-end validation until the dependency is resolved."
                    ),
                ),
            )
        # Flush snapshots/RAID so health-v2 evaluates against the seeded state.
        session.flush()
        health_service.assess_health(
            session, None, lead, project, as_of=today, trigger_source="manual"
        )

    # Sample Failed-Test Follow-up linked to a failed metric on the demo projects
    demo_project_ids = [p.id for p in projects]
    if (
        session.scalar(
            select(FailureFollowUp.id).where(FailureFollowUp.project_id.in_(demo_project_ids))
        )
        is None
    ):
        metric = session.scalar(
            select(TestMetricEntry)
            .where(TestMetricEntry.failed > 0)
            .order_by(TestMetricEntry.id.desc())
        )
        if metric is not None:
            work = metric.work_entry
            save_followup(
                session,
                None,
                eng1,
                FollowUpInput(
                    failure_summary=(
                        "Investigate intermittent assertion mismatch in automated suite."
                    ),
                    project_id=work.project_id,
                    daily_entry_id=work.daily_entry_id,
                    work_entry_id=work.id,
                    metric_id=metric.id,
                    affected_tests=metric.failed,
                    failure_category="product_defect_suspected",
                    root_cause_status="under_investigation",
                    review_status="review",
                    review_owner_id=lead.id,
                    action_owner_id=eng1.id,
                    target_review_date=today + timedelta(days=2),
                    target_review_time=time(17, 0),
                    priority="high",
                ),
            )


def _backfill_work_phases(session: Session) -> None:
    """Give legacy/demo work rows a phase without resetting the database."""
    phases: dict[int, list[ProjectPhase]] = {}
    for phase in session.scalars(
        select(ProjectPhase).order_by(ProjectPhase.project_id, ProjectPhase.sequence)
    ).all():
        phases.setdefault(phase.project_id, []).append(phase)
    for work in session.scalars(
        select(ProjectWorkEntry).where(ProjectWorkEntry.phase_id.is_(None))
    ).all():
        options = phases.get(work.project_id, [])
        if options:
            work.phase_id = options[work.id % len(options)].id


def seed_demo_data(session: Session, today: date | None = None) -> dict[str, Any]:
    """Populate 5 demo users, 12 projects, and 2 months of weekday activity."""
    today = today or local_today()
    pw_hash = passwords.hash_password(DEMO_PASSWORD)
    admin, _ = accounts.ensure_admin(session, initial_password=DEMO_PASSWORD)
    if admin.credential is not None:
        admin.credential.must_change_password = False
    team = default_team(session)

    users_by_role: dict[str, User] = {}
    for uname, dname, email, role_code in DEMO_USERS:
        users_by_role[uname] = _ensure_demo_user(
            session,
            username=uname,
            display_name=dname,
            email=email,
            role_code=role_code,
            password_hash=pw_hash,
            team_id=team.id,
        )

    lead = users_by_role["demo.lead"]
    eng1 = users_by_role["demo.eng1"]
    eng2 = users_by_role["demo.eng2"]
    manager = users_by_role["demo.manager"]
    team.lead_user_id = team.lead_user_id or lead.id
    team.manager_user_id = team.manager_user_id or manager.id

    projects, user_projects = _ensure_projects(session, admin, lead, users_by_role, today)
    holidays = _ensure_holidays(session, today)
    _seed_entries(
        session,
        users=[eng1, eng2, lead, manager],
        lead=lead,
        manager=manager,
        user_projects=user_projects,
        holidays=holidays,
        team_id=team.id,
        today=today,
    )
    _backfill_work_phases(session)
    _seed_snapshots_health_and_raid(
        session,
        projects=projects,
        admin=admin,
        lead=lead,
        eng1=eng1,
        eng2=eng2,
        today=today,
    )
    session.flush()
    return {
        "password": DEMO_PASSWORD,
        "users": [admin.username, *(email for _, _, email, _ in DEMO_USERS)],
        "projects": len(projects),
    }

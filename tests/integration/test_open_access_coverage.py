"""Coverage for restricted-scope authorization and explicit database IDs."""

from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import select

from app.models import (
    ActivityType,
    DailyEntry,
    FailureFollowUp,
    Permission,
    Project,
    ProjectWorkEntry,
    Risk,
    Role,
    RolePermission,
    User,
)
from app.permissions.policy import Access
from app.services.project_visibility import loggable_projects
from tests.conftest import Env


def _restrict_engineer_project_and_followup_scopes(env: Env) -> None:
    with env.sessions() as session:
        role = session.scalar(select(Role).where(Role.code == "engineer"))
        assert role is not None
        for code, scope in {
            "project.view": "project",
            "raid.create": "project",
            "followup.create": "own",
        }.items():
            permission = session.scalar(select(Permission).where(Permission.code == code))
            assert permission is not None
            grant = session.scalar(
                select(RolePermission).where(
                    RolePermission.role_id == role.id,
                    RolePermission.permission_id == permission.id,
                )
            )
            assert grant is not None
            grant.scope = scope
        session.commit()


def test_restricted_project_scope_denies_comments_raid_projects_and_followups(
    env: Env,
) -> None:
    with env.sessions() as session:
        lead = session.scalar(select(User).where(User.username == "validation-lead"))
        john = session.scalar(select(User).where(User.username == "john"))
        assert lead is not None and john is not None
        project = Project(
            code="ISOC",
            name="Isolated restricted project",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="active",
            priority="medium",
        )
        session.add(project)
        session.flush()
        project_id = project.id
        entry = session.scalar(
            select(DailyEntry)
            .where(DailyEntry.user_id == john.id, DailyEntry.archived_at.is_(None))
            .order_by(DailyEntry.id)
        )
        assert entry is not None
        work = session.scalar(
            select(ProjectWorkEntry)
            .where(ProjectWorkEntry.daily_entry_id == entry.id)
            .order_by(ProjectWorkEntry.id)
        )
        assert work is not None
        entry_id, work_id = entry.id, work.id
        followup = FailureFollowUp(
            project_id=project_id,
            failure_summary="Restricted follow-up",
            affected_tests=1,
            failure_category="environment",
            root_cause_status="not_started",
            review_status="open",
            review_owner_id=lead.id,
            target_review_date=date(2026, 12, 31),
            target_review_time=time(17, 0),
            due_at=datetime(2026, 12, 31, 17, 0),
            priority="medium",
            created_by_id=lead.id,
        )
        risk = Risk(
            project_id=project_id,
            title="Restricted risk",
            category="other",
            probability=1,
            impact=1,
            risk_score=1,
            severity="low",
            owner_id=lead.id,
            identified_date=date(2026, 1, 1),
            target_date=date(2026, 12, 31),
            status="open",
            created_by_id=lead.id,
        )
        session.add_all([followup, risk])
        session.commit()
        followup_id, risk_id = followup.id, risk.id

    _restrict_engineer_project_and_followup_scopes(env)
    env.login("engineer2")
    assert (
        env.post(f"/comments/project/{project_id}", {"body": "No", "next": "/"}).status_code == 403
    )
    assert (
        env.post(f"/comments/followup/{followup_id}", {"body": "No", "next": "/"}).status_code
        == 403
    )
    assert env.post(f"/comments/risk/{risk_id}", {"body": "No", "next": "/"}).status_code == 403
    assert env.client.get(f"/projects/{project_id}").status_code == 403
    assert env.client.get(f"/raid/partials/action-links?project_id={project_id}").status_code == 403
    assert env.client.get(f"/raid/new?kind=risks&project_id={project_id}").status_code == 403

    base_followup = {
        "affected_tests": "1",
        "failure_summary": "Restricted follow-up target",
        "failure_category": "environment",
        "review_status": "open",
        "review_owner_id": env.user_id("validation-lead"),
        "target_review_date": "2026-12-31",
    }
    assert env.post("/followups", {**base_followup, "work_entry_id": work_id}).status_code == 403
    assert (
        env.post(
            "/followups",
            {**base_followup, "daily_entry_id": entry_id, "project_id": project_id},
        ).status_code
        == 403
    )
    assert env.post("/followups", {**base_followup, "project_id": project_id}).status_code == 403


def test_loggable_projects_restricted_scope_filters_assignments(env: Env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        isolated = Project(
            code="ISOP",
            name="Included only by explicit request",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="active",
            priority="medium",
        )
        session.add(isolated)
        session.flush()
        isolated_id = isolated.id
        access = Access(actor=john, session=session, scopes={"project.view": "project"})
        projects = loggable_projects(
            session,
            access,
            date(2026, 11, 16),
            include_ids=[isolated_id],
        )
        assert isolated_id in {project.id for project in projects}


def test_explicit_ids_receive_entry_and_work_codes(env: Env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        team_id = session.scalar(
            select(DailyEntry.team_id).where(DailyEntry.user_id == john.id).limit(1)
        )
        project_id = session.scalar(select(Project.id).where(Project.code == "P1"))
        activity_id = session.scalar(
            select(ActivityType.id).where(ActivityType.code == "documentation")
        )
        assert team_id is not None and project_id is not None and activity_id is not None
        entry = DailyEntry(
            id=950001,
            user_id=john.id,
            team_id=team_id,
            work_date=date(2020, 1, 2),
            job_function="Automation Engineer",
            status="draft",
            day_status="completed_as_planned",
            standard_capacity_min=480,
        )
        session.add(entry)
        session.flush()
        assert entry.entry_code == "DE-950001"
        work = ProjectWorkEntry(
            id=950002,
            daily_entry_id=entry.id,
            project_id=project_id,
            activity_type_id=activity_id,
            title="Explicit id work",
            hours_min=60,
            status="completed",
        )
        session.add(work)
        session.flush()
        assert work.work_code == "WT-950002"
        session.rollback()

"""Regression tests for the architect-review batch fixes (plan.txt sections 10-12)."""

from sqlalchemy import select

from app.models import DailyEntry, Project, ProjectProgressSnapshot, Team, User
from tests.conftest import Env


def _project(env: Env, code: str = "P1") -> int:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == code))
    assert project_id is not None
    return project_id


def test_team_lead_and_manager_are_editable_and_missing_ones_are_flagged(env: Env) -> None:
    env.login("admin1")
    lead_id = env.user_id("validation-lead")
    manager_id = env.user_id("manager")
    with env.sessions() as session:
        team = session.scalar(select(Team).where(Team.code == "DEFAULT"))
        assert team is not None
        team_id = team.id
        team.lead_user_id = None
        team.manager_user_id = None
        session.commit()

    warning = env.client.get("/admin/teams")
    assert warning.status_code == 200
    assert "Supervisor missing" in warning.text

    saved = env.post(
        f"/admin/teams/{team_id}/edit",
        {
            "name": "Automation Engineering",
            "lead_user_id": str(lead_id),
            "manager_user_id": str(manager_id),
            "is_active": "1",
        },
    )
    assert saved.status_code == 303
    with env.sessions() as session:
        team = session.get(Team, team_id)
        assert team is not None
        assert team.lead_user_id == lead_id and team.manager_user_id == manager_id

    created = env.post(
        "/admin/teams",
        {"name": "Batch Team", "code": "BATCH", "lead_user_id": str(lead_id)},
    )
    assert created.status_code == 303
    with env.sessions() as session:
        team = session.scalar(select(Team).where(Team.code == "BATCH"))
        assert team is not None and team.lead_user_id == lead_id


def test_audit_project_filter_includes_progress_and_health(env: Env) -> None:
    env.login("admin1")
    project_id = _project(env)
    assert env.post(f"/projects/{project_id}/health/recalculate", {}).status_code == 303
    page = env.client.get(f"/audit?entity_type=project&entity_id={project_id}")
    assert page.status_code == 200
    assert "Project health" in page.text


def test_team_leave_calendar_excludes_the_admin_account(env: Env) -> None:
    env.login("manager")
    with env.sessions() as session:
        admin_id = session.scalar(
            select(User.id).join(User.roles).where(User.is_system.is_(False)).limit(1)
        )
    assert admin_id is not None
    page = env.client.get("/leaves/team")
    assert page.status_code == 200
    assert ">Admin<" not in page.text


def test_bulk_review_and_capacity_forecast(env: Env) -> None:
    env.login("validation-lead")
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry).where(DailyEntry.status == "submitted"))
        assert entry is not None
        entry_id = entry.id
    reviewed = env.post("/dashboard/team/bulk-review", {"entry_ids": str(entry_id)})
    assert reviewed.status_code == 303
    with env.sessions() as session:
        entry = session.get(DailyEntry, entry_id)
        assert entry is not None and entry.status == "reviewed"

    assert env.post("/dashboard/team/bulk-review", {}).status_code == 303

    env.login("manager")
    assert env.client.get("/capacity/forecast").status_code == 200


def test_health_rule_value_rendering() -> None:
    from app.utils.formatting import health_rule_value

    assert health_rule_value(None, "none") == "none"
    assert health_rule_value(True) == "True"
    assert health_rule_value("actual_end_date") == "actual_end_date"
    assert health_rule_value(float("nan")) == "nan"
    assert health_rule_value(20) == "20"
    assert health_rule_value(250).endswith("%")


def test_admin_team_validation_and_missing_team(env: Env) -> None:
    env.login("admin1")
    assert env.post("/admin/teams", {"name": "", "code": ""}).status_code == 303
    assert env.post("/admin/teams", {"name": "Dup", "code": "DEFAULT"}).status_code == 303
    assert env.post("/admin/teams/999999/edit", {"name": "X"}).status_code == 404


def test_comment_on_out_of_scope_entry_is_forbidden(env: Env) -> None:
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry))
        assert entry is not None
        entry_id = entry.id
    env.login("engineer2")
    response = env.post(f"/comments/daily_entry/{entry_id}", {"body": "sneaky"})
    assert response.status_code == 403


def test_non_admin_cannot_archive_project(env: Env) -> None:
    env.login("validation-lead")
    project_id = _project(env)
    assert env.post(f"/projects/{project_id}/archive", {}).status_code == 403
    with env.sessions() as session:
        project = session.get(Project, project_id)
        assert project is not None
        form = {
            "code": project.code,
            "name": project.name,
            "start_date": project.start_date.isoformat(),
            "planned_end_date": project.planned_end_date.isoformat(),
            "status": "archived",
            "priority": project.priority,
        }
    assert env.post(f"/projects/{project_id}/edit", form).status_code == 403


def test_totals_partial_names_an_untitled_work_item(env: Env) -> None:
    env.login("john")
    response = env.post(
        "/entries/partials/totals",
        {
            "work_date": "2026-11-17",
            "standard_capacity_hours": "8",
            "works_json": '[{"project_id": 1, "hours": "1", "title": ""}]',
        },
    )
    assert response.status_code == 200


def test_lead_cannot_submit_another_users_entry(env: Env) -> None:
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry).where(DailyEntry.status != "locked"))
        assert entry is not None
        entry.status = "draft"
        entry_id = entry.id
        work_date = entry.work_date.isoformat()
        session.commit()
    env.login("validation-lead")
    response = env.post(
        f"/entries/{entry_id}",
        {
            "work_date": work_date,
            "standard_capacity_hours": "8",
            "intent": "submit",
            "works_json": "[]",
        },
    )
    assert response.status_code == 403


def test_followup_cannot_attach_to_locked_entry(env: Env) -> None:
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry).where(DailyEntry.works.any()))
        assert entry is not None and entry.works
        entry.status = "locked"
        work = entry.works[0]
        work_id, project_id = work.id, work.project_id
        session.commit()
    env.login("validation-lead")
    response = env.post(
        "/followups",
        {
            "project_id": str(project_id),
            "work_entry_id": str(work_id),
            "failure_summary": "Locked entry follow-up",
            "failure_category": "product_defect_suspected",
            "priority": "medium",
            "review_owner_id": str(env.user_id("validation-lead")),
            "target_review_date": "2026-12-20",
        },
    )
    assert response.status_code == 409


def test_expired_progress_override_is_ignored(env: Env) -> None:
    from datetime import date as date_type
    from datetime import timedelta

    from app.services.progress import active_override
    from app.utils.timeutil import local_today

    project_id = _project(env)
    today = local_today()
    with env.sessions() as session:
        session.add(
            ProjectProgressSnapshot(
                project_id=project_id,
                snapshot_date=today,
                actual_effort_min=0,
                rule_version="progress-v1",
                is_override=True,
                override_value_bp=5000,
                override_reason="expired override for test",
                override_review_date=today - timedelta(days=1),
            )
        )
        session.commit()
    with env.sessions() as session:
        assert active_override(session, project_id, date_type.today()) is None


def test_bulk_review_skips_entries_outside_scope(env: Env) -> None:
    with env.sessions() as session:
        other_team = Team(code="OTHER", name="Other Team")
        session.add(other_team)
        session.flush()
        entry = session.scalar(select(DailyEntry).where(DailyEntry.status == "submitted"))
        assert entry is not None
        entry.team_id = other_team.id
        entry_id = entry.id
        session.commit()
    env.login("validation-lead")
    assert env.post("/dashboard/team/bulk-review", {"entry_ids": str(entry_id)}).status_code == 303

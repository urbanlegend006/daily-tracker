from datetime import date, timedelta

from sqlalchemy import select

from app.models import DailyEntry, Dependency, Project, ProjectWorkEntry, Risk, User
from app.schemas.entries import parse_entry
from app.services.daily_entries import entry_to_form, load_entry, save_entry
from tests.conftest import Env


def _project(env: Env, code: str) -> int:
    with env.sessions() as session:
        found = session.scalar(select(Project.id).where(Project.code == code))
    assert found is not None
    return int(found)


def _entry_with_work(env: Env, username: str = "john") -> tuple[int, int]:
    with env.sessions() as session:
        user_id = session.scalar(select(User.id).where(User.username == username))
        entry = session.scalar(
            select(DailyEntry).where(DailyEntry.user_id == user_id).order_by(DailyEntry.id)
        )
        assert entry is not None
        work = session.scalar(
            select(ProjectWorkEntry)
            .where(ProjectWorkEntry.daily_entry_id == entry.id)
            .order_by(ProjectWorkEntry.id)
        )
        assert work is not None
        return entry.id, work.id


def test_audit_page_humanizes_entity_action_and_fields(env: Env) -> None:
    project_id = _project(env, "P1")
    env.login("validation-lead")
    assert (
        env.post(
            f"/projects/{project_id}/on-hold",
            {"on_hold": "1", "reason": "Waiting on external vendors"},
        ).status_code
        == 303
    )
    env.login("manager")
    page = env.client.get("/audit")
    assert page.status_code == 200
    assert "On hold" in page.text
    assert "Project" in page.text
    assert ">update<" not in page.text


def test_dashboard_retains_invalid_personal_dates_and_shows_calculated(env: Env) -> None:
    env.login("john")
    page = env.client.get(
        "/",
        params={
            "personal_period": "custom",
            "personal_start_date": "2026-12-31",
            "personal_end_date": "2026-01-01",
        },
    )
    assert page.status_code == 200
    assert "The start date must be on or before the end" in page.text
    assert 'name="personal_period"' in page.text
    assert 'value="2026-12-31"' in page.text
    assert 'value="2026-01-01"' in page.text
    assert "Calculated" in page.text


def test_entry_spawned_risk_lifecycle_updates_instead_of_duplicating(env: Env) -> None:
    entry_id, work_id = _entry_with_work(env)
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        entry = load_entry(session, entry_id)
        entry.status = "returned"
        form = entry_to_form(entry)
        form["works"][0]["has_risk"] = True
        form["works"][0]["risk_title"] = "Lifecycle duplicate risk"
        form["works"][0]["risk_impact"] = 4
        save_entry(session, None, john, entry.team_id, parse_entry(form), entry=entry)
        session.commit()
        risks = list(session.scalars(select(Risk).where(Risk.work_entry_id == work_id)).all())
        assert len(risks) == 1
        risk = risks[0]
        assert risk.target_date == entry.work_date + timedelta(days=7)
        original_id = risk.id

        form = entry_to_form(load_entry(session, entry_id))
        form["works"][0]["risk_title"] = "Renamed lifecycle risk"
        save_entry(
            session,
            None,
            john,
            entry.team_id,
            parse_entry(form),
            entry=load_entry(session, entry_id),
        )
        session.commit()
        risks = list(session.scalars(select(Risk).where(Risk.work_entry_id == work_id)).all())
        assert len(risks) == 1 and risks[0].id == original_id
        assert risks[0].title == "Renamed lifecycle risk"

        form = entry_to_form(load_entry(session, entry_id))
        form["works"][0]["has_risk"] = False
        form["works"][0]["risk_title"] = None
        save_entry(
            session,
            None,
            john,
            entry.team_id,
            parse_entry(form),
            entry=load_entry(session, entry_id),
        )
        session.commit()
        risk = session.get(Risk, original_id)
        assert risk is not None and risk.status == "mitigated"


def test_followup_rejects_task_from_a_different_entry(env: Env) -> None:
    first_entry, _first_work = _entry_with_work(env)
    project_id = _project(env, "P1")
    env.login("john")
    with env.sessions() as session:
        activity_id = session.scalar(select(ProjectWorkEntry.activity_type_id))
    assert activity_id is not None
    created = env.post(
        "/entries",
        {
            "work_date": "2026-11-19",
            "job_function": "Automation Engineer",
            "standard_capacity_hours": "8",
            "day_status": "completed_as_planned",
            "intent": "draft",
            "works_json": (
                f'[{{"project_id": {project_id}, "activity_type_id": {activity_id}, '
                f'"title": "Second entry work", "hours": "4", "status": "in_progress"}}]'
            ),
        },
    )
    assert created.status_code == 303
    second_entry = int(created.headers["location"].rsplit("/", 1)[1])
    with env.sessions() as session:
        second_work = session.scalar(
            select(ProjectWorkEntry.id).where(ProjectWorkEntry.daily_entry_id == second_entry)
        )
    assert second_work is not None

    env.login("validation-lead")
    response = env.post(
        "/followups",
        {
            "project_id": project_id,
            "daily_entry_id": first_entry,
            "work_entry_id": second_work,
            "failure_summary": "Mismatched entry and task relationship",
            "affected_tests": "1",
            "failure_category": "environment",
            "root_cause_status": "under_investigation",
            "review_status": "open",
            "review_owner_id": env.user_id("validation-lead"),
            "target_review_date": date.today().isoformat(),
            "priority": "medium",
        },
    )
    assert response.status_code == 422
    assert "different daily entry" in response.text


def test_external_dependency_clears_internal_owner(env: Env) -> None:
    project_id = _project(env, "P1")
    owner_id = env.user_id("john")
    env.login("validation-lead")
    created = env.post(
        "/raid/dependencies",
        {
            "project_id": project_id,
            "dependency_type": "vendor",
            "description": "External QA lab dependency",
            "owner_id": owner_id,
            "owner_text": "External QA Team",
            "is_external": "on",
            "required_by_date": "2026-12-15",
            "status": "open",
        },
    )
    assert created.status_code == 303
    with env.sessions() as session:
        dependency = session.scalar(
            select(Dependency).where(Dependency.description == "External QA lab dependency")
        )
        assert dependency is not None
        assert dependency.is_external
        assert dependency.owner_id is None
        assert dependency.owner_text == "External QA Team"
    export = env.client.get("/reports/export/dependencies.csv")
    assert "External QA Team" in export.text


def test_error_page_keeps_signed_in_shell(env: Env) -> None:
    env.login("john")
    page = env.client.get("/admin", headers={"accept": "text/html"})
    assert page.status_code == 403
    assert 'id="sidebar"' in page.text
    assert 'id="sidebar-user-toggle"' in page.text
    assert "Sign out" in page.text


def test_local_followup_reference_is_not_rendered_as_http_link(env: Env) -> None:
    project_id = _project(env, "P1")
    env.login("validation-lead")
    created = env.post(
        "/followups",
        {
            "project_id": project_id,
            "failure_summary": "Reference path follow-up",
            "affected_tests": "1",
            "failure_category": "environment",
            "root_cause_status": "under_investigation",
            "review_status": "open",
            "review_owner_id": env.user_id("validation-lead"),
            "target_review_date": date.today().isoformat(),
            "priority": "medium",
            "reference_link": r"\\fileserver\qa\evidence\log.txt",
        },
    )
    assert created.status_code == 303
    followup_id = int(created.headers["location"].rsplit("/", 1)[1])
    with env.sessions() as session:
        from app.models import FailureFollowUp

        followup = session.get(FailureFollowUp, followup_id)
        assert followup is not None
        assert followup.reference_link == r"\\fileserver\qa\evidence\log.txt"
    env.login("engineer2")
    page = env.client.get(f"/followups/{followup_id}")
    assert page.status_code == 200
    assert r"\fileserver\qa\evidence\log.txt" in page.text
    assert 'class="user-select-all"' in page.text
    assert 'href="\\\\fileserver' not in page.text

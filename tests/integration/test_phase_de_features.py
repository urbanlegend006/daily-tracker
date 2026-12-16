"""Tests for Phase D/E: settings, phases, scheduler, leave sync, lookups, reminders."""

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from app import main
from app.models import (
    ActivityType,
    DailyEntry,
    JobFunction,
    LeavePlan,
    NonWorkingDay,
    Notification,
    Project,
    ProjectMilestone,
    ProjectPhase,
    User,
)
from app.services import app_settings
from app.services import dashboard as dashboard_service
from app.services import leaves as leave_service
from app.utils.timeutil import local_today, utc_now
from tests.conftest import Env


def _user_id(env: Env, username: str) -> int:
    return env.user_id(username)


def test_new_settings_defaults_and_admin_save(env: Env) -> None:
    with env.sessions() as session:
        settings = app_settings.load(session)
        assert settings.end_of_day_time == "22:00"
        assert settings.reportable_entry_statuses == ["submitted", "reviewed", "locked"]
    env.login("admin1")
    page = env.client.get("/admin/settings")
    assert page.status_code == 200
    assert "s-end_of_day_time" in page.text
    saved = env.post(
        "/admin/settings",
        {"end_of_day_time": "23:30", "reportable_entry_statuses": ["reviewed", "locked"]},
    )
    assert saved.status_code == 303
    with env.sessions() as session:
        settings = app_settings.load(session)
        assert settings.end_of_day_time == "23:30"
        assert settings.reportable_entry_statuses == ["locked", "reviewed"]
    bad = env.post("/admin/settings", {"end_of_day_time": "25:99"})
    assert bad.status_code == 422 and "valid time" in bad.text
    with pytest.raises(app_settings.DomainError):
        app_settings.coerce("reportable_entry_statuses", "bogus")


def test_phase_update_route(env: Env) -> None:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == "P1"))
        phase = session.scalar(select(ProjectPhase).where(ProjectPhase.project_id == project_id))
        assert phase is not None
        phase_id = phase.id
    env.login("admin1")
    ok = env.post(
        f"/projects/{project_id}/phases/{phase_id}",
        {"progress_pct": "40", "status": "in_progress", "actual_start_date": "2026-11-01"},
    )
    assert ok.status_code == 303
    with env.sessions() as session:
        phase = session.get(ProjectPhase, phase_id)
        assert phase is not None
        assert phase.progress_bp == 4000 and phase.status == "in_progress"
    assert (
        env.post(f"/projects/{project_id}/phases/{phase_id}", {"status": "bogus"}).status_code
        == 303
    )
    assert (
        env.post(
            f"/projects/{project_id}/phases/{phase_id}",
            {"actual_start_date": "2026-12-05", "actual_end_date": "2026-12-01"},
        ).status_code
        == 303
    )
    assert (
        env.post(f"/projects/{project_id}/phases/999999", {"status": "completed"}).status_code
        == 404
    )
    env.login("engineer2")
    assert (
        env.post(f"/projects/{project_id}/phases/{phase_id}", {"status": "completed"}).status_code
        == 403
    )


def test_scheduler_helpers(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import cli

    fixed = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)
    monkeypatch.setattr(main, "local_now", lambda: fixed)
    seconds = main._seconds_until_next_run()
    assert 0 < seconds <= 24 * 3600

    monkeypatch.setattr(cli, "create_backup", lambda label="": None)
    monkeypatch.setattr("app.services.health.assess_health", lambda *a, **k: None)
    main._scheduled_maintenance()

    def failing_backup(label: str = "") -> None:
        raise RuntimeError("backup failed")

    monkeypatch.setattr(cli, "create_backup", failing_backup)
    main._scheduled_maintenance()

    @contextmanager
    def broken_scope() -> Any:
        raise RuntimeError("db failed")
        yield

    monkeypatch.setattr(main, "_session_scope", broken_scope)
    main._scheduled_maintenance()


def test_scheduler_loop_runs_maintenance(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []

    async def fake_sleep(seconds: float) -> None:
        calls.append(seconds)

    async def fake_thread(fn: Any, *args: Any, **kwargs: Any) -> None:
        calls.append(fn)
        raise asyncio.CancelledError

    monkeypatch.setattr(main.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(main, "run_in_threadpool", fake_thread)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(main._scheduler_loop())
    assert main._scheduled_maintenance in calls


def test_leave_and_holiday_defaults(env: Env) -> None:
    today = local_today()
    work_date = today + timedelta(days=10)
    with env.sessions() as session:
        john_id = _user_id(env, "john")
        session.add(NonWorkingDay(work_date=work_date + timedelta(days=1), label="Test Holiday"))
        session.add(
            LeavePlan(
                user_id=john_id,
                start_date=work_date,
                end_date=work_date + timedelta(days=2),
                leave_type="planned_leave",
                day_portion="full",
            )
        )
        session.add(
            LeavePlan(
                user_id=john_id,
                start_date=work_date + timedelta(days=5),
                end_date=work_date + timedelta(days=5),
                leave_type="pto",
                day_portion="half_am",
            )
        )
        session.add(
            LeavePlan(
                user_id=john_id,
                start_date=work_date + timedelta(days=6),
                end_date=work_date + timedelta(days=6),
                leave_type="pto",
                day_portion="half_pm",
            )
        )
        session.commit()
        assert leave_service.day_defaults(session, john_id, work_date + timedelta(days=1), "8") == {
            "holiday_hours": "8",
            "day_status": "on_leave",
        }
        assert leave_service.day_defaults(session, john_id, work_date, "8") == {
            "leave_hours": "8",
            "day_status": "on_leave",
        }
        assert leave_service.day_defaults(session, john_id, work_date + timedelta(days=5), "8") == {
            "leave_hours": "4"
        }
        assert leave_service.day_defaults(session, john_id, work_date + timedelta(days=6), "8") == {
            "leave_hours": "4"
        }
        assert (
            leave_service.day_defaults(session, john_id, work_date + timedelta(days=30), "8") == {}
        )
        pairs = dashboard_service._leave_pairs(
            session, [john_id], work_date, work_date + timedelta(days=3)
        )
        assert (john_id, work_date) in pairs and (john_id, work_date + timedelta(days=2)) in pairs
        assert dashboard_service._leave_pairs(session, [], work_date, work_date) == set()


def test_entry_reminder_and_banner(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    class FixedNow(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "FixedNow":
            return cls(2026, 12, 16, 23, 0)

    monkeypatch.setattr(dashboard_service, "local_now", lambda: FixedNow.now())
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        reminder = dashboard_service.entry_reminder(session, john)
        assert reminder is not None and reminder["today_due"] is True
    env.login("john")
    page = env.client.get("/")
    assert "Missing daily entr" in page.text
    assert "Today's entry is still missing" in page.text

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        session.add(
            LeavePlan(
                user_id=john.id,
                start_date=FixedNow.now().date() - timedelta(days=7),
                end_date=FixedNow.now().date(),
                leave_type="planned_leave",
                day_portion="full",
            )
        )
        session.commit()
        assert dashboard_service.entry_reminder(session, john) is None


def test_new_entry_prefills_leave_and_holiday(env: Env) -> None:
    today = local_today()
    leave_day = today + timedelta(days=20)
    holiday = today + timedelta(days=22)
    with env.sessions() as session:
        john_id = _user_id(env, "john")
        session.add(
            LeavePlan(
                user_id=john_id,
                start_date=leave_day,
                end_date=leave_day,
                leave_type="planned_leave",
                day_portion="full",
            )
        )
        session.add(NonWorkingDay(work_date=holiday, label="Test Holiday"))
        session.commit()
    env.login("john")
    page = env.client.get(f"/entries/new?work_date={leave_day.isoformat()}")
    assert page.status_code == 200 and "on_leave" in page.text
    page = env.client.get(f"/entries/new?work_date={holiday.isoformat()}")
    assert page.status_code == 200


def test_prune_read_notifications(env: Env) -> None:
    from app.services.notifications import prune_read_notifications

    with env.sessions() as session:
        user_id = _user_id(env, "john")
        old = utc_now() - timedelta(days=200)
        base: dict[str, Any] = {
            "recipient_user_id": user_id,
            "category": "comment",
            "entity_type": "daily_entry",
            "entity_id": 1,
            "title": "t",
            "summary": "",
            "link_url": "/",
        }
        session.add_all(
            [
                Notification(**base, is_read=True, read_at=old),
                Notification(**base, is_read=True, read_at=utc_now()),
                Notification(**base, is_read=False),
                Notification(**base, is_read=True, read_at=None),
            ]
        )
        session.commit()
        assert prune_read_notifications(session) == 1
        session.commit()
        assert session.scalar(select(Notification.id).where(Notification.is_read.is_(False)))


def test_job_function_lookup_crud_and_entry_options(env: Env) -> None:
    env.login("admin1")
    page = env.client.get("/admin/lookups/job-functions")
    assert page.status_code == 200 and "Automation Engineer" in page.text
    created = env.post(
        "/admin/lookups/job-functions",
        {"code": "qa_analyst", "label": "QA Analyst", "sort_order": "9", "is_active": "on"},
    )
    assert created.status_code == 303
    with env.sessions() as session:
        assert session.scalar(select(JobFunction.id).where(JobFunction.code == "qa_analyst"))
    env.login("john")
    form = env.client.get("/entries/new?work_date=2026-11-17")
    assert "QA Analyst" in form.text
    saved = env.post(
        "/entries",
        {
            "work_date": "2026-11-17",
            "job_function": "QA Analyst",
            "standard_capacity_hours": "8",
            "day_status": "completed_as_planned",
            "works_json": "[]",
            "intent": "draft",
        },
    )
    assert saved.status_code == 303, saved.text.replace("\n", " ")[-2500:]


def test_request_history_tabs(env: Env) -> None:
    env.login("manager")
    assert env.client.get("/roles/request?view=pending").status_code == 200
    assert env.client.get("/roles/request?view=resolved").status_code == 200
    assert env.client.get("/project-requests?view=pending").status_code == 200
    assert env.client.get("/project-requests?view=resolved").status_code == 200


def _draft_body(env: Env, day: Any) -> dict[str, Any]:
    with env.sessions() as session:
        pid = session.scalar(select(Project.id).where(Project.code == "P1"))
        aid = session.scalar(select(ActivityType.id).where(ActivityType.code == "documentation"))
    return {
        "work_date": day.isoformat(),
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "works": [{"project_id": pid, "activity_type_id": aid, "title": "Week work", "hours": "2"}],
    }


def _free_weekday(env: Env, user_id: int) -> Any:
    from datetime import date

    with env.sessions() as session:
        taken = set(
            session.scalars(select(DailyEntry.work_date).where(DailyEntry.user_id == user_id)).all()
        )
    day = date(2026, 10, 5)
    today = local_today()
    while day <= today - timedelta(days=2):
        if day.weekday() < 5 and day not in taken:
            return day
        day += timedelta(days=1)
    raise AssertionError("no free weekday")


def test_first_run_checklist_and_review_sla(env: Env) -> None:
    env.login("admin1")
    page = env.client.get("/")
    assert page.status_code == 200
    assert 'id="first-steps"' in page.text and "Getting started" in page.text
    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin1"))
        assert admin is not None
        admin.mobile = "555-0100"
        session.commit()
        checklist = dashboard_service._first_run_checklist(session, admin)
        assert checklist["items"][0]["done"] is True
        assert checklist["complete"] is (checklist["remaining"] == 0)
    env.login("validation-lead")
    team_page = env.client.get("/")
    assert team_page.status_code == 200
    assert " d old" in team_page.text


def test_repeat_last_week_and_missing_source(env: Env) -> None:
    john_id = _user_id(env, "john")
    day = _free_weekday(env, john_id)
    env.login("john")
    created = env.client.post(
        "/api/v1/daily-entries",
        json=_draft_body(env, day),
        headers={"x-csrf-token": env.token()},
    )
    assert created.status_code == 201, created.text
    repeated = env.post(
        "/entries/copy", {"repeat": "last_week", "work_date": (day + timedelta(days=7)).isoformat()}
    )
    assert repeated.status_code == 303
    assert repeated.headers["location"].endswith("/edit")
    missing = env.post(
        "/entries/copy",
        {"repeat": "last_week", "work_date": (day + timedelta(days=70)).isoformat()},
    )
    assert missing.status_code == 303 and missing.headers["location"].startswith("/entries/new")
    bad_date = env.post("/entries/copy", {"repeat": "last_week", "work_date": "not-a-date"})
    assert bad_date.status_code == 303


def test_week_bulk_submit(env: Env) -> None:
    john_id = _user_id(env, "john")
    day = _free_weekday(env, john_id)
    env.login("john")
    created = env.client.post(
        "/api/v1/daily-entries",
        json=_draft_body(env, day),
        headers={"x-csrf-token": env.token()},
    )
    assert created.status_code == 201, created.text
    entry_id = created.json()["id"]
    week = env.client.get(f"/entries?week={day.isoformat()}")
    assert week.status_code == 200 and "Submit week drafts" in week.text
    result = env.post("/entries/week/submit", {"week": day.isoformat()})
    assert result.status_code == 303
    with env.sessions() as session:
        entry = session.get(DailyEntry, entry_id)
        assert entry is not None and entry.status == "submitted"
    empty = env.post("/entries/week/submit", {"week": "2026-01-05"})
    assert empty.status_code == 303
    bad_week = env.post("/entries/week/submit", {"week": "not-a-week"})
    assert bad_week.status_code == 303
    incomplete_day = day + timedelta(days=21)
    while incomplete_day.weekday() >= 5:
        incomplete_day += timedelta(days=1)
    incomplete = env.client.post(
        "/api/v1/daily-entries",
        json={
            "work_date": incomplete_day.isoformat(),
            "job_function": "Automation Engineer",
            "standard_capacity_hours": "8",
            "works": [],
        },
        headers={"x-csrf-token": env.token()},
    )
    assert incomplete.status_code == 201, incomplete.text
    skipped = env.post("/entries/week/submit", {"week": incomplete_day.isoformat()})
    assert skipped.status_code == 303
    with env.sessions() as session:
        still_draft = session.get(DailyEntry, incomplete.json()["id"])
        assert still_draft is not None and still_draft.status == "draft"


def test_project_dashboard_export_links(env: Env) -> None:
    project_id = env.session().scalar(select(Project.id).where(Project.code == "P1"))
    env.login("admin1")
    page = env.client.get(f"/projects/progress?project_id={project_id}")
    assert page.status_code == 200
    assert f"/reports/export/project-progress.csv?project_id={project_id}" in page.text
    exported = env.client.get("/reports/export/project-profile.csv")
    assert exported.status_code in {200, 404, 409, 422}
    csv_response = env.client.get(f"/reports/export/project-progress.csv?project_id={project_id}")
    assert csv_response.status_code == 200


def test_project_templates_onboarding(env: Env) -> None:
    from app.domain.choices import DEFAULT_PHASES
    from app.services.project_templates import apply_template, get_template, template_codes

    assert set(template_codes()) == {"standard", "validation", "migration"}
    assert get_template("unknown")["code"] == "standard"
    env.login("admin1")
    page = env.client.get("/projects/onboard")
    assert page.status_code == 200 and 'name="template"' in page.text
    created = env.post(
        "/projects/onboard",
        {
            "code": "TPL1",
            "name": "Validation Template Project",
            "status": "active",
            "priority": "medium",
            "start_date": "2026-12-01",
            "planned_end_date": "2026-12-31",
            "template": "validation",
        },
    )
    assert created.status_code == 303
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "TPL1"))
        assert project is not None
        names = session.scalars(
            select(ProjectPhase.name)
            .where(ProjectPhase.project_id == project.id)
            .order_by(ProjectPhase.sequence)
        ).all()
        assert names == get_template("validation")["phases"]
        milestones = session.scalars(
            select(ProjectMilestone).where(ProjectMilestone.project_id == project.id)
        ).all()
        assert len(milestones) == 4
        first = next(item for item in milestones if item.name == "Validation plan approved")
        assert first.planned_completion_date.isoformat() == "2026-12-05"
        assert first.phase_id is not None
    edit_page = env.client.get(f"/projects/{project.id}/edit")
    assert edit_page.status_code == 200 and 'id="f-template"' not in edit_page.text

    fallback = env.post(
        "/projects/onboard",
        {
            "code": "TPL2",
            "name": "Fallback Template Project",
            "status": "active",
            "priority": "medium",
            "start_date": "2026-12-01",
            "planned_end_date": "2026-12-31",
            "template": "no-such-template",
        },
    )
    assert fallback.status_code == 303
    with env.sessions() as session:
        project2 = session.scalar(select(Project).where(Project.code == "TPL2"))
        assert project2 is not None
        names2 = session.scalars(
            select(ProjectPhase.name)
            .where(ProjectPhase.project_id == project2.id)
            .order_by(ProjectPhase.sequence)
        ).all()
        assert names2 == list(DEFAULT_PHASES)
        assert (
            session.scalar(
                select(ProjectMilestone.id).where(ProjectMilestone.project_id == project2.id)
            )
            is None
        )
        apply_template(session, project2, "migration")
        session.commit()
        assert (
            session.scalar(
                select(ProjectMilestone.id).where(ProjectMilestone.project_id == project2.id)
            )
            is not None
        )

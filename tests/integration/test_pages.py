import re
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import AuditEvent, DailyEntry, FailureFollowUp, NonWorkingDay, Project, User
from app.permissions.policy import Access
from app.services import app_settings
from app.services.dashboard import PersonalFilters, working_days
from app.services.dashboard import personal as personal_dashboard
from app.services.progress import REPORTABLE_STATUSES
from app.utils.timeutil import local_today
from tests.conftest import Env

LEAKS = re.compile(r">\s*(None|NaN|nan|undefined|Infinity|null)\s*<")


def _ids(env: Env) -> dict[str, int]:
    with env.sessions() as session:
        john = session.scalar(select(User.id).where(User.username == "john"))
        return {
            "p1": session.scalar(select(Project.id).where(Project.code == "P1")) or 0,
            "entry": session.scalar(select(DailyEntry.id).where(DailyEntry.user_id == john)) or 0,
            "followup": session.scalar(select(FailureFollowUp.id)) or 0,
        }


def _check(env: Env, path: str, expected: int = 200) -> str:
    response = env.client.get(path, headers={"accept": "text/html"})
    assert response.status_code == expected, f"{path}: {response.status_code} {response.text[:500]}"
    assert not LEAKS.search(response.text), f"{path} leaks a raw null value"
    return response.text


COMMON = [
    "/",
    "/entries",
    "/entries/new?work_date=2026-11-20",
    "/search/activity",
    "/search/activity?work_date=2026-11-16&sort=engineer&page_size=10",
    "/projects",
    "/projects/progress",
    "/projects/progress?project_id={p1}",
    "/projects/progress?project_id={p1}&start_date=2026-11-01&end_date=2026-11-30",
    "/projects/{p1}",
    "/projects/{p1}?tab=team",
    "/projects/{p1}?tab=plan",
    "/projects/{p1}?tab=progress",
    "/projects/{p1}?tab=health",
    "/projects/{p1}?tab=raid",
    "/projects/{p1}?tab=activity",
    "/raid",
    "/raid?tab=blockers",
    "/raid?tab=dependencies",
    "/raid?tab=actions&overdue=yes",
    "/raid/new?kind=risks&project_id={p1}",
    "/raid/new?kind=actions&project_id={p1}",
    "/followups",
    "/followups/{followup}",
    "/reports",
    "/entries/{entry}",
]


@pytest.mark.parametrize("username", ["john", "validation-lead", "manager"])
def test_pages_render_for_each_role(env: Env, username: str) -> None:
    ids = _ids(env)
    env.login(username)
    for path in COMMON:
        _check(env, path.format(**ids))


def test_lead_and_manager_only_pages(env: Env) -> None:
    ids = _ids(env)
    env.login("validation-lead")
    _check(env, f"/projects/{ids['p1']}/edit")
    _check(env, "/followups/new?metric_id=1")
    env.login("manager")
    _check(env, "/capacity")
    _check(env, "/audit")
    text = _check(env, "/?start_date=2026-11-01&end_date=2026-11-30")
    assert "Team daily entries" in text
    assert 'id="chart-effort-trend"' in text and 'id="chart-utilization-trend"' in text
    assert "View data table" in text


def test_personal_dashboard_has_scoped_analytics_and_project_summaries(env: Env) -> None:
    env.login("john")
    text = _check(
        env,
        "/?personal_period=custom&personal_start_date=2026-11-01&personal_end_date=2026-11-30",
    )
    for value in (
        "My work and project overview",
        "Entry completeness",
        'id="personal-effort"',
        'id="personal-utilization"',
        'id="personal-allocation"',
        "Visible project health and progress",
    ):
        assert value in text
    assert "Team and projects" not in text
    assert "View data table" in text


def test_shared_holiday_is_excluded_from_personal_reminders_and_completeness(env: Env) -> None:
    env.login("john")
    today = local_today()
    with env.sessions() as session:
        actor = session.scalar(select(User).where(User.username == "john"))
        assert actor is not None
        settings = app_settings.load(session)
        window_start = today - timedelta(days=7)
        reminder_holidays = set(
            session.scalars(
                select(NonWorkingDay.work_date).where(
                    NonWorkingDay.work_date >= window_start,
                    NonWorkingDay.work_date < today,
                )
            ).all()
        )
        expected_reminder_days = working_days(
            window_start, today - timedelta(days=1), settings.working_weekdays, reminder_holidays
        )
        reportable_dates = set(
            session.scalars(
                select(DailyEntry.work_date).where(
                    DailyEntry.user_id == actor.id,
                    DailyEntry.status.in_(REPORTABLE_STATUSES),
                    DailyEntry.archived_at.is_(None),
                )
            ).all()
        )
        holiday = next(day for day in expected_reminder_days if day not in reportable_dates)
        session.add(NonWorkingDay(work_date=holiday, label="Shared test holiday"))
        session.commit()

        data = personal_dashboard(
            session,
            Access(actor, session, {"project.view": "project"}),
            PersonalFilters(today - timedelta(days=29), today),
        )
        period_start = max(today - timedelta(days=29), actor.created_at.date())
        period_holidays = set(
            session.scalars(
                select(NonWorkingDay.work_date).where(
                    NonWorkingDay.work_date >= period_start,
                    NonWorkingDay.work_date <= today,
                )
            ).all()
        )
        expected_period_count = len(
            working_days(period_start, today, settings.working_weekdays, period_holidays)
        )
        assert data["history"]["expected_count"] == expected_period_count
        assert holiday not in data["missing_days"]

    html = _check(env, "/")
    reminder_dates = set(re.findall(r'href="/entries/new\?work_date=(\d{4}-\d{2}-\d{2})"', html))
    assert holiday.isoformat() not in reminder_dates
    # After the configured end-of-day cutoff the banner also links to today's entry;
    # today is intentionally not part of the dashboard "missing days" history.
    assert reminder_dates - {today.isoformat()} == {day.isoformat() for day in data["missing_days"]}
    assert all(
        date.fromisoformat(day).weekday() in settings.working_weekdays for day in reminder_dates
    )


def test_admin_pages_are_for_the_admin_role_only(env: Env) -> None:
    admin_pages = (
        "/admin",
        "/admin/users",
        "/admin/users/new",
        "/admin/roles",
        "/admin/lookups/activity-types",
        "/admin/lookups/testing-categories",
        "/admin/settings",
        "/admin/calendar",
        "/admin/backups",
    )
    env.login("admin1")
    for path in (*admin_pages, "/audit"):
        _check(env, path)
    assert env.client.get("/admin/teams").status_code == 200
    env.login("manager")
    for path in admin_pages:
        response = env.client.get(path, headers={"accept": "text/html"})
        assert response.status_code == 403, path
        assert "Only the Admin" in response.text


def test_admin_can_manage_shared_work_calendar(env: Env) -> None:
    env.login("admin1")
    created = env.post("/admin/calendar", {"work_date": "2026-12-25", "label": "Winter holiday"})
    assert created.status_code == 303
    with env.sessions() as session:
        day = session.scalar(
            select(NonWorkingDay).where(NonWorkingDay.work_date == date(2026, 12, 25))
        )
        assert day is not None and day.label == "Winter holiday"
        day_id = day.id
        assert (
            session.scalar(select(AuditEvent).where(AuditEvent.action == "calendar_day_create"))
            is not None
        )
    duplicate = env.post("/admin/calendar", {"work_date": "2026-12-25", "label": "Duplicate"})
    assert duplicate.status_code == 422 and "already set" in duplicate.text
    removed = env.post(f"/admin/calendar/{day_id}/delete", {})
    assert removed.status_code == 303
    with env.sessions() as session:
        assert session.get(NonWorkingDay, day_id) is None


def test_engineers_cannot_reach_lead_and_manager_pages(env: Env) -> None:
    env.login("john")
    for path, role in (
        ("/audit", "Automation Manager"),
        ("/capacity", "Automation Manager"),
    ):
        response = env.client.get(path, headers={"accept": "text/html"})
        assert response.status_code == 403, path
        assert "Automation Engineer" in response.text and role in response.text
        assert "Ask the Admin to change your role" in response.text


def test_navigation_follows_the_signed_in_role(env: Env) -> None:
    env.login("john")
    nav = env.client.get("/").text
    for item in ("New daily entry", "Reports", "Projects"):
        assert item in nav
    for item in ("Project Onboarding", "Audit History", "Administration"):
        assert item not in nav
    env.login("admin1")
    assert "Administration" in env.client.get("/").text


def test_static_design_assets_and_head_links(env: Env) -> None:
    login_res = env.client.get("/login", headers={"accept": "text/html"})
    assert login_res.status_code == 200
    assert "Content-Security-Policy" in login_res.headers
    assert "script-src 'self'" in login_res.headers["Content-Security-Policy"]
    for ref in (
        'href="/static/favicon.svg"',
        'href="/static/manifest.json"',
        'src="/static/js/theme-init.js?v=',
        'href="/static/css/app.css?v=',
        'id="theme-toggle"',
        'href="/static/vendor/fonts/inter-latin.woff2"',
        'href="/static/vendor/bootstrap/bootstrap.min.css?v=',
        'src="/static/vendor/htmx/htmx.min.js?v=',
    ):
        assert ref in login_res.text

    for asset_path, min_bytes in (
        ("/static/favicon.svg", 100),
        ("/static/manifest.json", 100),
        ("/static/js/theme-init.js", 100),
        ("/static/css/app.css", 1000),
        ("/static/vendor/fonts/inter-latin.woff2", 10000),
        ("/static/vendor/fonts/jetbrainsmono-latin.woff2", 10000),
    ):
        asset_res = env.client.get(asset_path)
        assert asset_res.status_code == 200, asset_path
        assert len(asset_res.content) >= min_bytes, asset_path


def test_grouped_sidebar_navigation_sections(env: Env) -> None:
    env.login("john")
    home = env.client.get("/", headers={"accept": "text/html"}).text
    for group in ("Daily work", "Projects", "Risks and Actions", "Planning &amp; Reports"):
        assert group in home
    projects_page = env.client.get("/projects", headers={"accept": "text/html"}).text
    assert 'href="/projects" aria-current="page"' in projects_page

    env.login("admin1")
    admin_home = env.client.get("/", headers={"accept": "text/html"}).text
    assert "Administration" in admin_home
    assert "Audit History" in admin_home

    # Double-active sidebar bug check: /admin/project-requests highlights only itself.
    requests_page = env.client.get("/admin/project-requests", headers={"accept": "text/html"}).text
    assert 'href="/admin/project-requests" aria-current="page"' in requests_page
    assert 'href="/admin" aria-current="page"' not in requests_page

    # Notifications inbox uses underline tabs and unread dot indicator.
    notif_page = env.client.get("/notifications", headers={"accept": "text/html"}).text
    assert "nav nav-tabs mb-3" in notif_page
    assert "nav nav-pills" not in notif_page


def test_error_page_renders_with_back_action_and_reference(env: Env) -> None:
    env.login("john")
    response = env.client.get("/entries/999999", headers={"accept": "text/html"})
    assert response.status_code == 404
    assert "Go to dashboard" in response.text
    assert "data-history-back" in response.text
    assert "Reference:" in response.text

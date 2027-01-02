"""Integration regressions for the UI/UX remediation batch."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from app.models import DailyEntry, User
from app.services import dashboard as dashboard_service
from tests.conftest import Env


def _entry_form(
    works: list[dict[str, object]] | None = None, **fields: object
) -> dict[str, object]:
    data: dict[str, object] = {
        "work_date": "2026-11-19",
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "day_status": "completed_as_planned",
        "works_json": json.dumps(works or []),
        "intent": "draft",
    }
    data.update(fields)
    return data


def test_notification_badge_polls_target_itself_and_vendor_assets_are_versioned(env: Env) -> None:
    env.login("john")
    html = env.client.get("/").text
    badge = re.search(r'<span[^>]*hx-get="/notifications/badge"[^>]*>', html)
    assert badge is not None, "badge poll element missing"
    assert 'hx-target="this"' in badge.group(0)
    for expected in (
        "/static/vendor/bootstrap/bootstrap.min.css?v=",
        "/static/vendor/bootstrap-icons/bootstrap-icons.min.css?v=",
        "/static/vendor/htmx/htmx.min.js?v=",
        "/static/vendor/bootstrap/bootstrap.bundle.min.js?v=",
    ):
        assert expected in html, expected
    dashboard_html = env.client.get("/").text
    assert "/static/vendor/echarts/echarts.min.js?v=" in dashboard_html


def test_reminder_banner_links_existing_draft_instead_of_reporting_missing(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FixedNow(datetime):
        @classmethod
        def now(cls, tz: object = None) -> FixedNow:
            return cls(2026, 12, 16, 23, 0)

    monkeypatch.setattr(dashboard_service, "local_now", lambda: FixedNow.now())
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        team_id = session.scalar(select(DailyEntry.team_id).where(DailyEntry.user_id == john.id))
        assert team_id is not None
        draft = DailyEntry(
            user_id=john.id,
            team_id=team_id,
            work_date=date(2026, 12, 16),
            job_function="Automation Engineer",
            standard_capacity_min=480,
            day_status="completed_as_planned",
            status="draft",
            created_at=datetime(2026, 12, 16, 22, 0, tzinfo=UTC),
        )
        session.add(draft)
        session.commit()
        reminder = dashboard_service.entry_reminder(session, john)
        assert reminder is not None
        assert reminder["today_due"] is False
        assert reminder["today_draft"] is True
        assert reminder["today_draft_id"] == draft.id
    env.login("john")
    html = env.client.get("/").text
    assert "need attention" in html
    assert "Today's entry is still missing" not in html


def test_role_gated_links_are_hidden_for_lead_and_shown_for_manager(env: Env) -> None:
    env.login("validation-lead")
    home = env.client.get("/").text
    assert 'href="/leaves/team"' not in home
    forecast = env.client.get("/capacity/forecast").text
    assert 'href="/capacity"' not in forecast

    env.login("manager")
    manager_home = env.client.get("/").text
    assert 'href="/leaves/team"' in manager_home
    manager_forecast = env.client.get("/capacity/forecast").text
    assert 'href="/capacity"' in manager_forecast


def test_totals_partial_keeps_totals_and_friendly_messages_on_invalid_input(env: Env) -> None:
    env.login("john")
    # Invalid metric counts normally fail schema validation; the panel keeps best-effort totals.
    works = [
        {
            "project_id": 1,
            "activity_type_id": 1,
            "title": "Broken metric row",
            "hours": "8",
            "metrics": [{"testing_category_id": 1, "executed": 4, "passed": 5}],
        }
    ]
    response = env.post("/entries/partials/totals", _entry_form(works))
    assert response.status_code == 200
    assert "Must be fixed before submission" in response.text
    assert 'data-total="project"' in response.text

    # Invalid numeric text falls back cleanly; an over-limit hour value uses a friendly label.
    bad_hours = env.post(
        "/entries/partials/totals",
        _entry_form(
            [
                {
                    "project_id": 1,
                    "activity_type_id": 1,
                    "title": "Too long",
                    "hours": "25",
                }
            ]
        ),
    )
    assert bad_hours.status_code == 200
    assert "Input should be less than or equal to 24" not in bad_hours.text
    assert "Hours must be at most 24." in bad_hours.text

    negative = env.post(
        "/entries/partials/totals",
        _entry_form([], meeting_hours="-2"),
    )
    assert negative.status_code == 200
    assert "Must be fixed before submission" in negative.text
    assert 'data-total="project"' in negative.text


def test_raid_critical_badge_uses_distinct_tone(env: Env) -> None:
    env.login("manager")
    html = env.client.get("/raid?tab=risks").text
    assert "tone-critical" in html
    assert "tone-critical" in env.client.get("/static/css/app.css").text


def test_ui_responsive_markup_flags_and_audit_fallbacks(env: Env) -> None:
    env.login("admin1")
    css = env.client.get("/static/css/responsive.css").text
    assert ".table-responsive > table" in css
    assert "min-width: max-content" in css
    assert ".lookup-table .lookup-label-cell .form-control" in css
    assert ".admin-teams-table" in css
    assert ".role-request-permissions" in css
    home = env.client.get("/").text
    assert "max-height: 940px" in env.client.get("/static/css/account.css").text
    assert home.count('id="sidebar-account"') == 1


def test_search_followups_forecast_and_admin_polish(env: Env) -> None:
    env.login("manager")
    search_html = env.client.get("/search/activity").text
    assert 'id="search-export-dropdown"' in search_html
    assert "Advanced filters" in search_html
    assert "Select <strong>Inspect</strong> to review an entry" in search_html
    assert "Open complete entry" not in search_html

    followups_html = env.client.get("/followups").text
    assert "table-danger" not in followups_html

    forecast_html = env.client.get("/capacity/forecast").text
    assert "Utilization" in forecast_html
    assert "pe-3" in forecast_html

    role_req_html = env.client.get("/roles/request").text
    assert "nav nav-tabs card-header-tabs" in role_req_html

    env.login("admin1")
    users_html = env.client.get("/admin/users").text
    assert "nav nav-tabs" in users_html
    assert "nav nav-pills" not in users_html

    lookups_html = env.client.get("/admin/lookups/activity-types").text
    assert '<th scope="col">Order ' in lookups_html
    assert '<th scope="col" class="num">Order</th>' not in lookups_html

    settings_html = env.client.get("/admin/settings").text
    assert "align-items-start" in settings_html
    assert "position-sticky bottom-0" in settings_html
    assert "health_effort_amber_overrun_pct" in settings_html

    env.post("/admin/backups", {})
    backups_html = env.client.get("/admin/backups").text
    assert 'class="num pe-4">Size</th>' in backups_html

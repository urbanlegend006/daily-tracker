import csv
import io
import re

from sqlalchemy import select

from app.models import Project, User
from tests.conftest import Env


def _project_id(env: Env, code: str) -> int:
    with env.sessions() as session:
        found = session.scalar(select(Project.id).where(Project.code == code))
    assert found is not None
    return int(found)


def _user_id(env: Env, username: str) -> int:
    with env.sessions() as session:
        found = session.scalar(select(User.id).where(User.username == username))
    assert found is not None
    return int(found)


def test_reports_show_filter_support_and_block_invalid_exports(env: Env) -> None:
    env.login("manager")
    page = env.client.get("/reports")
    assert page.status_code == 200
    assert "Supported filters" in page.text
    assert "Identified date, project and risk/blocker owner" in page.text
    assert "P1 — Project 1" in page.text
    assert "/static/js/reports.js" in page.text

    invalid = env.client.get(
        "/reports", params={"start_date": "2026-12-31", "end_date": "2026-01-01"}
    )
    assert invalid.status_code == 200
    assert "The start date must be on or before the end" in invalid.text
    assert "/reports/export/" not in invalid.text


def test_risk_export_applies_date_and_owner_filters(env: Env) -> None:
    project_id = _project_id(env, "P1")
    owner_id = _user_id(env, "validation-lead")
    env.login("validation-lead")
    created = env.post(
        "/raid/risks",
        {
            "project_id": project_id,
            "title": "Filtered export risk",
            "description": "Should respect export filters",
            "probability": "3",
            "impact": "3",
            "owner_id": owner_id,
            "identified_date": "2026-11-16",
            "target_date": "2026-12-01",
            "status": "open",
        },
    )
    assert created.status_code == 303

    inside = env.client.get(
        "/reports/export/risks-blockers.csv",
        params={"start_date": "2026-11-16", "end_date": "2026-11-16"},
    )
    rows = list(csv.DictReader(io.StringIO(inside.text.lstrip("\ufeff"))))
    assert any(row["title"] == "Filtered export risk" for row in rows)

    outside = env.client.get(
        "/reports/export/risks-blockers.csv",
        params={"start_date": "2026-11-17", "end_date": "2026-11-18"},
    )
    rows = list(csv.DictReader(io.StringIO(outside.text.lstrip("\ufeff"))))
    assert not rows

    other_owner = env.client.get(
        "/reports/export/risks-blockers.csv",
        params={
            "start_date": "2026-11-16",
            "end_date": "2026-11-16",
            "user_id": env.user_id("john"),
        },
    )
    rows = list(csv.DictReader(io.StringIO(other_owner.text.lstrip("\ufeff"))))
    assert not rows


def test_zero_standard_hours_persists_and_defaults_new_entry(env: Env) -> None:
    john_id = _user_id(env, "john")
    env.login("manager")
    assert env.post(f"/capacity/{john_id}", {"standard_daily_hours": "0"}).status_code == 303

    env.login("admin1")
    profile = env.client.get(f"/admin/users/{john_id}")
    match = re.search(r'id="f-standard_daily_hours"[^>]*value="([^"]*)"', profile.text)
    assert match is not None and match.group(1) == "0"

    env.login("john")
    new_entry = env.client.get("/entries/new?work_date=2026-11-26")
    match = re.search(r'id="f-standard_capacity_hours"[^>]*value="([^"]*)"', new_entry.text)
    assert match is not None and match.group(1) == "0"


def test_activity_search_phase_options_are_project_labelled(env: Env) -> None:
    env.login("validation-lead")
    page = env.client.get("/search/activity")
    assert page.status_code == 200
    assert "P1 — Initiation" in page.text
    assert "(#" not in page.text.split('id="s-phase"', 1)[1].split("</select>", 1)[0]
    assert 'data-project="1"' in page.text


def test_raid_tabs_keep_compatible_filters(env: Env) -> None:
    env.login("validation-lead")
    page = env.client.get(
        "/raid",
        params={
            "tab": "risks",
            "project_id": "1",
            "mine": "yes",
            "overdue": "yes",
            "open": "no",
            "archived": "yes",
            "status": "open",
        },
    )
    assert page.status_code == 200
    assert (
        'href="/raid?tab=blockers&project_id=1&mine=yes&overdue=yes&open=no&archived=yes"'
        in page.text
    )
    assert "Status filters apply to the current item type only" in page.text


def test_dashboard_metric_help_is_focusable_and_accessible(env: Env) -> None:
    env.login("manager")
    page = env.client.get("/")
    assert page.text.count('class="metric-help"') >= 12
    assert 'class="metric-help" aria-label="Team utilization:' in page.text
    assert 'class="metric-help" aria-label="Submission rate:' in page.text


def test_project_child_forms_have_unique_ids_and_aria_state(env: Env) -> None:
    project_id = _project_id(env, "P1")
    env.login("admin1")
    team_page = env.client.get(f"/projects/{project_id}?tab=team")
    assert 'id="f-user_id"' not in team_page.text
    assert 'id="f-a-new-user_id"' in team_page.text
    ids = re.findall(r'id="([^"]+)"', team_page.text)
    duplicates = {value for value in ids if ids.count(value) > 1}
    assert not duplicates

    plan_page = env.client.get(f"/projects/{project_id}?tab=plan")
    assert 'id="f-name"' not in plan_page.text
    assert 'id="f-dl-new-name"' in plan_page.text


def test_lookup_errors_and_settings_checkbox_state_are_preserved(env: Env) -> None:
    env.login("admin1")
    bad_lookup = env.post(
        "/admin/lookups/activity-types",
        {"code": "e2e_bad", "label": "", "sort_order": "1", "is_active": "on"},
    )
    assert bad_lookup.status_code == 422
    assert 'id="error-summary"' in bad_lookup.text
    assert "novalidate" in bad_lookup.text

    bad_setting = env.post("/admin/settings", {"risk_band_low_max": "not-a-number"})
    assert bad_setting.status_code == 422
    meeting = re.search(r'id="s-productive_meeting"[^>]*>', bad_setting.text)
    assert meeting is not None and "checked" not in meeting.group(0)


def test_risk_preview_bands_and_read_only_raid_view_are_localized(env: Env) -> None:
    env.login("validation-lead")
    form = env.client.get("/raid/new?kind=risks&project_id=1")
    assert 'data-risk-low-max="4"' in form.text
    assert 'data-risk-medium-max="9"' in form.text
    risk = env.post(
        "/raid/risks",
        {
            "project_id": 1,
            "title": "Localized view risk",
            "description": "Check read-only rendering",
            "probability": "3",
            "impact": "3",
            "owner_id": env.user_id("validation-lead"),
            "identified_date": "2026-11-16",
            "target_date": "2026-12-01",
            "status": "open",
        },
    )
    assert risk.status_code == 303
    risk_id = int(risk.headers["location"].rsplit("/", 1)[1])

    env.login("engineer2")
    view = env.client.get(f"/raid/risks/{risk_id}")
    assert view.status_code == 200
    assert "Identified date" in view.text
    assert "owner_id" not in view.text
    assert "16 Nov 2026" in view.text


def test_followup_review_status_label_is_consistent(env: Env) -> None:
    project_id = _project_id(env, "P1")
    env.login("validation-lead")
    page = env.client.get(f"/projects/{project_id}?tab=followups")
    assert "Review status" in page.text
    assert '<th scope="col">Phase</th>' not in page.text

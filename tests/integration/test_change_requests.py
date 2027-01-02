"""Integration regressions for change requests: validation, exports, RAID and dashboards."""

import csv
import io
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.auth import service as accounts
from app.domain.choices import DEFAULT_PHASES
from app.models import (
    ActivityType,
    AuditEvent,
    DailyEntry,
    Dependency,
    Notification,
    Project,
    ProjectPhase,
    ProjectWorkEntry,
    Risk,
    Role,
    TestingCategory,
    User,
)
from app.schemas.entries import parse_entry
from app.services.comments_history import list_history
from app.services.daily_entries import entry_to_form, load_entry, save_entry
from tests.conftest import Env


def _lookup(env: Env) -> dict[str, int]:
    with env.sessions() as session:
        return {
            "P1": session.scalar(select(Project.id).where(Project.code == "P1")) or 0,
            "P2": session.scalar(select(Project.id).where(Project.code == "P2")) or 0,
            "ui_automation": session.scalar(
                select(ActivityType.id).where(ActivityType.code == "ui_automation")
            )
            or 0,
            "ui": session.scalar(select(TestingCategory.id).where(TestingCategory.code == "ui"))
            or 0,
        }


def _entry_form(work_date: str, works: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "work_date": work_date,
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "day_status": "completed_as_planned",
        "works_json": json.dumps(works),
        "intent": "draft",
    }
    data.update(fields)
    return data


def test_project_filter_label_and_onboarding_pattern(env: Env) -> None:
    env.login("admin1")
    projects = env.client.get("/projects")
    assert "Project name" in projects.text
    assert "Code or name" not in projects.text

    form = env.client.get("/projects/onboard")
    assert 'pattern="[A-Za-z0-9_.\\-]+"' in form.text
    rejected = env.post(
        "/projects/onboard",
        {
            "code": "bad code!",
            "name": "Bad",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-12-31",
        },
    )
    assert rejected.status_code == 422
    assert "Code: use only letters, numbers, dots, dashes or underscores." in rejected.text


def test_automation_roles_and_actual_end_date_visibility(env: Env) -> None:
    env.login("admin1")
    form = env.client.get("/projects/onboard")
    assert "Automation Lead" in form.text
    assert 'id="f-project_manager_id"' not in form.text
    assert 'id="f-validation_lead_id"' not in form.text
    assert 'id="f-current_phase"' not in form.text
    assert "Additional metadata" not in form.text
    assert 'id="actual-end-wrapper" hidden' in form.text

    entry = env.client.get("/entries/new")
    assert '<select class="form-select" id="f-job_function"' in entry.text
    assert "Automation Engineer" in entry.text
    assert "Automation Lead" in entry.text
    assert "Automation Manager" in entry.text
    assert '<option value="Engineer"' not in entry.text


def test_standard_phases_are_seeded_and_locked(env: Env) -> None:
    project = _project_id(env, "P1")
    with env.sessions() as session:
        names = session.scalars(
            select(ProjectPhase.name)
            .where(ProjectPhase.project_id == project)
            .order_by(ProjectPhase.sequence)
        ).all()
    assert names == list(DEFAULT_PHASES)
    env.login("admin1")
    page = env.client.get(f"/projects/{project}?tab=plan")
    assert f"/projects/{project}/phases/" in page.text
    assert "Deliverables (optional)" in page.text
    assert "Milestones" not in page.text


def test_comment_redirects_keep_their_section_anchor(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry).order_by(DailyEntry.id))
        assert entry is not None
        work = session.scalar(
            select(ProjectWorkEntry)
            .where(ProjectWorkEntry.daily_entry_id == entry.id)
            .order_by(ProjectWorkEntry.id)
        )
        assert work is not None
        entry_id, work_id = entry.id, work.id
    page = env.client.get(f"/entries/{entry_id}")
    assert page.text.count('id="comments-heading"') == 0
    assert f"/entries/{entry_id}#comments-work-{work_id}" in page.text
    response = env.post(
        f"/comments/project_work_entry/{work_id}",
        {"body": "Task-level note", "next": f"/entries/{entry_id}"},
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith(f"#comments-work-{work_id}")
    response = env.post(
        f"/comments/daily_entry/{entry_id}",
        {"body": "Entry-level note", "next": f"/entries/{entry_id}"},
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith("#comments")


def test_project_metrics_help_and_no_milestone_or_weight_controls(env: Env) -> None:
    project = _project_id(env, "P1")
    env.login("validation-lead")
    page = env.client.get(f"/projects/{project}?tab=progress")
    assert "Project Metrics" in page.text
    assert page.text.count('class="metric-help"') >= 8
    assert "Calculated progress" in page.text
    assert "Forecast completion" in page.text
    assert "Progress method and weights" not in page.text
    assert "Milestone progress" not in page.text
    assert 'name="review_date"' not in page.text
    assert 'name="expires_on"' not in page.text


def test_activity_search_invalid_dates_do_not_show_fallback_results(env: Env) -> None:
    env.login("john")
    response = env.client.get(
        "/search/activity", params={"start_date": "2026-12-31", "end_date": "2026-01-01"}
    )
    assert response.status_code == 200
    assert "The start date must be on or before the end date." in response.text
    assert 'value="2026-12-31"' in response.text and 'value="2026-01-01"' in response.text
    assert 'Results <span class="text-secondary">(0)' in response.text
    assert "/reports/export/" not in response.text

    both = env.client.get(
        "/search/activity",
        params={"work_date": "2026-11-16", "start_date": "2026-11-01"},
    )
    assert both.status_code == 200
    assert "Choose either Exact date or a Start date / End date range" in both.text

    partial = env.client.get(
        "/search/activity",
        params={"start_date": "2026-12-31", "end_date": "2026-01-01"},
        headers={"hx-request": "true"},
    )
    assert partial.status_code == 200
    assert "The start date must be on or before the end date." in partial.text
    assert "/reports/export/" not in partial.text


def test_project_progress_phase_options_history_and_archived_filter(env: Env) -> None:
    p1 = _project_id(env, "P1")
    p2 = _project_id(env, "P2")
    env.login("admin1")
    page = env.client.get(f"/projects/progress?project_id={p1}")
    assert page.status_code == 200
    assert "data-phase-map=" in page.text
    assert "/static/js/project-progress.js" in page.text
    assert '"name"' in page.text
    assert "Calculated" in page.text and "Forecast" in page.text
    assert "Dependencies and pending actions" in page.text
    assert "Milestone" not in page.text
    assert env.post(f"/projects/{p2}/archive", {"archived": "yes"}).status_code == 303
    filtered = env.client.get("/projects/progress")
    assert f'value="{p2}"' not in filtered.text


def test_entry_and_search_summaries_include_blocked_and_skipped(env: Env) -> None:
    ids = _lookup(env)
    env.login("john")
    works = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["ui_automation"],
            "title": "Blocked and skipped run",
            "hours": "4",
            "status": "completed",
            "metrics": [
                {
                    "testing_category_id": ids["ui"],
                    "execution_type": "automated",
                    "executed": 5,
                    "passed": 1,
                    "failed": 1,
                    "blocked": 2,
                    "skipped": 1,
                }
            ],
        }
    ]
    totals = env.post("/entries/partials/totals", _entry_form("2026-11-19", works))
    assert totals.status_code == 200
    assert "2 blocked, 1 skipped" in totals.text

    created = env.post("/entries", _entry_form("2026-11-19", works, intent="submitted"))
    assert created.status_code == 303
    search = env.client.get("/search/activity", params={"work_date": "2026-11-19"})
    assert search.status_code == 200
    assert 'data-entry-id="' in search.text
    entry_id = search.text.split('data-entry-id="', 1)[1].split('"', 1)[0]
    detail = env.client.get(
        "/search/activity",
        params={"work_date": "2026-11-19", "selected_entry": entry_id},
    )
    assert "5 / 1 / 1 / 2 / 1" in detail.text


def _project_id(env: Env, code: str) -> int:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == code))
    assert project_id is not None
    return int(project_id)


def _seed_development_admin(env: Env) -> None:
    with env.sessions() as session:
        accounts.ensure_admin(session, initial_password="admin")
        session.commit()


def test_admin_bootstrap_login_and_registration_warning(env: Env) -> None:
    register = env.client.get("/register")
    assert "Pfizer" not in register.text
    assert "plain HTTP" in register.text
    assert "network password" in register.text

    _seed_development_admin(env)
    login = env.sign_in("admin", "admin")
    assert login.status_code == 303
    assert login.headers["location"] == "/account/password"


def test_admin_notifications_include_registration_and_reset_requests(env: Env) -> None:
    _seed_development_admin(env)
    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None and admin.credential is not None
        admin.credential.must_change_password = False
        session.commit()
    assert env.sign_in("admin", "admin").status_code == 303

    registration = env.post(
        "/register",
        {
            "display_name": "Bell Request",
            "email": "bell.request@pfizer.com",
            "requested_role": "engineer",
            "password": "Bell-Request-Pass-1",
            "confirm_password": "Bell-Request-Pass-1",
        },
    )
    assert registration.status_code == 303

    with env.sessions() as session:
        john_email = session.scalar(select(User.email).where(User.username == "john"))
    assert john_email is not None
    reset = env.post("/forgot-password", {"identifier": john_email})
    assert reset.status_code == 200

    dropdown = env.client.get("/notifications/dropdown", headers={"hx-request": "true"})
    assert dropdown.status_code == 200
    assert "New account registration: Bell Request" in dropdown.text
    assert "Password reset requested by" in dropdown.text
    with env.sessions() as session:
        categories = set(session.scalars(select(Notification.category)).all())
    assert "request" in categories


def test_team_management_and_team_filters_are_removed(env: Env) -> None:
    env.login("admin1")
    assert env.client.get("/admin/teams").status_code == 200
    assert "Teams" in env.client.get("/admin").text
    user_form = env.client.get("/admin/users/new")
    assert 'name="team_id"' not in user_form.text
    assert "Add to team" not in user_form.text
    assert "default 8 hours" in user_form.text

    dashboard = env.client.get("/")
    assert 'name="team_id"' not in dashboard.text
    assert 'id="d-team"' not in dashboard.text
    search = env.client.get("/search/activity")
    assert 'name="team_id"' not in search.text
    reports = env.client.get("/reports")
    assert 'name="team_id"' not in reports.text


def test_sidebar_account_card_and_capacity_bar(env: Env) -> None:
    env.login("john")
    home = env.client.get("/")
    assert "header-user-pill" not in home.text
    assert 'id="sidebar-account"' in home.text
    assert 'id="sidebar-user-toggle"' not in home.text
    assert 'id="sidebar-user-menu"' not in home.text
    assert 'id="header-account-toggle"' in home.text
    assert 'id="header-account-menu"' in home.text
    assert "Profile" in home.text
    assert "account-action-password" not in home.text
    assert "Sign out" in home.text

    css = Path("app/static/css/app.css").read_text(encoding="utf-8")
    capacity_rule = css.split(".capacity-progress {", 1)[1].split("}", 1)[0]
    assert "width: 100%" in capacity_rule


def test_dashboard_defaults_and_filter_error_are_visible(env: Env) -> None:
    env.login("manager")
    home = env.client.get("/")
    assert 'value="7" selected>Last 7 days</option>' in home.text
    assert "/static/js/dashboard.js" in home.text
    assert "data-dashboard-filters" in home.text

    invalid = env.client.get(
        "/",
        params={
            "team_period": "custom",
            "start_date": "2026-12-31",
            "end_date": "2026-01-01",
        },
    )
    assert invalid.status_code == 200
    assert "The start date must be on or before the end" in invalid.text
    assert 'value="2026-12-31"' in invalid.text
    assert 'value="2026-01-01"' in invalid.text
    assert "default last 7 days" in invalid.text

    partial = env.client.get(
        "/",
        params={
            "team_period": "custom",
            "start_date": "2026-12-31",
            "end_date": "2026-01-01",
        },
        headers={"hx-request": "true"},
    )
    assert partial.status_code == 200
    assert "The start date must be on or before the end" in partial.text
    assert "default last 7 days" in partial.text


def test_project_filtered_dashboard_allocation_is_scoped(env: Env) -> None:
    env.login("manager")
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == "P1"))
    assert project_id is not None
    response = env.client.get(
        "/",
        params={
            "team_period": "custom",
            "start_date": "2026-11-16",
            "end_date": "2026-11-16",
            "project_id": project_id,
        },
        headers={"hx-request": "true"},
    )
    assert response.status_code == 200
    assert "scoped to the selected project" in response.text
    assert "Project allocation (hours)" in response.text
    assert '"P1"' in response.text
    assert '"P2"' not in response.text


def test_followup_target_time_removed_and_review_status_named(env: Env) -> None:
    env.login("john")
    form = env.client.get("/followups/new?project_id=1")
    assert form.status_code == 200
    assert 'name="target_review_time"' not in form.text
    assert "Target time" not in form.text
    assert "Review status" in form.text


def test_forced_password_change_uses_htmx_redirect_and_hides_shell(env: Env) -> None:
    _seed_development_admin(env)
    assert env.sign_in("admin", "admin").status_code == 303
    response = env.client.get("/notifications/dropdown", headers={"hx-request": "true"})
    assert response.status_code == 204
    assert response.headers["HX-Redirect"] == "/account/password"
    assert env.client.get("/notifications/dropdown", follow_redirects=False).status_code == 303

    page = env.client.get("/account/password")
    assert 'id="notification-bell-btn"' not in page.text
    assert 'id="sidebar"' not in page.text
    assert "Sign out" in page.text


def test_nested_work_and_metric_edits_are_audited(env: Env) -> None:
    from app.schemas.entries import parse_entry
    from app.services.daily_entries import entry_to_form, load_entry, save_entry

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        entry_id = session.scalar(
            select(DailyEntry.id).where(DailyEntry.user_id == john.id).order_by(DailyEntry.id)
        )
        assert entry_id is not None
        entry = load_entry(session, entry_id)
        entry.status = "returned"
        form = entry_to_form(entry)
        original_title = form["works"][0]["title"]
        form["works"][0]["title"] = "Edited nested work title"
        if form["works"][0]["metrics"]:
            form["works"][0]["metrics"][0]["notes"] = "Edited nested metric note"
        save_entry(
            session,
            None,
            john,
            entry.team_id,
            parse_entry(form),
            entry=entry,
            allow_non_owner=False,
        )
        session.commit()
        event = session.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.entity_type == "daily_entry",
                AuditEvent.entity_id == entry_id,
                AuditEvent.action == "update",
            )
            .order_by(AuditEvent.id.desc())
        )
        assert event is not None
        assert event.previous_values is not None and event.new_values is not None
        assert event.previous_values["work 1.title"] == original_title
        assert event.new_values["work 1.title"] == "Edited nested work title"
        if form["works"][0]["metrics"]:
            key = "work 1.metric 1.notes"
            assert event.new_values[key] == "Edited nested metric note"


def test_history_unpacks_changed_fields_shape(env: Env) -> None:
    _seed_development_admin(env)
    with env.session() as audit:
        audit.add(
            AuditEvent(
                occurred_at=accounts.utc_now(),
                entity_type="project",
                entity_id=77,
                action="update",
                actor_name="Admin",
                changed_fields={"fields": ["name"]},
                previous_values={"name": "Old"},
                new_values={"name": "New"},
                correlation_id="cr-batch2-history",
            )
        )
        audit.commit()
    with env.sessions() as session:
        history = list_history(session, "project", 77)
    assert history
    assert history[0]["changes"] == [{"field": "Name", "old": "Old", "new": "New"}]


def _project_id_by_code(env: Env, code: str) -> int:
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
    project_id = _project_id_by_code(env, "P1")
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


def test_zero_standard_hours_is_rejected(env: Env) -> None:
    john_id = _user_id(env, "john")
    env.login("manager")
    assert env.post(f"/capacity/{john_id}", {"standard_daily_hours": "0"}).status_code == 422
    assert env.post(f"/capacity/{john_id}", {"standard_daily_hours": "0.5"}).status_code == 303

    env.login("admin1")
    rejected = env.post("/admin/settings", {"standard_workday_hours": "0"})
    assert rejected.status_code == 422
    assert "Must be at least 0.5." in rejected.text
    assert env.post("/admin/settings", {"standard_workday_hours": "8"}).status_code == 303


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
    project_id = _project_id_by_code(env, "P1")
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
    project_id = _project_id_by_code(env, "P1")
    env.login("validation-lead")
    page = env.client.get(f"/projects/{project_id}?tab=followups")
    assert "Review status" in page.text
    assert '<th scope="col">Phase</th>' not in page.text


def _project_b4(env: Env, code: str) -> int:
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
    project_id = _project_b4(env, "P1")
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
    project_id = _project_b4(env, "P1")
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
    project_id = _project_b4(env, "P1")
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
    assert 'id="sidebar-account"' in page.text
    assert "Sign out" in page.text


def test_local_followup_reference_is_not_rendered_as_http_link(env: Env) -> None:
    project_id = _project_b4(env, "P1")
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


def _project_b5(env: Env, code: str) -> int:
    with env.sessions() as session:
        found = session.scalar(select(Project.id).where(Project.code == code))
    assert found is not None
    return int(found)


def _csv_header(env: Env, dataset: str) -> list[str]:
    response = env.client.get(f"/reports/export/{dataset}.csv")
    assert response.status_code == 200
    return next(csv.reader(io.StringIO(response.text.lstrip("\ufeff"))))


def test_stale_onboarding_metadata_and_raid_copy_are_gone(env: Env) -> None:
    project_id = _project_b5(env, "P1")
    env.login("manager")
    detail = env.client.get(f"/projects/{project_id}")
    for stale in (
        "Business unit",
        "Customer",
        "Project manager",
        "Validation lead",
        "Current phase",
        "Planned effort",
        "Planned capacity",
        "Planned team size",
        "Planned test cases",
        "Baseline completion",
        "Initial scope",
        "Success criteria",
        "Milestones",
    ):
        assert stale not in detail.text, stale
    assert "Automation lead" in detail.text

    search = env.client.get("/search/activity")
    assert "RAID" not in search.text
    followup = env.client.get("/followups/new")
    assert "RAID" not in followup.text
    assert "Review status" in followup.text


def test_obsolete_settings_and_legacy_csv_columns_are_removed(env: Env) -> None:
    env.login("admin1")
    settings = env.client.get("/admin/settings")
    assert "followup_end_of_day" not in settings.text
    assert "override_max_review_days" not in settings.text

    daily = _csv_header(env, "daily-activity")
    assert "team" not in daily
    progress = _csv_header(env, "project-progress")
    assert "milestone_progress_pct" not in progress
    followups = _csv_header(env, "failure-follow-ups")
    assert "target_review_time_local" not in followups


def test_admin_roles_read_only_rows_do_not_have_orphan_labels(env: Env) -> None:
    env.login("admin1")
    page = env.client.get("/admin/roles")
    assert page.status_code == 200
    with env.sessions() as session:
        admin_role_id = session.scalar(select(Role.id).where(Role.code == "admin"))
    assert admin_role_id is not None
    assert f'for="g-{admin_role_id}-progress.override"' not in page.text
    assert f'id="g-{admin_role_id}-progress.override"' in page.text


def test_project_child_forms_use_novalidate(env: Env) -> None:
    project_id = _project_b5(env, "P1")
    env.login("admin1")
    page = env.client.get(f"/projects/{project_id}?tab=team")
    assert "assignments" in page.text
    assert "novalidate" in page.text
    plan = env.client.get(f"/projects/{project_id}?tab=plan")
    assert "deliverables" in plan.text
    assert "novalidate" in plan.text


def test_navigation_keeps_admin_entry_for_backup_delegates() -> None:
    from app.permissions.catalog import PERMISSIONS
    from app.routes.common import NAVIGATION, navigation

    class FakeAccess:
        def can(self, code: str) -> bool:
            return code == "admin.backup"

        def can_on_project_b5(self, code: str, project_id: int) -> bool:
            return False

    assert any(item[1] == "/admin" for item in NAVIGATION)
    titles = [item["title"] for item in navigation(FakeAccess())]  # type: ignore[arg-type]
    assert "Administration" in titles
    assert "admin.backup" in PERMISSIONS

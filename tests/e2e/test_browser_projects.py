# ruff: noqa: F401, F811
import contextlib
import json
import os
import re
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from tests.conftest import TEST_PASSWORD
from tests.e2e import coverage_tracker
from tests.e2e.browser_support import (
    _FIELD_INIT,
    _ROLE_COOKIES,
    ROLE_BY_USER,
    ROOT,
    Axe,
    Page,
    _free_port,
    _http_sign_in,
    _record_coverage,
    _record_fields,
    _write_coverage_ledger,
    confirm_modal,
    console_errors,
    expect,
    live_database,
    live_server,
    login,
    run_axe_sweep,
    sign_out,
    ui_sign_out,
    use_actor,
)


def test_project_tabs_collapsible_forms_and_raid_matrix(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/projects")
    page.locator("th a:has-text('Code')").click()
    expect(page.locator("th[aria-sort='descending']")).to_have_count(1)
    page.locator("th a:has-text('Code')").click()
    expect(page.locator("th[aria-sort='ascending']")).to_have_count(1)

    page.locator("tbody a:has-text('P1')").click()
    expect(page.locator("h1")).to_contain_text("P1")
    page.click(".nav-tabs a:has-text('Plan')")
    expect(page.locator("#phases")).to_be_visible()
    expect(page.locator("#phases")).to_contain_text("Test Automation Execution")
    expect(page.locator("#phases form")).to_have_count(7)
    expect(page.locator("main")).not_to_contain_text("Milestones")

    page.goto(f"{live_server}/raid?tab=risks")
    expect(page.locator(".risk-matrix")).to_be_visible()
    expect(page.locator(".risk-matrix tbody td")).to_have_count(25)
    page.click(".nav-tabs a:has-text('Action items')")
    expect(page).to_have_url(f"{live_server}/raid?tab=actions")
    assert console_errors == []


def test_project_onboarding_full_tabs_progress_health_and_archive_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/projects/onboard")
    page.select_option("#f-template", "standard")
    page.fill("#f-code", "E2E-UI")
    page.fill("#f-name", "E2E UI Project")
    page.fill("#f-start_date", "2026-01-01")
    page.fill("#f-planned_end_date", "2026-12-31")
    page.click("button:has-text('Onboard project')")
    expect(page.locator("h1")).to_contain_text("E2E-UI — E2E UI Project")
    project_url = page.url.split("?")[0]

    # Team tab: add assignment
    page.click(".nav-tabs a:has-text('Team')")
    page.locator("#assignments details summary").click()
    page.locator("#assignments details select[name='user_id']").select_option(label="Engineer Two")
    page.locator("#assignments details input[name='allocation_pct']").fill("50")
    page.locator("#assignments details button:has-text('Save assignment')").click()
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("#assignments")).to_contain_text("Engineer Two")

    # Plan tab: phases are editable by those who can onboard projects; deliverables are optional.
    page.click(".nav-tabs a:has-text('Plan')")
    expect(page.locator("#phases")).to_contain_text("Requirements & Planning")
    expect(page.locator("#phases")).to_contain_text("Final Verification & Sign-off")
    expect(page.locator("#phases form")).to_have_count(7)
    expect(page.locator("main")).not_to_contain_text("Milestones")

    page.locator("#deliverables details summary").click()
    page.locator("#deliverables details input[name='name']").fill("E2E Deliverable")
    page.locator("#deliverables details input[name='planned_date']").fill("2026-06-30")
    page.locator("#deliverables details button:has-text('Save deliverable')").click()
    expect(page.locator("#deliverables")).to_contain_text("E2E Deliverable")

    # Progress tab: record snapshot
    page.click(".nav-tabs a:has-text('Progress')")
    page.fill("#f-accomplishments", "Completed E2E onboarding flow")
    page.click("button:has-text('Record snapshot')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("main")).to_contain_text("Completed E2E onboarding flow")

    # Health tab: recalculate health
    page.click(".nav-tabs a:has-text('Health')")
    page.click("button:has-text('Recalculate health')")
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)

    # Admin: health override + archive / restore project
    use_actor(page, live_server, "admin1")
    page.goto(f"{project_url}?tab=health")
    page.select_option("#f-health", "amber")
    page.fill("#f-reason", "Manual override during E2E browser verification")
    page.click("button:has-text('Record override')")
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("h1 + div")).to_contain_text("Amber")

    page.click("button:has-text('Archive')")
    confirm_modal(page)
    expect(page.locator("h1 + div")).to_contain_text("Archived")
    page.click("button:has-text('Restore')")
    confirm_modal(page)
    expect(page.locator("h1 + div")).not_to_contain_text("Archived")
    assert console_errors == []


def test_failed_test_followup_create_filter_and_resolve_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries")
    page.locator("tr", has_text="16 Nov 2026").locator("a[aria-label^='Open entry']").click()
    first_group = page.locator("details.project-work-group").first
    if first_group.get_attribute("open") is None:
        first_group.locator("summary").first.click()
    page.locator("main a[href*='metric_id=']").first.click()
    expect(page.locator("h1")).to_contain_text("New follow-up")

    page.fill("#f-failure_summary", "E2E login selector intermittent failure")
    page.fill("#f-affected_tests", "1")
    page.select_option("#f-failure_category", "script_failure")
    page.select_option("#f-review_owner_id", label="Validation Lead")
    page.fill("#f-target_review_date", "2026-12-15")
    page.click("button:has-text('Create follow-up')")
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)

    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/followups")
    page.select_option("#f-pr", label="P1")
    page.click("button:has-text('Filter')")
    page.click("a:has-text('E2E login selector intermittent failure')")
    page.select_option("#f-review_status", "closed")
    page.click("summary:has-text('More details')")
    page.fill("#f-resolution", "Stabilized selector and re-ran suite successfully.")
    page.click("button:has-text('Save follow-up')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("main")).to_contain_text("Closed")
    assert console_errors == []


def test_raid_create_edit_and_archive_all_kinds_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/raid/new?kind=risks")
    page.select_option("#f-project_id", label="P1 — Project 1")
    page.fill("#f-title", "E2E Browser Risk Item")
    page.select_option("#f-probability", "4")
    page.select_option("#f-impact", "4")
    page.select_option("#f-owner_id", label="Validation Lead")
    page.fill("#f-identified_date", "2026-11-16")
    page.fill("#f-target_date", "2026-12-20")
    page.click("button:has-text('Save risk')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("main")).to_contain_text("Critical")

    page.select_option("#f-status", "mitigated")
    page.click("button:has-text('Save risk')")
    expect(page.locator(".alert-success")).to_be_visible()
    risk_url = page.url

    page.click("button:has-text('Archive')")
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()
    page.goto(risk_url)
    expect(page.locator(".alert-secondary")).to_contain_text("archived")
    page.click("button:has-text('Restore')")
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()

    page.goto(f"{live_server}/raid/new?kind=actions")
    page.select_option("#f-project_id", label="P1 — Project 1")
    page.fill("#f-description", "E2E Action Item Verification")
    page.select_option("#f-owner_id", label="John")
    page.fill("#f-assigned_date", "2026-11-16")
    page.fill("#f-due_date", "2026-12-22")
    page.click("button:has-text('Save action')")
    expect(page.locator(".alert-success")).to_be_visible()
    page.goto(f"{live_server}/raid?tab=actions")
    expect(page.locator("main")).to_contain_text("E2E Action Item Verification")

    page.goto(f"{live_server}/raid/new?kind=blockers")
    page.select_option("#f-project_id", label="P1 — Project 1")
    page.fill("#f-title", "E2E Blocker Verification")
    page.select_option("#f-severity", "high")
    page.fill("#f-identified_date", "2026-11-16")
    page.fill("#f-target_resolution_date", "2026-12-20")
    page.click("button:has-text('Save blocker')")
    expect(page.locator(".alert-success")).to_be_visible()
    page.goto(f"{live_server}/raid?tab=blockers")
    expect(page.locator("main")).to_contain_text("E2E Blocker Verification")

    page.goto(f"{live_server}/raid/new?kind=dependencies")
    page.select_option("#f-project_id", label="P1 — Project 1")
    page.select_option("#f-dependency_type", "environment")
    page.fill("#f-description", "E2E Dependency Verification")
    page.fill("#f-required_by_date", "2026-12-20")
    page.click("button:has-text('Save dependency')")
    expect(page.locator(".alert-success")).to_be_visible()
    page.goto(f"{live_server}/raid?tab=dependencies")
    expect(page.locator("main")).to_contain_text("E2E Dependency Verification")
    assert console_errors == []


def test_project_requests_week_view_and_on_hold_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    # Manager submits a project creation request.
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/project-requests")
    # Manager submits two requests.
    for code in ("E2E-REQ", "E2E-REJ"):
        page.fill("#rq-code", code)
        page.fill("#rq-name", f"{code} project")
        page.fill("#rq-start", "2026-01-01")
        page.fill("#rq-end", "2026-12-31")
        page.click("button:has-text('Submit request')")
        expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("main")).to_contain_text("E2E-REQ")
    sign_out(page)

    # Admin approves the first and rejects the second.
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/project-requests")
    expect(page.locator("main")).to_contain_text("E2E-REQ")
    page.click("button:has-text('Approve')")
    expect(page.locator(".alert-success")).to_contain_text("Request approved")
    row = page.locator("tbody tr").first
    row.locator("input[name='reason']").fill("Not required at this time")
    row.locator("button:has-text('Reject')").click()
    expect(page.locator(".alert-success")).to_contain_text("Request rejected")
    sign_out(page)

    # Manager toggles on-hold on P1, then resumes it.
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/projects")
    page.locator("table a", has_text="P1").first.click()
    project_url = page.url.split("?")[0]
    page.fill("#oh-reason", "Waiting on external vendor")
    page.click("button:has-text('Put on hold')")
    expect(page.locator("main")).to_contain_text("On hold")
    page.click("button:has-text('Resume project')")
    expect(page.locator(".alert-success")).to_be_visible()

    # Capacity tab renders utilisation KPIs.
    page.goto(f"{project_url}?tab=capacity")
    expect(page.locator("main")).to_contain_text("Team capacity utilization")
    sign_out(page)

    # Engineer sees the read-only week grid and can switch to the list view.
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries?week=2026-11-16")
    expect(page.locator("main")).to_contain_text("Read-only overview")
    page.click("a:has-text('List view')")
    expect(page.locator("h1")).to_contain_text("My daily activity")
    sign_out(page)
    assert console_errors == []


def test_raid_risk_create_and_tabs(page: Page, live_server: str, console_errors: list[str]) -> None:
    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/raid/new?kind=risks")
    page.select_option("#f-project_id", label="P1 — Project 1")
    page.fill("#f-title", "E2E coverage risk")
    page.select_option("#f-category", "technical")
    page.select_option("#f-probability", "1")
    page.select_option("#f-impact", "1")
    page.fill("#f-identified_date", "2026-11-01")
    page.click("button:has-text('Save risk')")
    expect(page.locator("h1")).to_contain_text("risk #")
    for tab in ("blockers", "dependencies", "actions"):
        page.goto(f"{live_server}/raid?tab={tab}")
        expect(page.locator("main")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_project_tabs_and_followup_detail(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/projects")
    page.locator("table a", has_text="P1").first.click()
    project_url = page.url.split("?")[0]
    for tab in ("raid", "followups", "activity", "history"):
        page.goto(f"{project_url}?tab={tab}")
        expect(page.locator("main")).to_be_visible()
    page.goto(f"{live_server}/followups")
    page.locator("table a[href^='/followups/']").first.click()
    expect(page.locator("h1")).to_contain_text("Follow-up #")
    sign_out(page)
    assert console_errors == []


def test_project_assignment_edit_and_progress_override_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/projects")
    page.locator("table a", has_text="P1").first.click()
    project_url = page.url.split("?")[0]

    page.goto(f"{project_url}?tab=team")
    page.locator("a[href^='#edit-assignment-']").first.click()
    edit_form = page.locator("[id^='edit-assignment-']").first
    edit_form.locator("input[name='allocation_pct']").fill("40")
    edit_form.locator("button:has-text('Save assignment')").click()
    expect(page.locator(".alert-success")).to_be_visible()

    page.goto(f"{project_url}?tab=progress")
    page.fill("#f-value", "50")
    page.fill("#f-reason", "Coverage test override reason")
    page.click("button:has-text('Record override')")
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_followup_phase_archive_and_project_context_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "validation-lead")

    page.goto(f"{live_server}/followups/new")
    page.locator("#f-project_id").select_option(index=1)
    expect(page.locator("#followup-project-context")).to_be_visible()

    page.goto(f"{live_server}/followups")
    page.locator("table a[href^='/followups/']").first.click()
    page.locator("form[action$='/phase'] button:not([disabled])").first.click()
    expect(page.locator(".alert-success")).to_be_visible()

    page.locator("form[action$='/archive'] button").first.click()
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_project_deliverable_edit_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/projects")
    page.locator("table a", has_text="P1").first.click()
    project_url = page.url.split("?")[0]
    page.goto(f"{project_url}?tab=plan")
    page.locator("#deliverables details summary").click()
    page.locator("#deliverables details input[name='name']").fill("Coverage deliverable")
    page.locator("#deliverables details input[name='planned_date']").fill("2026-06-30")
    page.locator("#deliverables details button:has-text('Save deliverable')").click()
    expect(page.locator(".alert-success")).to_be_visible()
    page.locator("a[href^='#edit-deliverable-']").first.click()
    edit_form = page.locator("[id^='edit-deliverable-']").first
    edit_form.locator("input[name='name']").fill("Coverage deliverable edited")
    edit_form.locator("button:has-text('Save deliverable')").click()
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_readonly_followup_and_raid_views(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        followup_id = connection.execute(
            "SELECT id FROM failure_follow_ups ORDER BY id LIMIT 1"
        ).fetchone()[0]

    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/raid/new?kind=risks")
    page.select_option("#f-project_id", label="P1 — Project 1")
    page.fill("#f-title", "Read-only risk view")
    page.select_option("#f-category", "technical")
    page.select_option("#f-probability", "1")
    page.select_option("#f-impact", "1")
    page.fill("#f-identified_date", "2026-11-01")
    page.click("button:has-text('Save risk')")
    expect(page.locator("h1")).to_contain_text("risk #")
    risk_url = page.url.split("?")[0]
    sign_out(page)

    use_actor(page, live_server, "john")
    page.goto(risk_url)
    expect(page.locator("main")).to_contain_text("Read-only risk view")
    sign_out(page)

    use_actor(page, live_server, "engineer2")
    page.goto(f"{live_server}/followups/{followup_id}")
    expect(page.locator("h1")).to_contain_text("Follow-up #")
    sign_out(page)
    assert console_errors == []


def test_search_projects_raid_dashboard_audit_filters_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")

    page.goto(f"{live_server}/search/activity")
    page.locator("summary:has-text('Advanced filters')").click()
    page.locator("#s-project").select_option(index=1)
    page.locator("#s-phase").select_option(index=1)
    page.locator("#s-activity").select_option(index=1)
    page.locator("#s-estatus").select_option("draft")
    page.locator("#s-wstatus").select_option("completed")
    page.locator("#s-category").select_option(index=1)
    page.locator("#s-exec").select_option("automated")
    page.locator("#s-role").select_option(index=1)
    page.fill("#s-end", "2026-11-30")
    page.locator("#s-size").select_option("50")
    page.click("button:has-text('Search')")
    expect(page.locator("#results")).to_be_visible()

    page.goto(f"{live_server}/projects")
    page.fill("#p-q", "P")
    page.select_option("#p-status", "active")
    page.check("#p-arch")
    page.click("button:has-text('Filter')")
    expect(page.locator("main")).to_be_visible()

    page.goto(f"{live_server}/raid?tab=risks")
    page.check("#r-mine")
    page.check("#r-overdue")
    page.check("#r-closed")
    page.check("#r-arch")
    page.click("button:has-text('Filter')")
    expect(page.locator("main")).to_be_visible()

    page.goto(f"{live_server}/")
    page.select_option("#p-period", "custom")
    page.fill("#p-start", "2026-11-01")
    page.fill("#p-end", "2026-11-30")
    page.click("button:has-text('Update my dashboard')")
    expect(page.locator("main")).to_be_visible()

    page.goto(f"{live_server}/audit")
    page.locator("#a-type").select_option(index=1)
    page.fill("#a-id", "1")
    page.locator("#a-action").select_option(index=1)
    page.locator("#a-actor").select_option(index=1)
    page.click("button:has-text('Filter')")
    expect(page.locator("main")).to_be_visible()
    page.goto(f"{live_server}/audit?tab=requests")
    page.fill("#a-path", "/entries")
    page.click("button:has-text('Filter')")
    expect(page.locator("main")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_stale_version_conflict_on_project_edit(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/projects/1/edit")
    page.evaluate("() => { document.querySelector(\"input[name='version']\").value = '999999'; }")
    page.fill("#f-name", "Stale Version Project")
    with page.expect_navigation() as navigation:
        page.click("button:has-text('Save changes')")
    assert navigation.value is not None and navigation.value.status == 409
    expect(page.locator("#error-summary")).to_contain_text("changed by someone else")
    sign_out(page)
    # A stale-version write deliberately returns 409, which the browser logs.
    assert all("409 (Conflict)" in error for error in console_errors)


def test_reports_unapplied_guard_and_all_exports(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/reports")
    links = page.locator(".export-link")
    assert links.count() >= 1
    for index in range(links.count()):
        expect(links.nth(index)).to_have_attribute("aria-disabled", "false")

    page.fill("#r-start", "2026-11-01")
    warning = page.locator("#reports-unapplied")
    expect(warning).to_be_visible()
    expect(links.first).to_have_attribute("aria-disabled", "true")
    expect(links.first).to_have_attribute("href", "#")

    page.click("button:has-text('Apply')")
    expect(page.locator("#reports-unapplied")).to_be_hidden()
    links = page.locator(".export-link")
    expect(links.first).to_have_attribute("aria-disabled", "false")
    for index in range(links.count()):
        with page.expect_download() as download_info:
            links.nth(index).click()
        assert download_info.value.suggested_filename.endswith(".csv")
    sign_out(page)
    assert console_errors == []


def test_activity_search_phase_cascade_and_date_clearing(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/search/activity")
    page.locator("summary:has-text('Advanced filters')").click()
    page.select_option("#s-project", index=1)
    selected = page.locator("#s-project").input_value()
    options = page.evaluate(
        """() => Array.from(document.querySelectorAll('#s-phase option'))
            .filter((option) => option.value)
            .map((option) => ({project: option.dataset.project, disabled: option.disabled}))"""
    )
    assert options
    others = [item for item in options if item["project"] != selected]
    assert all(item["disabled"] for item in others)
    assert all(item["project"] == selected for item in options if not item["disabled"])

    # An exact date clears the range, and a range clears the exact date.
    page.locator("#s-start").fill("2026-11-01")
    page.locator("#s-start").dispatch_event("change")
    page.locator("#s-end").fill("2026-11-30")
    page.locator("#s-end").dispatch_event("change")
    page.locator("#s-work_date").fill("2026-11-16")
    page.locator("#s-work_date").dispatch_event("change")
    expect(page.locator("#s-start")).to_have_value("")
    expect(page.locator("#s-end")).to_have_value("")
    page.locator("#s-start").fill("2026-11-02")
    page.locator("#s-start").dispatch_event("change")
    expect(page.locator("#s-work_date")).to_have_value("")
    sign_out(page)
    assert console_errors == []


def test_project_capacity_tab_kpis_and_empty_state(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/projects/1?tab=capacity")
    expect(page.locator("#capacity-heading")).to_be_visible()
    for label_text in (
        "Team capacity utilization",
        "Project allocation",
        "Project hours",
        "Available hours",
    ):
        expect(page.locator("main")).to_contain_text(label_text)
    expect(page.locator("table tbody tr").first).to_be_visible()

    with sqlite3.connect(live_database) as connection:
        assignments = connection.execute(
            "SELECT id FROM project_assignments WHERE project_id = 1 AND is_active = 1"
        ).fetchall()
        assert assignments
        connection.executemany(
            "UPDATE project_assignments SET is_active = 0 WHERE id = ?",
            assignments,
        )
    try:
        page.goto(f"{live_server}/projects/1?tab=capacity")
        expect(page.locator("main")).to_contain_text("No active assignments overlap this period.")
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.executemany(
                "UPDATE project_assignments SET is_active = 1 WHERE id = ?",
                assignments,
            )
    sign_out(page)
    assert console_errors == []


def test_section10_project_charts_precede_collapsed_details(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects WHERE code='P1'").fetchone()[0]
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}")
    expect(page.locator("details.dashboard-disclosure")).to_have_count(8)
    expect(page.locator("[data-chart]")).to_have_count(13)
    assert page.evaluate(
        "() => {"
        " const details = document.querySelector('#project-details');"
        " return Array.from(document.querySelectorAll('#project-charts [data-chart]'))"
        "   .every(n => Boolean(n.compareDocumentPosition(details)"
        "     & Node.DOCUMENT_POSITION_FOLLOWING));"
        "}"
    )
    assert page.evaluate(
        "Array.from(document.querySelectorAll('details.dashboard-disclosure')).every(d => !d.open)"
    )
    sign_out(page)
    assert console_errors == []


def test_section10_team_project_filter_scopes_effort_and_automation(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects WHERE code='P1'").fetchone()[0]
        project_minutes = connection.execute(
            """SELECT COALESCE(SUM(w.hours_min), 0)
               FROM project_work_entries w JOIN daily_entries d ON d.id = w.daily_entry_id
               WHERE w.project_id=? AND d.work_date BETWEEN '2026-11-10' AND '2026-11-20'
                 AND d.status IN ('submitted','reviewed','locked')""",
            (project_id,),
        ).fetchone()[0]
        automation_runs = connection.execute(
            """SELECT COALESCE(SUM(
                   CASE WHEN m.execution_type = 'automated'
                        THEN CASE WHEN COALESCE(m.scripts_executed, 0) = 0
                                  THEN m.executed ELSE m.scripts_executed END
                        ELSE 0 END), 0)
               FROM test_metric_entries m
               JOIN project_work_entries w ON w.id = m.work_entry_id
               JOIN daily_entries d ON d.id = w.daily_entry_id
               WHERE w.project_id=? AND d.work_date BETWEEN '2026-11-10' AND '2026-11-20'
                 AND d.status IN ('submitted','reviewed','locked')""",
            (project_id,),
        ).fetchone()[0]
    use_actor(page, live_server, "admin1")
    page.goto(
        f"{live_server}/?team_period=custom&start_date=2026-11-10"
        f"&end_date=2026-11-20&project_id={project_id}"
    )
    effort = json.loads(page.locator("#chart-effort-trend-data").text_content())
    automation = json.loads(page.locator("#chart-automation-velocity-data").text_content())
    assert sum(effort["series"][0]["data"]) == project_minutes / 60
    assert sum(automation["series"][0]["data"]) == automation_runs
    sign_out(page)
    assert console_errors == []


def test_section10_project_selector_survives_mismatched_filters(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects WHERE code='P1'").fetchone()[0]
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}&health=red&status=archived")
    expect(page.locator("#pp-project")).to_have_value(str(project_id))
    expect(page.locator(".alert-info")).to_contain_text("remains visible because it is selected")
    sign_out(page)
    assert console_errors == []


def test_section10_project_phase_filter_returns_effort(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects WHERE code='P1'").fetchone()[0]
        phase_id = connection.execute(
            "SELECT id FROM project_phases WHERE project_id=? AND name='Test Automation Execution'",
            (project_id,),
        ).fetchone()[0]
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}&phase_id={phase_id}")
    effort = page.locator("main .kpi-card", has_text="Effort consumed").inner_text()
    assert "0.00 h" not in effort
    sign_out(page)
    assert console_errors == []


def test_section10_project_recent_activity_excludes_returned_entries(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        row = connection.execute(
            """SELECT d.id, w.id, p.id FROM daily_entries d
               JOIN users u ON u.id=d.user_id
               JOIN project_work_entries w ON w.daily_entry_id=d.id
               JOIN projects p ON p.id=w.project_id
               WHERE u.username='john' AND p.code='P1' AND d.work_date='2026-11-16'"""
        ).fetchone()
        entry_id, work_id, project_id = row
        connection.execute("UPDATE daily_entries SET status='returned' WHERE id=?", (entry_id,))
        connection.commit()
    use_actor(page, live_server, "manager")
    page.goto(
        f"{live_server}/projects/progress?project_id={project_id}"
        "&start_date=2026-11-10&end_date=2026-11-20"
    )
    expect(page.locator(f"tr[data-recent-work='{work_id}']")).to_have_count(0)
    sign_out(page)
    assert console_errors == []


def test_section10_project_progress_backfills_daily_snapshots(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects WHERE code='P1'").fetchone()[0]
        for snapshot_date in ("2026-11-01", "2026-11-02"):
            connection.execute(
                "INSERT INTO project_progress_snapshots "
                "(project_id, snapshot_date, actual_effort_min, rule_version, is_override, "
                "created_at, updated_at) "
                "VALUES (?, ?, 0, 'progress-v1', 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (project_id, snapshot_date),
            )
        connection.commit()
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}")
    progress = json.loads(page.locator("#c-progress-data").text_content())
    assert len(progress["categories"]) >= 2
    with sqlite3.connect(live_database) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM project_progress_snapshots WHERE project_id=?",
            (project_id,),
        ).fetchone()[0]
    assert count >= 2
    sign_out(page)
    assert console_errors == []


def test_section11_project_request_preserves_values_on_error(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/project-requests")
    page.fill("#rq-code", "AUDIT-KEEP")
    page.fill("#rq-name", "Kept on error")
    page.fill("#rq-start", "2026-12-20")
    page.fill("#rq-end", "2026-12-10")
    page.click("button:has-text('Submit request')")
    expect(page.locator("#error-summary")).to_contain_text(
        "Planned end date must be on or after the start date."
    )
    expect(page.locator("#rq-code")).to_have_value("AUDIT-KEEP")
    expect(page.locator("#rq-name")).to_have_value("Kept on error")
    expect(page.locator("#rq-start")).to_have_value("2026-12-20")
    sign_out(page)


def test_section11_followup_blank_submit_uses_readable_errors(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/followups/new")
    expect(page.locator("#f-affected_tests")).to_have_value("")
    page.click("button:has-text('Create follow-up')")
    expect(page.locator("#error-summary")).to_contain_text("Follow-up summary is required.")
    expect(page.locator("#error-summary")).not_to_contain_text("Input should be")
    sign_out(page)


def test_section11_project_dashboard_reaches_bottom_details(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.set_viewport_size({"width": 1920, "height": 812})
    page.goto(f"{live_server}/projects/progress?project_id=1", wait_until="load")
    page.evaluate(
        """() => document.querySelectorAll(
          '#project-risks-blockers, #project-dependencies-actions'
        ).forEach((details) => { details.open = true; })"""
    )
    page.locator("#project-dependencies-actions").scroll_into_view_if_needed()
    expect(page.locator("#project-dependencies-actions")).to_be_visible()
    expect(page.locator("#project-risks-blockers")).to_be_visible()
    page.locator("#project-recent-activity").scroll_into_view_if_needed()
    expect(page.locator("#project-recent-activity")).to_be_visible()
    result = page.evaluate(
        """() => ({
          y: window.scrollY,
          scrollHeight: document.documentElement.scrollHeight,
          innerHeight: window.innerHeight,
        })"""
    )
    assert result["y"] > 0, result
    assert result["scrollHeight"] > result["innerHeight"], result
    sign_out(page)
    assert console_errors == []

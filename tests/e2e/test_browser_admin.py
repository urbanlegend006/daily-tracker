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


def test_registration_activation_and_forced_password_change(
    page: Page, live_server: str, live_database: Path
) -> None:
    password = "Browser-Passphrase-123"
    page.goto(f"{live_server}/register")
    page.fill("#f-display_name", "Browser Newcomer")
    page.fill("#f-email", "newcomer@example.com")
    page.fill("#f-password", password)
    page.fill("#f-confirm_password", password)
    page.click("button:has-text('Register')")
    expect(page.locator("#f-email")).to_have_attribute("aria-invalid", "true")
    expect(page.locator("#email-error")).to_have_text("Use your @pfizer.com email address.")
    page.fill("#f-email", "browser.newcomer@pfizer.com")
    page.fill("#f-password", password)
    page.fill("#f-confirm_password", password)
    page.click("button:has-text('Register')")
    expect(page.get_by_role("status")).to_contain_text("The Admin must activate your account")
    page.fill("#f-email", "browser.newcomer@pfizer.com")
    page.fill("#f-password", password)
    page.click("button:has-text('Sign in')")
    expect(page.locator("#email-error")).to_contain_text("waiting for Admin activation")

    with sqlite3.connect(live_database) as connection:
        connection.execute(
            "UPDATE users SET account_status = 'active', is_active = 1 "
            "WHERE email = 'browser.newcomer@pfizer.com'"
        )
        connection.execute(
            "UPDATE user_credentials SET must_change_password = 1 WHERE user_id = "
            "(SELECT id FROM users WHERE email = 'browser.newcomer@pfizer.com')"
        )
    page.fill("#f-password", password)
    page.click("button:has-text('Sign in')")
    expect(page.locator("h1")).to_contain_text("Change password")
    expect(page.get_by_role("alert")).to_contain_text("You must set a new password")
    page.fill("#f-current_password", password)
    page.fill("#f-password", "Browser-Passphrase-456")
    page.fill("#f-confirm_password", "Browser-Passphrase-456")
    page.click("button:has-text('Change password')")
    expect(page.locator("h1")).to_contain_text("Dashboard")
    expect(page.locator(".alert-success")).to_contain_text("Password changed.")
    expect(page.locator("#sidebar-account")).to_be_visible()
    nav = page.locator("#sidebar")
    expect(nav).to_contain_text("New daily entry")
    expect(nav).not_to_contain_text("Project Onboarding")
    expect(nav).not_to_contain_text("Administration")


def test_focused_access_login_and_error_feedback(page: Page, live_server: str) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/login")
    expect(page.locator(".auth-hero")).to_have_count(0)
    expect(page.locator(".auth-backdrop")).to_have_count(0)
    expect(page.locator(".auth-shell-login .auth-card")).to_be_visible()
    expect(page.locator(".text-eyebrow")).to_have_text("Workspace access")
    expect(page.locator("label[for='f-email']")).to_have_text("Email or username")

    page.fill("#f-email", "unknown.user@pfizer.com")
    page.fill("#f-password", "Wrong-Password-123")
    page.click("button:has-text('Sign in')")
    expect(page.locator("#error-summary")).to_be_visible()
    expect(page.locator("#error-summary")).to_contain_text("Check the highlighted fields")
    expect(page.locator("#email-error")).to_contain_text("No account uses this email")
    expect(page.locator("#error-summary")).not_to_contain_text("No account uses this email")
    expect(page.locator("#f-email")).to_have_attribute("aria-invalid", "true")

    page.set_viewport_size({"width": 390, "height": 800})
    expect(page.locator(".auth-hero")).to_have_count(0)
    expect(page.locator("#f-email")).to_be_visible()


def test_admin_ui_pending_activation_role_temp_password_and_deactivate(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    reg_pw = "Pending-UI-Pass-2026"
    page.goto(f"{live_server}/register")
    page.fill("#f-display_name", "Pending UI User")
    page.fill("#f-email", "pending.ui@pfizer.com")
    page.select_option("#f-requested_role", "lead")
    page.fill("#f-password", reg_pw)
    page.fill("#f-confirm_password", reg_pw)
    page.click("button:has-text('Register')")
    expect(page.get_by_role("status")).to_contain_text("The Admin must activate your account")

    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/users?status=pending")
    page.click("a:has-text('Pending UI User')")
    page.select_option("#activate-role", "engineer")
    page.click("button:has-text('Activate')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("#account-heading + p")).to_contain_text("Active")

    page.select_option("#change-role", "lead")
    page.click("button:has-text('Save role')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("main")).to_contain_text("Automation Lead")

    page.click("button:has-text('Issue temporary password')")
    confirm_modal(page)
    expect(page.locator("h1")).to_contain_text("Temporary password for Pending UI User")
    assert len(page.locator("#temporary-password").inner_text().strip()) >= 12
    page.click("a:has-text('Back to user')")

    page.click("button:has-text('Deactivate')")
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("#account-heading + p")).to_contain_text("Deactivated")

    page.click("button:has-text('Reactivate')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("#account-heading + p")).to_contain_text("Active")
    assert console_errors == []


def test_admin_configuration_reports_and_audit_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin")
    expect(page.locator("main")).to_contain_text("Work calendar")
    expect(page.locator("main")).to_contain_text("Teams")

    # Lookups
    page.goto(f"{live_server}/admin/lookups")
    expect(page).to_have_url(f"{live_server}/admin/lookups/activity-types")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    add_lookup = page.locator("section", has_text="Add value")
    add_lookup.locator("input[name='code']").fill("e2e_act")
    add_lookup.locator("input[name='label']").fill("E2E Activity")
    add_lookup.locator("button:has-text('Add')").click()
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("main")).to_contain_text("e2e_act")

    # Work calendar
    page.goto(f"{live_server}/admin/calendar")
    page.fill("#f-work_date", "2026-12-26")
    page.fill("#f-label", "E2E Holiday")
    page.click("button:has-text('Add holiday')")
    expect(page.locator("main")).to_contain_text("E2E Holiday")
    page.locator("tr", has_text="E2E Holiday").locator("button:has-text('Remove')").click()
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()

    # Settings
    page.goto(f"{live_server}/admin/settings")
    page.click("button:has-text('Save settings')")
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()

    # Backups page UI (POST /admin/backups invokes app.cli.create_backup)
    page.goto(f"{live_server}/admin/backups")
    expect(page.locator("h1")).to_contain_text("Database backups")
    expect(page.locator("button:has-text('Create backup now')")).to_be_visible()

    # Audit history (Changes + Server request log tabs)
    page.goto(f"{live_server}/audit")
    expect(page.locator("main")).to_contain_text("Calendar day created")
    page.click(".nav-tabs a:has-text('Server request log')")
    expect(page.locator("table tbody tr").first).to_be_visible()

    # Reports CSV download
    page.goto(f"{live_server}/reports")
    with page.expect_download() as download_info:
        page.locator("a[href*='/reports/export/daily-activity.csv']").click()
    download = download_info.value
    assert download.suggested_filename.startswith("daily-activity")
    assert download.suggested_filename.endswith(".csv")
    assert console_errors == []


def test_admin_role_requests_roles_and_lookups_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/roles/request")
    for name, code in (("QA Auditor", "qa_auditor"), ("QA Viewer", "qa_viewer")):
        page.fill("#f-name", name)
        page.fill("#f-code", code)
        page.locator("select[name='scope_entry.create']").select_option("own")
        page.click("button:has-text('Submit role request for Admin approval')")
        expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)

    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/roles")
    requests = page.locator("section", has_text="Role Creation Requests")
    first = requests.locator("tbody tr").first
    first.locator("input[name='review_notes']").fill("Approved by coverage test")
    first.locator("button:has-text('Approve')").click()
    expect(page.locator(".alert-success")).to_be_visible()
    requests.locator("button:has-text('Reject')").first.click()
    expect(page.locator(".alert-success")).to_be_visible()

    engineer = page.locator("section.card", has_text="Automation Engineer").first
    engineer.locator("select[name='scope_entry.create']").select_option("team")
    engineer.locator("button:has-text('Save Automation Engineer permissions')").click()
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_be_visible()

    page.goto(f"{live_server}/admin/lookups")
    expect(page).to_have_url(f"{live_server}/admin/lookups/activity-types")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    item = page.locator("tr[data-lookup-item]").first
    item.locator("input[name='label']").fill("Documentation reviewed")
    item.locator("button:has-text('Save')").click()
    expect(page.locator("tr[data-lookup-item]").first.locator("input[name='label']")).to_have_value(
        "Documentation reviewed"
    )
    sign_out(page)
    assert console_errors == []


def test_password_reset_approve_reject_and_unlock_ui(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    # The shared module-scoped DB is reused by later tests, so remember the original
    # credentials so the approved reset does not break subsequent logins as these users.
    with sqlite3.connect(live_database) as connection:
        credentials = connection.execute(
            "SELECT u.id, c.password_hash, c.must_change_password FROM users u"
            " JOIN user_credentials c ON c.user_id = u.id"
            " WHERE u.username IN ('john', 'engineer2')"
        ).fetchall()

    for identifier in ("john.sample@pfizer.com", "engineer2.sample@pfizer.com"):
        page.goto(f"{live_server}/forgot-password")
        page.fill("#f-identifier", identifier)
        page.click("button:has-text('Send reset request to Admin')")
        expect(page.locator("main")).to_be_visible()

    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/users")
    resets = page.locator("section", has_text="Pending Password Reset Requests")
    resets.locator("button:has-text('Approve & generate password')").first.click()
    expect(page.locator("#temporary-password")).to_be_visible()
    with sqlite3.connect(live_database) as connection:
        connection.executemany(
            "UPDATE user_credentials SET password_hash = ?, must_change_password = ?"
            " WHERE user_id = ?",
            [
                (password_hash, must_change_password, user_id)
                for user_id, password_hash, must_change_password in credentials
            ],
        )
    page.goto(f"{live_server}/admin/users")
    page.locator("section", has_text="Pending Password Reset Requests").locator(
        "button:has-text('Reject')"
    ).first.click()
    expect(page.locator("main")).to_be_visible()

    with sqlite3.connect(live_database) as connection:
        engineer_id = connection.execute(
            "SELECT id FROM users WHERE username = 'engineer2'"
        ).fetchone()[0]
        connection.execute(
            "UPDATE user_credentials SET locked_until = '2099-01-01 00:00:00' WHERE user_id = ?",
            (engineer_id,),
        )
    page.goto(f"{live_server}/admin/users/{engineer_id}")
    page.locator("button:has-text('Unlock')").click()
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_role_permission_denials_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    # Anonymous visitors are redirected to sign in rather than shown an admin page.
    page.goto(f"{live_server}/admin")
    expect(page.locator("h1")).to_contain_text("Sign in")

    # Every non-admin role is denied the admin-only permission with a 403 page.
    for username in ("john", "validation-lead", "manager"):
        login(page, live_server, username)
        response = page.goto(f"{live_server}/admin")
        assert response is not None and response.status == 403
        expect(page.locator("h1")).to_contain_text("Not allowed")
        sign_out(page)

    # Admin holds the permission and reaches the page.
    use_actor(page, live_server, "admin1")
    response = page.goto(f"{live_server}/admin")
    assert response is not None and response.status == 200
    expect(page.locator("h1")).to_contain_text("Administration")
    sign_out(page)
    # A denied page deliberately returns 403, which the browser logs as a resource error.
    assert all("403 (Forbidden)" in error for error in console_errors)


def test_login_next_redirect_and_signed_out_notice(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.goto(f"{live_server}/entries/new?work_date=2026-11-27")
    expect(page).to_have_url(re.compile(r"/login\?next="))
    page.fill("#f-email", "john.sample@pfizer.com")
    page.fill("#f-password", TEST_PASSWORD)
    page.click("button:has-text('Sign in')")
    expect(page).to_have_url(re.compile(r"/entries/new\?work_date=2026-11-27"))
    expect(page.locator("#f-work_date")).to_have_value("2026-11-27")

    ui_sign_out(page)
    expect(page).to_have_url(re.compile(r"/login\?reason=signed_out"))
    expect(page.locator(".alert-info")).to_contain_text("You have signed out.")
    assert console_errors == []


def test_csrf_expired_login_form(page: Page, live_server: str) -> None:
    page.goto(f"{live_server}/login")
    page.evaluate("() => document.querySelector(\"input[name='csrf_token']\").remove()")
    page.fill("#f-email", "john.sample@pfizer.com")
    page.fill("#f-password", TEST_PASSWORD)
    with page.expect_navigation() as navigation:
        page.click("button:has-text('Sign in')")
    assert navigation.value is not None and navigation.value.status == 403
    expect(page.locator("h1")).to_contain_text("Sign in")
    expect(page.locator("main")).to_contain_text("The page expired. Reload and try again.")


def test_session_ended_and_expired_notices(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    # Revoking the session version ends the session server-side.
    login(page, live_server, "john")
    with sqlite3.connect(live_database) as connection:
        connection.execute(
            "UPDATE user_credentials SET session_version = session_version + 1 WHERE user_id = "
            "(SELECT id FROM users WHERE username = 'john')"
        )
    page.goto(f"{live_server}/entries")
    expect(page).to_have_url(re.compile(r"/login\?.*reason=session_ended"))
    expect(page.locator(".alert-warning")).to_contain_text(
        "signed out because your password was reset"
    )

    # Losing the session cookie while the signed-in marker remains shows the expired notice.
    login(page, live_server, "john")
    page.context.add_cookies(
        [{"name": "dt_session", "value": "", "url": live_server, "expires": 0}]
    )
    page.goto(f"{live_server}/entries")
    expect(page).to_have_url(re.compile(r"/login\?.*reason=expired"))
    expect(page.locator(".alert-warning")).to_contain_text("Your session expired. Sign in again.")
    assert console_errors == []


def test_account_lockout_after_repeated_failures(
    page: Page, live_server: str, live_database: Path
) -> None:
    with sqlite3.connect(live_database) as connection:
        engineer_id = connection.execute(
            "SELECT id FROM users WHERE username = 'engineer2'"
        ).fetchone()[0]
    try:
        page.goto(f"{live_server}/login")
        for attempt in range(1, 10):
            page.fill("#f-email", "engineer2.sample@pfizer.com")
            page.fill("#f-password", "Wrong-Password-123")
            page.click("button:has-text('Sign in')")
            left = 10 - attempt
            expect(page.locator("#password-error")).to_contain_text(
                f"{left} attempt{'s' if left != 1 else ''} left"
            )
        page.fill("#f-email", "engineer2.sample@pfizer.com")
        page.fill("#f-password", "Wrong-Password-123")
        page.click("button:has-text('Sign in')")
        expect(page.locator("#email-error")).to_contain_text("Account locked until")
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute(
                "UPDATE user_credentials SET failed_attempts = 0, locked_until = NULL"
                " WHERE user_id = ?",
                (engineer_id,),
            )


def test_registration_validation_rules(page: Page, live_server: str) -> None:
    page.goto(f"{live_server}/register")
    expect(page.locator("#f-requested_role option[value='admin']")).to_have_attribute(
        "disabled", ""
    )
    expect(page.locator("#role-help")).to_contain_text("pending Admin approval")
    page.fill("#f-display_name", "Validation User")
    page.fill("#f-email", "validation.user@pfizer.com")

    page.fill("#f-password", "short")
    page.fill("#f-confirm_password", "short")
    page.click("button:has-text('Register')")
    expect(page.locator("#password-error")).to_contain_text("Use at least 12 characters")

    page.fill("#f-password", "validation.user@pfizer.com")
    page.fill("#f-confirm_password", "validation.user@pfizer.com")
    page.click("button:has-text('Register')")
    expect(page.locator("#password-error")).to_contain_text("can't be your email address")

    page.fill("#f-password", "Valid-Password-123")
    page.fill("#f-confirm_password", "Different-Password-123")
    page.click("button:has-text('Register')")
    expect(page.locator("#confirm_password-error")).to_contain_text("The passwords don't match.")

    page.fill("#f-email", "john.sample@pfizer.com")
    page.fill("#f-password", "Valid-Password-123")
    page.fill("#f-confirm_password", "Valid-Password-123")
    page.click("button:has-text('Register')")
    expect(page.locator("#email-error")).to_contain_text("An account already uses this email.")


def test_five_actor_security_matrix(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    # Anonymous visitors are redirected before any page renders.
    page.goto(f"{live_server}/entries")
    expect(page).to_have_url(re.compile(r"/login\?next="))

    # Engineer: personal dashboard only, no admin link, own entry form works, admin URL denied.
    login(page, live_server, "john")
    expect(page.locator("#team-dashboard")).to_have_count(0)
    expect(page.locator("#sidebar a[href='/admin']")).to_have_count(0)
    page.goto(f"{live_server}/entries/new?work_date=2026-11-27")
    expect(page.locator("#f-work_date")).to_have_value("2026-11-27")
    response = page.goto(f"{live_server}/admin")
    assert response is not None and response.status == 403
    sign_out(page)

    # Lead: team dashboard, still no admin link.
    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/")
    page.click("#tab-team-portfolio-btn")
    expect(page.locator("#team-dashboard")).to_be_visible()
    expect(page.locator("#sidebar a[href='/admin']")).to_have_count(0)
    sign_out(page)

    # Manager: team dashboard with the engineer filter and project-request link.
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/")
    page.click("#tab-team-portfolio-btn")
    expect(page.locator("#team-dashboard")).to_be_visible()
    expect(page.locator("#d-user")).to_be_visible()
    expect(page.locator("#sidebar a[href='/project-requests']")).to_be_visible()
    sign_out(page)

    # Admin: administration link and user management page.
    login(page, live_server, "admin1")
    expect(page.locator("#sidebar a[href='/admin']")).to_be_visible()
    page.goto(f"{live_server}/admin/users")
    expect(page.locator("h1")).to_contain_text("Users")
    sign_out(page)
    assert all("403 (Forbidden)" in error for error in console_errors)


def test_admin_backup_creation_lists_file(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    backups_dir = live_database.with_name("backups")
    before = {path.name for path in backups_dir.glob("*.db")} if backups_dir.exists() else set()
    try:
        use_actor(page, live_server, "admin1")
        page.goto(f"{live_server}/admin/backups")
        if page.locator("text=No backups found.").count():
            expect(page.locator("text=No backups found.")).to_be_visible()
        page.click("button:has-text('Create backup now')")
        expect(page.locator(".alert-success")).to_contain_text("Backup created:")
        expect(page.locator("table")).to_contain_text(".db")
        expect(page.locator("main")).to_contain_text("Size")
        page.reload()
        expect(page.locator("table")).to_contain_text(".db")
        sign_out(page)
        assert console_errors == []
    finally:
        if backups_dir.exists():
            created = {path.name for path in backups_dir.glob("*.db")} - before
            for name in created:
                (backups_dir / name).unlink(missing_ok=True)


def test_audit_deep_filters_and_empty_state(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/audit")
    page.fill("#a-start", "2026-12-30")
    page.fill("#a-end", "2026-12-01")
    page.click("button:has-text('Filter')")
    expect(page.locator("#error-summary")).to_contain_text(
        "The start date must be on or before the end."
    )

    page.goto(f"{live_server}/audit")
    page.fill("#a-id", "999999")
    page.click("button:has-text('Filter')")
    expect(page.locator("main")).to_contain_text("No audit records match.")

    page.goto(f"{live_server}/audit?tab=requests")
    page.fill("#a-status", "200")
    page.fill("#a-path", "/entries")
    page.click("button:has-text('Filter')")
    expect(page.locator("#a-status")).to_have_value("200")
    expect(page.locator("#a-path")).to_have_value("/entries")
    expect(page.locator("main")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_admin_teams_capacity_forecast_and_bulk_review(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/teams")
    expect(page.locator("h1")).to_contain_text("Teams")
    page.fill("#t-name", "Browser Team")
    page.fill("#t-code", "BTEAM")
    page.select_option("#t-lead", label="Validation Lead")
    page.select_option("#t-mgr", label="Team Manager")
    page.click("form[action='/admin/teams'] button[type='submit']")
    expect(page.locator(".alert-success")).to_contain_text("created")
    row = page.locator("tr:has-text('BTEAM')")
    row.locator("select[name='lead_user_id']").select_option(label="Validation Lead")
    row.locator("select[name='manager_user_id']").select_option(label="Team Manager")
    row.locator("button[type='submit']").click()
    expect(page.locator(".alert-success")).to_contain_text("updated")

    page.goto(f"{live_server}/capacity/forecast")
    expect(page.locator("h1")).to_contain_text("Capacity Forecast")
    page.goto(f"{live_server}/")
    page.click("#tab-team-portfolio-btn")
    summary = page.locator("summary", has_text="Pending reviews")
    if summary.count() and page.locator("input[name='entry_ids']").first.is_hidden():
        summary.first.click()
    checkbox = page.locator("input[name='entry_ids']").first
    if checkbox.count():
        checkbox.check()
        page.locator("button:has-text('Mark selected reviewed')").first.click()
        expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_phase_update_settings_and_job_function_lookup(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id, phase_id = connection.execute(
            "SELECT p.id, ph.id FROM projects p JOIN project_phases ph ON ph.project_id = p.id "
            "WHERE p.code = 'P1' ORDER BY ph.sequence LIMIT 1"
        ).fetchone()
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/projects/{project_id}?tab=plan")
    row = page.locator(f"form[action='/projects/{project_id}/phases/{phase_id}']")
    row.locator("input[name='progress_pct']").fill("30")
    row.locator("select[name='status']").select_option("in_progress")
    row.locator("button[type='submit']").click()
    expect(page.locator(".alert-success")).to_contain_text("updated")

    page.goto(f"{live_server}/admin/settings")
    page.fill("#s-end_of_day_time", "22:30")
    page.locator("#s-reportable_entry_statuses-locked").click()
    page.click("button[data-confirm='Save setting changes?']")
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_contain_text("setting")

    page.goto(f"{live_server}/admin/lookups/job-functions")
    expect(page.locator("h1")).to_contain_text("Lookup values")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    page.fill("form[action='/admin/lookups/activity-types'] input[name='code']", "browser_kind")
    page.fill("form[action='/admin/lookups/activity-types'] input[name='label']", "Browser kind")
    page.fill("form[action='/admin/lookups/activity-types'] input[name='sort_order']", "77")
    page.check("form[action='/admin/lookups/activity-types'] input[name='is_testing']")
    page.check("form[action='/admin/lookups/activity-types'] input[name='is_active']")
    page.click("form[action='/admin/lookups/activity-types'] button[type='submit']")
    expect(page.locator(".alert-success")).to_contain_text("saved")
    sign_out(page)
    assert console_errors == []


def test_section11_settings_and_lookup_copy_are_human_readable(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/settings")
    expect(page.locator("body")).not_to_contain_text("standard_workday_hours")
    page.goto(f"{live_server}/admin/lookups")
    expect(page).to_have_url(f"{live_server}/admin/lookups/activity-types")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    expect(page.locator("main label[for^='l-']").first).to_contain_text("Label for")
    expect(page.locator("main label[for^='o-']").first).to_contain_text("Order for")
    expect(page.locator(".lookup-table thead")).to_contain_text("Code")
    expect(page.locator(".lookup-table thead")).to_contain_text("Label")
    expect(page.locator(".lookup-table thead")).to_contain_text("Active")
    sign_out(page)
    assert console_errors == []


def test_lookup_table_columns_align_across_rows(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    expect(page.locator(".lookup-table thead")).to_be_visible()
    headers = [text.strip() for text in page.locator(".lookup-table thead th").all_text_contents()]
    assert headers[:5] == ["Code", "Label", "Order", "Testing", "Active"], headers
    rows = page.locator("tr[data-lookup-item]")
    assert rows.count() >= 2
    first = page.evaluate(
        """() => {
          const rows = [...document.querySelectorAll('tr[data-lookup-item]')].slice(0, 2);
          return rows.map((row) => {
            const labelRect = row.querySelector("input[name='label']").getBoundingClientRect();
            const orderRect = row.querySelector("input[name='sort_order']").getBoundingClientRect();
            const saveRect = row.querySelector("button[type='submit']").getBoundingClientRect();
            const codeRect = row.querySelector("code").getBoundingClientRect();
            return {
              labelLeft: labelRect.left,
              labelWidth: labelRect.width,
              orderLeft: orderRect.left,
              orderWidth: orderRect.width,
              saveRight: saveRect.right,
              codeWidth: codeRect.width,
            };
          });
        }"""
    )
    assert first[0]["labelWidth"] >= 180, first
    assert first[0]["orderWidth"] <= 110, first
    assert abs(first[0]["labelLeft"] - first[1]["labelLeft"]) <= 1, first
    assert abs(first[0]["orderLeft"] - first[1]["orderLeft"]) <= 1, first
    assert abs(first[0]["saveRight"] - first[1]["saveRight"]) <= 1, first
    sign_out(page)
    assert console_errors == []


def test_followups_table_shows_status_and_priority_in_separate_columns(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/followups")
    header = page.locator("thead tr").first
    expect(header).to_contain_text("Review owner")
    expect(header).to_contain_text("Due")
    expect(header).to_contain_text("Status")
    expect(header).to_contain_text("Priority")
    row = page.locator("tbody tr").first
    expect(row).to_be_visible()
    cells = row.locator("td")
    assert cells.count() == 8
    expect(cells.nth(6).locator(".status-badge")).to_have_count(1)
    expect(cells.nth(7).locator(".status-badge")).to_have_count(1)
    due_box = cells.nth(5).bounding_box()
    assert due_box and due_box["width"] >= 90, due_box
    sign_out(page)
    assert console_errors == []


def test_notifications_do_not_repeat_title_text_as_summary(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        admin_id = connection.execute("SELECT id FROM users WHERE username = 'admin1'").fetchone()[
            0
        ]
        connection.execute(
            "INSERT INTO notifications (recipient_user_id, actor_user_id, category, entity_type,"
            " entity_id, title, summary, link_url, is_read, created_at)"
            " VALUES (?, NULL, 'raid', 'blocker', 1, ?, ?, '/raid', 0, CURRENT_TIMESTAMP)",
            (
                admin_id,
                "Admin logged blocker: MES-DEDUPE staging credentials pending",
                "MES-DEDUPE staging credentials pending",
            ),
        )
        connection.commit()
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/notifications")
    row = page.locator(".list-group-item", has_text="MES-DEDUPE staging credentials pending")
    expect(row).to_have_count(1)
    assert row.inner_text().count("MES-DEDUPE staging credentials pending") == 1
    expect(row.locator(".notification-row-summary")).to_have_count(0)

    page.goto(f"{live_server}/")
    page.click("#notification-bell-btn")
    page.wait_for_selector(".notification-menu-list", timeout=5000)
    item = page.locator(".notification-item", has_text="MES-DEDUPE staging credentials pending")
    expect(item).to_have_count(1)
    assert item.inner_text().count("MES-DEDUPE staging credentials pending") == 1
    expect(item.locator(".notification-item-summary")).to_have_count(0)
    sign_out(page)
    assert console_errors == []


def test_backups_restore_command_is_a_code_block_with_copy_button(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/backups")
    command = page.locator("#backup-restore-command")
    expect(command).to_be_visible()
    expect(command).to_have_text("python -m app.cli restore <file> --yes")
    copy_button = page.locator("[data-copy-target='#backup-restore-command']")
    expect(copy_button).to_be_visible()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    copy_button.click()
    expect(copy_button.locator("[data-copy-label]")).to_have_text("Copied")
    assert (
        page.evaluate("navigator.clipboard.readText()") == "python -m app.cli restore <file> --yes"
    )
    sign_out(page)
    assert console_errors == []


def test_admin_lookup_mobile_layout_and_dirty_row_highlight(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/admin/lookups/activity-types")
    expect(page.locator(".lookup-table")).to_be_visible()
    width = page.evaluate("() => document.querySelector('.lookup-table').scrollWidth")
    assert width < 1200, f"Lookup table exploded horizontally on mobile: {width}px"

    page.set_viewport_size({"width": 1280, "height": 800})
    row = page.locator("tr[data-lookup-item]").first
    label_input = row.locator("input[name='label']")
    original = label_input.input_value()
    label_input.fill(f"{original} updated")
    expect(row).to_have_class(re.compile(r"lookup-row-dirty"))
    expect(row.locator("button[type='submit']")).to_have_text("Save*")
    label_input.fill(original)
    expect(row.locator("button[type='submit']")).to_have_text("Save")
    sign_out(page)
    assert console_errors == []


def test_admin_settings_dirty_counter_and_discard(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/settings")
    expect(page.locator("#settings-dirty-count")).to_have_text("No unsaved changes")
    expect(page.locator("#settings-discard-btn")).to_be_disabled()
    page.fill("#s-max_future_days", "5")
    expect(page.locator("#settings-dirty-count")).to_have_text("1 unsaved change")
    expect(page.locator("#settings-discard-btn")).to_be_enabled()
    page.click("#settings-discard-btn")
    expect(page.locator("#settings-dirty-count")).to_have_text("No unsaved changes")
    expect(page.locator("#settings-discard-btn")).to_be_disabled()
    sign_out(page)
    assert console_errors == []

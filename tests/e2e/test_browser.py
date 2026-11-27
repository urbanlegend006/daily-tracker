"""Browser tests (Playwright). Skipped automatically when Playwright or its browser is missing."""

import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.conftest import TEST_PASSWORD

playwright_api = pytest.importorskip("playwright.sync_api")
Page = playwright_api.Page
expect = playwright_api.expect

ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def live_database(template_db: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    database = tmp_path_factory.mktemp("browser") / "browser.db"
    shutil.copy(template_db, database)
    return database


@pytest.fixture(scope="module")
def live_server(live_database: Path) -> Iterator[str]:
    database = live_database
    port = _free_port()
    environment = {
        **os.environ,
        "DATABASE_PATH": str(database),
        "AUDIT_DATABASE_PATH": str(database.with_name("browser-audit.db")),
        "ARCHIVE_DIR": str(database.with_name("archive")),
        "APP_ENV": "development",
        "LOG_LEVEL": "WARNING",
    }
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"{base}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("Live server did not start")
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture
def console_errors(page: Page) -> list[str]:
    errors: list[str] = []
    page.on(
        "console", lambda message: errors.append(message.text) if message.type == "error" else None
    )
    page.on("pageerror", lambda error: errors.append(str(error)))
    return errors


def login(page: Page, base: str, username: str, password: str = TEST_PASSWORD) -> None:
    """Sign in a sample user (their sign-in email is `<username>.sample@pfizer.com`)."""
    page.goto(f"{base}/login")
    page.fill("#f-email", f"{username}.sample@pfizer.com")
    page.fill("#f-password", password)
    page.click("button:has-text('Sign in')")
    expect(page.locator("h1")).to_contain_text("Dashboard")


def test_activity_log_failure_warns_without_blocking(
    page: Page, live_server: str, live_database: Path
) -> None:
    with sqlite3.connect(live_database) as connection:
        connection.execute(
            "CREATE TRIGGER reject_browser_activity BEFORE INSERT ON request_logs "
            "BEGIN SELECT RAISE(ABORT, 'activity unavailable'); END"
        )
    try:
        page.goto(f"{live_server}/login")
        expect(page.get_by_role("alert")).to_contain_text("activity log could not be saved")
        expect(page.locator("#f-email")).to_be_visible()
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute("DROP TRIGGER reject_browser_activity")


def test_entry_retry_preserves_values_and_submit_intent(
    page: Page, live_server: str, live_database: Path
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-23")
    page.fill("#f-general_notes", "First line\nSecond line")
    with sqlite3.connect(live_database) as connection:
        connection.execute(
            "CREATE TRIGGER reject_browser_audit BEFORE INSERT ON audit_events "
            "BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"
        )
    try:
        page.click("button[value='draft']")
        expect(page.get_by_role("alertdialog")).to_contain_text("not saved")
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute("DROP TRIGGER reject_browser_audit")
    page.click("button:has-text('Yes, try again')")
    expect(page.locator(".alert-success")).to_contain_text("Draft saved")
    with sqlite3.connect(live_database) as connection:
        assert (
            connection.execute(
                "SELECT count(*) FROM daily_entries WHERE work_date = '2026-11-23'"
            ).fetchone()[0]
            == 1
        )
        notes = connection.execute(
            "SELECT general_notes FROM daily_entries WHERE work_date = '2026-11-23'"
        ).fetchone()[0]
        assert notes.replace("\r\n", "\n") == "First line\nSecond line"


def test_entry_form_dynamic_sections_validation_and_totals(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-19")
    expect(page.locator("#totals-panel")).to_contain_text("Available capacity")

    page.click("#add-work")
    page.click("#add-work")
    expect(page.locator(".work-row")).to_have_count(2)
    page.locator(".work-row").nth(1).locator(".remove-work").click()
    expect(page.locator(".work-row")).to_have_count(1)

    row = page.locator(".work-row").first
    phase = row.locator('[data-field="phase_id"]')
    expect(phase).to_be_disabled()
    expect(phase).to_contain_text("Select a project first")
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    expect(phase).to_be_enabled()
    expect(phase).to_contain_text("Test Execution")
    phase.select_option(label="Test Execution")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    expect(row.locator(".metric-details")).to_have_attribute("open", "")
    row.locator('[data-field="title"]').fill("Browser automation run")
    row.locator('[data-field="hours"]').fill("8")
    row.locator(".add-metric").click()
    row.locator(".add-metric").click()
    expect(row.locator(".metric-group")).to_have_count(2)
    row.locator(".metric-group").nth(1).locator(".remove-metric").click()
    group = row.locator(".metric-group").first
    group.locator('[data-field="testing_category_id"]').select_option(label="UI")
    group.locator('[data-field="executed"]').fill("4")
    group.locator('[data-field="passed"]').fill("5")
    expect(group.locator(".metric-check")).to_contain_text("cannot exceed executed")
    expect(page.locator("#totals-panel")).to_contain_text("Must be fixed before submission")

    page.click("button[value='draft']")
    expect(page.locator("#client-errors")).to_contain_text("cannot exceed executed")
    group.locator('[data-field="passed"]').fill("3")
    group.locator('[data-field="failed"]').fill("1")
    expect(page.locator('#totals-panel [data-total="utilization"]')).to_have_text("100%")
    expect(page.locator("#totals-panel")).to_contain_text("pass 75%")

    page.click("button[value='draft']")
    expect(page.locator(".alert-success")).to_contain_text("Draft saved")
    expect(page.locator('[data-metric="ui"] [data-rate="pass"]')).to_have_text("75%")
    assert console_errors == []


def test_unsaved_change_warning(page: Page, live_server: str) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-20")
    page.fill("#f-general_notes", "Unsaved text")
    dialogs: list[str] = []
    page.on("dialog", lambda dialog: (dialogs.append(dialog.type), dialog.dismiss()))
    page.close(run_before_unload=True)
    page.wait_for_timeout(300)
    assert dialogs == ["beforeunload"]


def test_search_role_visibility_and_mobile_navigation(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "validation-lead")
    nav = page.locator("#sidebar")
    expect(nav).to_contain_text("Project Onboarding")
    expect(nav).not_to_contain_text("Administration")
    page.goto(f"{live_server}/search/activity")
    page.fill("#s-work_date", "2026-11-16")
    page.click("button:has-text('Search')")
    expect(page.locator("[data-entry-id]")).to_have_count(1)
    page.locator("details summary").first.click()
    expect(page.locator('[data-total="tests"]').first).to_have_text("29 / 13 / 16")
    page.fill("#s-work_date", "2020-01-01")
    page.click("button:has-text('Search')")
    expect(page.locator("#results")).to_contain_text("No activity matches")

    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(f"{live_server}/")
    expect(page.locator("#sidebar")).not_to_be_visible()
    page.click("button[aria-controls='sidebar']")
    expect(page.locator("#sidebar")).to_be_visible()
    assert console_errors == []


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
    expect(page.locator("header")).to_contain_text("Automation Engineer")
    nav = page.locator("#sidebar")
    expect(nav).to_contain_text("New Daily Entry")
    expect(nav).not_to_contain_text("Project Onboarding")
    expect(nav).not_to_contain_text("Administration")


def test_dashboard_and_progress_charts_render(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.goto(f"{live_server}/?work_date=2026-11-16")
    expect(page.locator("[data-testid='team-summary']")).to_contain_text("2026")
    expect(page.locator("#chart-tests svg")).to_have_count(1)
    expect(page.locator("#chart-progress")).to_contain_text("no data")
    page.goto(f"{live_server}/projects/progress?project_id=2")
    expect(page.locator("#c-execution svg")).to_have_count(1)
    expect(page.locator("#c-effort svg")).to_have_count(1)
    assert console_errors == []

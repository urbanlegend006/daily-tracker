"""Browser tests (Playwright). Skipped automatically when Playwright or its browser is missing."""

import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest

from tests.conftest import TEST_PASSWORD
from tests.e2e import coverage_tracker

playwright_api = pytest.importorskip("playwright.sync_api")
Page = playwright_api.Page
expect = playwright_api.expect
axe_api = pytest.importorskip("axe_playwright_python.sync_playwright")
Axe = axe_api.Axe

ROOT = Path(__file__).resolve().parents[2]

# Sample sign-ins mapped to their seeded role level. Anonymous access is recorded
# automatically by the coverage tracker when an auth page is requested.
ROLE_BY_USER = {
    "admin1": "admin",
    "admin2": "admin",
    "validation-lead": "lead",
    "manager": "manager",
    "john": "engineer",
    "engineer2": "engineer",
}


@pytest.fixture(scope="session", autouse=True)
def _write_coverage_ledger() -> Iterator[None]:
    coverage_tracker.RECORDED.clear()
    coverage_tracker.RECORDED_FIELDS.clear()
    coverage_tracker.RECORDED_SCRIPTS.clear()
    coverage_tracker.RECORDED_ACTORS.clear()
    coverage_tracker.RECORDED_SERVER_ERRORS.clear()
    yield
    coverage_tracker.write_ledger()
    coverage_tracker.write_fields()
    coverage_tracker.write_scripts()
    coverage_tracker.write_actors()
    coverage_tracker.write_server_errors()


@pytest.fixture(autouse=True)
def _record_coverage(page: Page) -> None:
    page.on("request", coverage_tracker.note_request)
    page.on("response", coverage_tracker.note_response)


_FIELD_INIT = """
(function () {
  var KEY = '__dt_fields';
  var set = new Set(JSON.parse(window.localStorage.getItem(KEY) || '[]'));
  ['input', 'change'].forEach(function (ev) {
    document.addEventListener(ev, function (e) {
      var el = e.target;
      if (el && el.name) {
        set.add(el.name);
        try { window.localStorage.setItem(KEY, JSON.stringify(Array.from(set))); } catch (err) {}
      }
    }, true);
  });
})();
"""


@pytest.fixture(autouse=True)
def _record_fields(page: Page) -> Iterator[None]:
    page.add_init_script(_FIELD_INIT)
    yield
    try:
        names = page.evaluate(
            "() => JSON.parse(window.localStorage.getItem('__dt_fields') || '[]')"
        )
    except Exception:
        names = []
    coverage_tracker.note_fields(names)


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
        "ARCHIVE_DIR": str(database.with_name("archive")),
        "BACKUP_DIR": str(database.with_name("backups")),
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
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for _ in range(300):
            try:
                with opener.open(f"{base}/health", timeout=1) as response:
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
    role = ROLE_BY_USER.get(username)
    if role:
        coverage_tracker.note_actor(role)
    page.goto(f"{base}/login")
    page.fill("#f-email", f"{username}.sample@pfizer.com")
    page.fill("#f-password", password)
    page.click("button:has-text('Sign in')")
    expect(page.locator("h1")).to_contain_text("Dashboard")


def sign_out(page: Page) -> None:
    sidebar = page.locator("#sidebar")
    if not sidebar.is_visible():
        page.click("button[aria-controls='sidebar']")
    page.click("#sidebar-user-toggle")
    page.click(".sidebar-user-menu button:has-text('Sign out')")


def test_activity_log_failure_warns_without_blocking(
    page: Page, live_server: str, live_database: Path
) -> None:
    with sqlite3.connect(live_database) as connection:
        connection.execute(
            "CREATE TRIGGER reject_browser_activity BEFORE INSERT ON request_logs "
            "BEGIN SELECT RAISE(ABORT, 'activity unavailable'); END"
        )
    try:
        # Only writes, errors and slow requests are logged; a 404 is logged and fails here.
        page.goto(f"{live_server}/no-such-page")
        expect(page.get_by_text("activity log could not be saved")).to_be_visible()
        page.goto(f"{live_server}/login")
        expect(page.locator("#f-email")).to_be_visible()
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute("DROP TRIGGER reject_browser_activity")


def test_entry_retry_preserves_values_and_submit_intent(
    page: Page, live_server: str, live_database: Path
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-23")
    page.click("#nonproject-heading")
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

    # One active editor; Add drafts it as a compact row and opens a fresh editor.
    expect(page.locator(".work-row")).to_have_count(1)
    page.locator(".work-row").first.locator('[data-field="project_id"]').select_option(
        label="P1 — Project 1"
    )
    page.locator(".work-row").first.locator('[data-field="activity_type_id"]').select_option(
        label="UI automation"
    )
    page.locator(".work-row").first.locator('[data-field="title"]').fill("First project work")
    page.click("#add-work")
    expect(page.locator(".work-row")).to_have_count(2)
    page.locator(".work-row").nth(1).locator(".remove-work").click()
    expect(page.locator(".work-row")).to_have_count(1)
    # Remove the drafted row and open a fresh editor for the remaining assertions.
    page.locator(".work-row").first.locator(".remove-work").click()
    expect(page.locator(".work-row")).to_have_count(0)
    page.click("#add-work")
    expect(page.locator(".work-row")).to_have_count(1)

    row = page.locator(".work-row").first
    phase = row.locator('[data-field="phase_id"]')
    expect(phase).to_be_disabled()
    expect(phase).to_contain_text("Select a project first")
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    expect(phase).to_be_enabled()
    expect(phase).to_contain_text("Test Automation Execution")
    phase.select_option(label="Test Automation Execution")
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
    page.click("#nonproject-heading")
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
    expect(nav).to_contain_text("Project Requests")
    expect(nav).not_to_contain_text("Project Onboarding")
    expect(nav).not_to_contain_text("Administration")
    page.goto(f"{live_server}/search/activity")
    page.fill("#s-work_date", "2026-11-16")
    page.click("button:has-text('Search')")
    expect(page.locator("[data-entry-id]")).to_have_count(1)
    page.locator("details summary").first.click()
    expect(page.locator('[data-total="tests"]').first).to_have_text("29 / 13 / 16 / 0 / 0")
    page.fill("#s-work_date", "2020-01-01")
    page.click("button:has-text('Search')")
    expect(page.locator("#results")).to_contain_text("No activity matches")

    page.goto(f"{live_server}/")
    page.select_option("#p-period", "30")
    expect(page.locator("#p-start")).not_to_have_value("")
    expect(page.locator("#p-end")).not_to_have_value("")
    page.click("#tab-team-portfolio-btn")
    page.select_option("#d-period", "90")
    expect(page.locator("#d-start")).not_to_have_value("")
    expect(page.locator("#d-end")).not_to_have_value("")
    page.fill("#d-work_date", "2026-11-16")
    expect(page.locator("#d-start")).to_have_value("")
    expect(page.locator("#d-end")).to_have_value("")
    page.select_option("#d-period", "7")
    expect(page.locator("#d-work_date")).to_have_value("")
    expect(page.locator("#d-start")).not_to_have_value("")
    page.click("#sidebar-user-toggle")
    expect(page.locator("#sidebar-user-menu")).to_be_visible()
    expect(page.locator("#sidebar-user-menu")).to_contain_text("Change password")

    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(f"{live_server}/")
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0, page.evaluate(
        """() => [...document.querySelectorAll('body *')]
          .map((el) => ({
            tag: el.tagName,
            cls: el.className,
            right: el.getBoundingClientRect().right,
          }))
          .filter((item) => item.right > window.innerWidth + 1)
          .slice(0, 12)"""
    )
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
    expect(page.locator("#sidebar-user-toggle")).to_be_visible()
    nav = page.locator("#sidebar")
    expect(nav).to_contain_text("New daily entry")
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

    page.goto(f"{live_server}/")
    page.evaluate(
        """() => {
          const data = document.createElement("script");
          data.type = "application/json";
          data.id = "zero-chart-data";
          data.textContent = JSON.stringify({
            type: "line",
            title: "Zero observation",
            x_label: "Date",
            y_label: "Value",
            categories: ["A", "B"],
            series: [{ name: "Measured", data: [0, 0] }],
          });
          document.body.append(data);
          const node = document.createElement("div");
          node.id = "zero-chart";
          node.dataset.chart = "zero-chart";
          document.body.append(node);
          window.dispatchEvent(new Event("dt:themechange"));
        }"""
    )
    expect(page.locator("#zero-chart svg")).to_have_count(1)
    assert "no data" not in page.locator("#zero-chart").inner_text().lower()
    assert console_errors == []


def test_theme_toggle_persists_across_pages_and_rethemes_charts(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.goto(f"{live_server}/login")
    html = page.locator("html")
    toggle = page.locator("#theme-toggle")
    expect(html).to_have_attribute("data-theme", "light")
    expect(html).to_have_attribute("data-bs-theme", "light")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    light_tokens = page.evaluate(
        """() => {
          const root = getComputedStyle(document.documentElement);
          const button = getComputedStyle(document.querySelector('.btn-primary'));
          return {
            app: root.getPropertyValue('--dt-bg-app').trim(),
            link: root.getPropertyValue('--dt-text-link').trim(),
            themeColor: document.querySelector('meta[name="theme-color"]').content,
            buttonBackground: button.backgroundColor,
            buttonColor: button.color,
          };
        }"""
    )
    assert light_tokens == {
        "app": "#f5f5f9",
        "link": "#0000c9",
        "themeColor": "#F5F5F9",
        "buttonBackground": "rgb(46, 41, 255)",
        "buttonColor": "rgb(255, 255, 255)",
    }

    light_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    toggle.click()
    expect(html).to_have_attribute("data-theme", "dark")
    expect(html).to_have_attribute("data-bs-theme", "dark")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("localStorage.getItem('dt-theme')") == "dark"
    dark_tokens = page.evaluate(
        """() => {
          const root = getComputedStyle(document.documentElement);
          const button = getComputedStyle(document.querySelector('.btn-primary'));
          return {
            app: root.getPropertyValue('--dt-bg-app').trim(),
            link: root.getPropertyValue('--dt-text-link').trim(),
            themeColor: document.querySelector('meta[name="theme-color"]').content,
            buttonBackground: button.backgroundColor,
            buttonColor: button.color,
          };
        }"""
    )
    assert dark_tokens == {
        "app": "#11131b",
        "link": "#9cc0ff",
        "themeColor": "#181b26",
        "buttonBackground": "rgb(46, 41, 255)",
        "buttonColor": "rgb(255, 255, 255)",
    }
    dark_bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
    assert dark_bg != light_bg

    login(page, live_server, "manager")
    page.goto(f"{live_server}/?work_date=2026-11-16")
    expect(html).to_have_attribute("data-theme", "dark")
    expect(page.locator("#chart-tests svg")).to_have_count(1)
    header_bg = page.evaluate(
        "getComputedStyle(document.querySelector('.card-header.bg-white')).backgroundColor"
    )
    assert header_bg != "rgb(255, 255, 255)"

    page.locator("#theme-toggle").click()
    expect(html).to_have_attribute("data-theme", "light")
    expect(page.locator("#chart-tests svg")).to_have_count(1)
    assert console_errors == []


def test_ux_page_patterns(page: Page, live_server: str, console_errors: list[str]) -> None:
    login(page, live_server, "john")

    # Untouched entry shows a neutral readiness state; problems appear after an attempt.
    page.goto(f"{live_server}/entries/new?work_date=2026-11-27")
    expect(page.locator("#totals-panel dl.summary-list").first).to_be_visible()
    problems = page.locator("#totals-panel .summary-problems")
    expect(problems).to_have_count(1)
    expect(problems).to_be_hidden()
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    expect(problems).to_be_visible()

    page.goto(f"{live_server}/raid?tab=risks")
    expect(page.locator(".matrix-summary")).to_contain_text("Open risks in scope")
    expect(page.locator(".matrix-summary .matrix-total")).to_be_visible()
    sign_out(page)

    login(page, live_server, "manager")
    page.goto(f"{live_server}/reports")
    assert (
        page.evaluate("getComputedStyle(document.querySelector('.export-link')).whiteSpace")
        == "nowrap"
    )

    page.goto(f"{live_server}/project-requests")
    details = page.locator("form details").first
    expect(details.locator("summary")).to_contain_text("More details")
    expect(page.locator("#rq-desc")).to_be_hidden()
    details.locator("summary").click()
    expect(page.locator("#rq-desc")).to_be_visible()
    sign_out(page)
    # Attempting an empty entry deliberately produces a validation response.
    assert all("422 (Unprocessable Content)" in error for error in console_errors)


def test_design_system_surfaces_and_controls(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.goto(f"{live_server}/login")
    hero = page.locator(".auth-hero")
    expect(hero).to_be_visible()
    assert "linear-gradient" in page.evaluate(
        "getComputedStyle(document.querySelector('.auth-hero')).backgroundImage"
    )

    login(page, live_server, "manager")
    page.goto(f"{live_server}/")
    expect(page.locator(".text-eyebrow").first).to_be_visible()
    styles = page.evaluate(
        """() => {
          const header = getComputedStyle(document.querySelector('.app-header'));
          const primary = getComputedStyle(document.querySelector('.btn-primary'));
          const card = getComputedStyle(document.querySelector('.dashboard-toolbar'));
          return {
            headerShadow: header.boxShadow,
            primaryRadius: primary.borderRadius,
            primaryBorder: primary.borderTopWidth,
            cardRadius: card.borderRadius,
          };
        }"""
    )
    assert styles["headerShadow"] != "none"
    assert styles["primaryRadius"] == "9999px"
    assert styles["primaryBorder"] == "2px"
    assert styles["cardRadius"] == "16px"
    sign_out(page)
    assert console_errors == []


def test_os_dark_preference_auto_detected_without_saved_preference(
    browser: playwright_api.Browser, live_server: str
) -> None:
    context = browser.new_context(color_scheme="dark")
    try:
        page = context.new_page()
        page.goto(f"{live_server}/login")
        html = page.locator("html")
        expect(html).to_have_attribute("data-theme", "dark")
        expect(html).to_have_attribute("data-bs-theme", "dark")
        expect(html).to_have_attribute("data-theme-preference", "system")
        expect(page.locator("#theme-toggle")).to_have_attribute("aria-pressed", "true")
        # Live OS switch updates the resolved theme without a reload.
        page.emulate_media(color_scheme="light")
        expect(html).to_have_attribute("data-theme", "light")
        expect(html).to_have_attribute("data-theme-preference", "system")
    finally:
        context.close()


def test_auth_split_layout_and_login_error_feedback(page: Page, live_server: str) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/login")
    expect(page.locator(".auth-hero")).to_be_visible()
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
    expect(page.locator(".auth-hero")).not_to_be_visible()
    expect(page.locator("#f-email")).to_be_visible()


def test_entry_blocker_toggle_confirm_cancel_and_review_workflow(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-25")
    page.click("#add-work")
    row = page.locator(".work-row").first
    blocker_box = row.locator(".blocker-fields")
    expect(blocker_box).to_be_hidden()
    row.locator('[data-field="has_blocker"]').check()
    expect(blocker_box).to_be_visible()

    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("Blocker and review UI flow")
    row.locator('[data-field="hours"]').fill("4")
    row.locator('[data-field="blocker_title"]').fill("Shared staging environment down")

    page.once("dialog", lambda dialog: dialog.dismiss())
    page.click("button[value='submit']")
    expect(page).to_have_url(f"{live_server}/entries/new?work_date=2026-11-25")
    expect(row.locator('[data-field="title"]')).to_have_value("Blocker and review UI flow")

    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("submitted")
    entry_url = page.url

    sign_out(page)
    expect(page.locator("h1")).to_contain_text("Sign in")

    login(page, live_server, "validation-lead")
    page.goto(entry_url)
    expect(page.locator("#review-heading")).to_be_visible()
    page.click("button[value='review']")
    expect(page.locator(".alert-success")).to_contain_text("Entry marked as reviewed.")
    expect(page.locator("h1 + div")).to_contain_text("Reviewed")
    assert console_errors == []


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


def test_dashboard_htmx_team_filters_and_error_back_navigation(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.click("#tab-team-portfolio-btn")
    page.select_option("#d-period", "90")
    page.click("button:has-text('Apply filters')")
    expect(page.locator("#team-dashboard [data-testid='team-summary']")).to_be_visible()
    expect(page.locator("#chart-effort-trend svg")).to_have_count(1)
    assert console_errors == []

    page.goto(f"{live_server}/entries/999999")
    expect(page.locator("h1")).to_contain_text("Not found")
    page.click("[data-history-back]")
    expect(page.locator("h1")).to_contain_text("Dashboard")
    assert [err for err in console_errors if "404 (Not Found)" not in err] == []


def test_admin_user_creation_capacity_entry_return_feedback_and_lock_flow(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    # 1. Admin creates a new engineer via UI and receives the one-time temporary password.
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/users/new")
    page.fill("#f-display_name", "E2E Engineer")
    page.fill("#f-email", "e2e.eng@pfizer.com")
    page.select_option("#f-role_code", "engineer")
    page.fill("#f-standard_daily_hours", "7.5")
    page.click("button:has-text('Create user')")
    expect(page.locator("h1")).to_contain_text("Temporary password for E2E Engineer")
    temp_pw = page.locator("#temporary-password").inner_text().strip()
    assert len(temp_pw) >= 12
    sign_out(page)

    # 2. Manager updates the engineer's standard daily capacity via /capacity UI.
    login(page, live_server, "manager")
    page.goto(f"{live_server}/capacity")
    cap_row = page.locator("tr", has_text="E2E Engineer")
    cap_row.locator("input[name='standard_daily_hours']").fill("6.5")
    cap_row.locator("button:has-text('Save')").click()
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)

    # 3. New engineer signs in, replaces temporary password, verifies capacity, and submits entry.
    page.goto(f"{live_server}/login")
    page.fill("#f-email", "e2e.eng@pfizer.com")
    page.fill("#f-password", temp_pw)
    page.click("button:has-text('Sign in')")
    expect(page.locator("h1")).to_contain_text("Change password")
    page.fill("#f-current_password", temp_pw)
    new_pw = "E2E-Engineer-Pass-2026"
    page.fill("#f-password", new_pw)
    page.fill("#f-confirm_password", new_pw)
    page.click("button:has-text('Change password')")
    expect(page.locator("h1")).to_contain_text("Dashboard")

    page.goto(f"{live_server}/entries/new?work_date=2026-11-26")
    expect(page.locator("#f-standard_capacity_hours")).to_have_value("6.5")
    page.click("#nonproject-heading")
    page.fill("#f-meeting_hours", "6.5")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("submitted")
    entry_url = page.url
    sign_out(page)

    # 4. Manager returns the entry with feedback comment (and adds a standalone comment first).
    login(page, live_server, "manager")
    page.goto(entry_url)
    page.fill("#review-reason", "Initial check looks good, checking details.")
    page.click("button[value='comment']")
    expect(page.locator(".alert-success")).to_contain_text("Comment added.")
    page.fill("#review-reason", "Please add regression notes and verify UI execution hours.")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='return']")
    expect(page.locator(".alert-success")).to_contain_text("Entry returned to the engineer.")
    expect(page.locator("h1 + div")).to_contain_text("Returned")
    sign_out(page)

    # 5. Engineer sees Returned banner, edits entry, and resubmits.
    page.goto(f"{live_server}/login")
    page.fill("#f-email", "e2e.eng@pfizer.com")
    page.fill("#f-password", new_pw)
    page.click("button:has-text('Sign in')")
    page.goto(entry_url)
    expect(page.locator(".alert-warning")).to_contain_text("Please add regression notes")
    page.click("a:has-text('Edit entry')")
    expect(page.locator(".alert-warning").first).to_contain_text("Returned for correction:")
    page.click("#nonproject-heading")
    page.fill("#f-general_notes", "Added regression notes as requested.")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("Entry submitted.")
    sign_out(page)

    # 6. Validation Lead confirms unassigned project work, marks reviewed and locks; Admin unlocks.
    login(page, live_server, "validation-lead")
    page.goto(entry_url)
    page.click("button[value='review']")
    expect(page.locator(".alert-success")).to_contain_text("Entry marked as reviewed.")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='lock']")
    expect(page.locator(".alert-success")).to_contain_text("Entry locked.")
    expect(page.locator("h1 + div")).to_contain_text("Locked")
    sign_out(page)

    login(page, live_server, "admin1")
    page.goto(entry_url)
    page.fill("#review-reason", "Unlocking entry so engineer can attach extra notes.")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='unlock']")
    expect(page.locator(".alert-success")).to_contain_text("Entry unlocked and returned.")
    sign_out(page)

    # 7. Engineer copies entry into a new draft and discards that draft.
    page.goto(f"{live_server}/login")
    page.fill("#f-email", "e2e.eng@pfizer.com")
    page.fill("#f-password", new_pw)
    page.click("button:has-text('Sign in')")
    page.goto(entry_url)
    page.fill("#copy-to", "2026-11-27")
    page.click("button:has-text('Copy to new draft')")
    expect(page.locator("h1")).to_contain_text("Edit daily entry")
    expect(page.locator("#f-work_date")).to_have_value("2026-11-27")
    page.click("a:has-text('Cancel')")
    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Discard draft')")
    expect(page.locator(".alert-success")).to_contain_text("Draft discarded.")
    expect(page).to_have_url(f"{live_server}/entries")
    assert console_errors == []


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

    login(page, live_server, "admin1")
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

    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Issue temporary password')")
    expect(page.locator("h1")).to_contain_text("Temporary password for Pending UI User")
    assert len(page.locator("#temporary-password").inner_text().strip()) >= 12
    page.click("a:has-text('Back to user')")

    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Deactivate')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("#account-heading + p")).to_contain_text("Deactivated")

    page.click("button:has-text('Reactivate')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("#account-heading + p")).to_contain_text("Active")
    assert console_errors == []


def test_project_onboarding_full_tabs_progress_health_and_archive_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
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
    login(page, live_server, "admin1")
    page.goto(f"{project_url}?tab=health")
    page.select_option("#f-health", "amber")
    page.fill("#f-reason", "Manual override during E2E browser verification")
    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Record override')")
    expect(page.locator(".alert-success")).to_be_visible()
    expect(page.locator("h1 + div")).to_contain_text("Amber")

    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Archive')")
    expect(page.locator("h1 + div")).to_contain_text("Archived")
    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Restore')")
    expect(page.locator("h1 + div")).not_to_contain_text("Archived")
    assert console_errors == []


def test_failed_test_followup_create_filter_and_resolve_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries")
    page.locator("tr", has_text="16 Nov 2026").locator("a:has-text('Open')").click()
    page.locator("summary:has-text('Work & test details')").first.click()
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

    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Archive')")
    expect(page.locator(".alert-success")).to_be_visible()
    page.goto(risk_url)
    expect(page.locator(".alert-secondary")).to_contain_text("archived")
    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Restore')")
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


def test_admin_configuration_reports_and_audit_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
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
    page.once("dialog", lambda d: d.accept())
    page.locator("tr", has_text="E2E Holiday").locator("button:has-text('Remove')").click()
    expect(page.locator(".alert-success")).to_be_visible()

    # Settings
    page.goto(f"{live_server}/admin/settings")
    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Save settings')")
    expect(page.locator(".alert-success")).to_be_visible()

    # Backups page UI (POST /admin/backups invokes app.cli.create_backup)
    page.goto(f"{live_server}/admin/backups")
    expect(page.locator("h1")).to_contain_text("Database backups")
    expect(page.locator("button:has-text('Create backup now')")).to_be_visible()

    # Audit history (Changes + Activity log tabs)
    page.goto(f"{live_server}/audit")
    expect(page.locator("main")).to_contain_text("Calendar day created")
    page.click(".nav-tabs a:has-text('Activity log')")
    expect(page.locator("table tbody tr").first).to_be_visible()

    # Reports CSV download
    page.goto(f"{live_server}/reports")
    with page.expect_download() as download_info:
        page.locator("a[href*='/reports/export/daily-activity.csv']").click()
    download = download_info.value
    assert download.suggested_filename.startswith("daily-activity")
    assert download.suggested_filename.endswith(".csv")
    assert console_errors == []


def test_accessibility_axe_login_and_dashboard(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    axe = Axe()
    page.goto(f"{live_server}/login", wait_until="networkidle")
    expect(page.locator("#f-email")).to_be_visible()
    login_results = axe.run(page)
    assert login_results.violations_count == 0, login_results.generate_report()

    login(page, live_server, "manager")
    page.goto(f"{live_server}/", wait_until="networkidle")
    expect(page.locator("main")).to_be_visible()
    dashboard_results = axe.run(page)
    assert dashboard_results.violations_count == 0, dashboard_results.generate_report()
    assert console_errors == []


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.timeout(240)
def test_axe_sweep_across_screens_both_themes(
    page: Page,
    live_server: str,
    live_database: Path,
    theme: str,
    console_errors: list[str],
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()[0]
        entry_id = connection.execute(
            "SELECT id FROM daily_entries ORDER BY id LIMIT 1"
        ).fetchone()[0]
        manager_id = connection.execute(
            "SELECT id FROM users WHERE username = 'manager'"
        ).fetchone()[0]
        john_id = connection.execute("SELECT id FROM users WHERE username = 'john'").fetchone()[0]
        followup_row = connection.execute(
            "SELECT id FROM failure_follow_ups ORDER BY id LIMIT 1"
        ).fetchone()
        risk_row = connection.execute("SELECT id FROM risks ORDER BY id LIMIT 1").fetchone()
        followup_id = followup_row[0] if followup_row else None
        risk_id = risk_row[0] if risk_row else None
        connection.execute(
            "INSERT INTO notifications (recipient_user_id, actor_user_id, category,"
            " entity_type, entity_id, title, summary, link_url, is_read, created_at)"
            " VALUES (?, NULL, 'coverage', 'axe', 0, 'Accessibility sweep', '',"
            " '/notifications', 0, CURRENT_TIMESTAMP)",
            (manager_id,),
        )

    login(page, live_server, "manager")
    page.evaluate("theme => localStorage.setItem('dt-theme', theme)", theme)
    axe = Axe()
    manager_paths = [
        "/",
        "/entries",
        "/entries?week=2026-11-16",
        f"/entries/{entry_id}",
        "/entries/new?work_date=2026-11-30",
        "/projects",
        f"/projects/{project_id}",
        f"/projects/{project_id}?tab=team",
        f"/projects/{project_id}?tab=capacity",
        f"/projects/{project_id}?tab=plan",
        f"/projects/{project_id}?tab=progress",
        f"/projects/{project_id}?tab=health",
        f"/projects/{project_id}?tab=raid",
        f"/projects/{project_id}?tab=followups",
        f"/projects/{project_id}?tab=activity",
        f"/projects/{project_id}?tab=history",
        "/projects/progress",
        "/project-requests",
        "/raid?tab=risks",
        "/raid?tab=blockers",
        "/raid?tab=dependencies",
        "/raid?tab=actions",
        "/followups",
        "/followups/new",
        "/search/activity",
        "/reports",
        "/capacity",
        "/notifications",
        "/roles/request",
        "/account/password",
    ]
    if followup_id is not None:
        manager_paths.append(f"/followups/{followup_id}")
    if risk_id is not None:
        manager_paths.append(f"/raid/risks/{risk_id}")
    failures: list[tuple[str, str]] = []

    def audit(paths: list[str]) -> None:
        for path in paths:
            page.goto(f"{live_server}{path}", wait_until="networkidle")
            results = axe.run(page)
            if results.violations_count:
                failures.append((path, results.generate_report()))

    audit(manager_paths)

    # Notification dropdown and expanded details are audited too.
    page.goto(f"{live_server}/notifications", wait_until="networkidle")
    page.click("#notification-bell-btn")
    expect(page.locator("#notifications-dropdown-body")).to_be_visible()
    page.wait_for_timeout(400)
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/notifications (dropdown)", results.generate_report()))

    page.goto(f"{live_server}/projects/{project_id}?tab=plan", wait_until="networkidle")
    details = page.locator("#deliverables details")
    if details.count():
        details.first.locator("summary").click()
        results = axe.run(page)
        if results.violations_count:
            failures.append(("/projects/{id}?tab=plan (expanded)", results.generate_report()))

    # Open menus and expanded details are audited too.
    page.goto(f"{live_server}/", wait_until="networkidle")
    page.click("#sidebar-user-toggle")
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/#sidebar-user-menu", results.generate_report()))
    page.keyboard.press("Escape")

    sign_out(page)
    login(page, live_server, "admin1")
    audit(
        [
            "/admin",
            "/admin/users",
            "/admin/roles",
            "/admin/lookups/activity-types",
            "/admin/settings",
            "/admin/calendar",
            "/admin/backups",
            "/admin/users/" + str(john_id),
            "/admin/lookups/testing-categories",
            "/admin/project-requests",
            "/audit",
            "/audit?tab=requests",
        ]
    )
    audit(["/entries/999999"])

    # Inline validation error state.
    page.goto(f"{live_server}/projects/onboard", wait_until="networkidle")
    page.click("button:has-text('Onboard project')")
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/projects/onboard (errors)", results.generate_report()))

    assert not failures, "\n\n".join(f"{path} ({theme})\n{report}" for path, report in failures)
    sign_out(page)
    # The sweep deliberately visits a 404 page and submits an empty form (422).
    assert all(
        "404 (Not Found)" in error or "422 (Unprocessable Content)" in error
        for error in console_errors
    )


def test_notification_bell_dropdown_and_inbox(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        row = connection.execute(
            "SELECT d.id FROM daily_entries d JOIN users u ON u.id = d.user_id "
            "WHERE u.username = 'john' ORDER BY d.id ASC LIMIT 1"
        ).fetchone()
        assert row is not None
        entry_id = int(row[0])

    # Manager posts a comment on John's daily entry.
    login(page, live_server, "manager")
    page.goto(f"{live_server}/entries/{entry_id}")
    page.locator("#comments textarea[name='body']").fill(
        "Notification bell Playwright comment check."
    )
    page.locator("#comments button:has-text('Post comment')").click()
    expect(page).to_have_url(re.compile(r"#comments$"))
    expect(page.locator("#comments")).to_contain_text("Notification bell Playwright comment check.")

    # John signs in and inspects the notification bell beside the username.
    sign_out(page)
    login(page, live_server, "john")
    bell = page.locator("#notification-bell-btn")
    expect(bell).to_be_visible()
    expect(page.locator("#nav-bell-badge")).not_to_have_class("notification-badge d-none")

    bell.click()
    dropdown = page.locator("#notifications-dropdown-body")
    expect(dropdown).to_be_visible()
    expect(dropdown).to_contain_text("Notification bell Playwright comment check.")

    dropdown.locator("a:has-text('View all notifications')").click()
    expect(page.locator("h1")).to_contain_text("Notifications")
    expect(page.locator("main")).to_contain_text("Notification bell Playwright comment check.")

    axe_results = Axe().run(page)
    assert axe_results.violations_count == 0, axe_results.generate_report()

    page.click("button:has-text('Mark all as read')")
    expect(page.locator("#nav-bell-badge")).to_have_class("notification-badge d-none")
    assert console_errors == []


def test_daily_entry_quick_hours_capacity_bar_and_risk_preview(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-28")
    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("Quick hours capacity bar test")
    row.locator(".quick-hours-btn[data-hours='4']").click()
    expect(row.locator('[data-field="hours"]')).to_have_value("4")
    expect(page.locator("#totals-panel")).to_contain_text("4.00 / 8.00 h")
    expect(page.locator("#totals-panel progress.capacity-progress")).to_have_count(1)

    row.locator('[data-field="has_risk"]').check()
    expect(row.locator(".risk-fields")).to_be_visible()
    row.locator('[data-field="has_dependency"]').check()
    expect(row.locator(".dependency-fields")).to_be_visible()

    page.goto(f"{live_server}/raid/new?kind=risks")
    assert page.locator("form[data-raid-form='risks']").get_attribute("data-risk-low-max") == "4"
    page.select_option("#f-probability", "5")
    page.select_option("#f-impact", "4")
    expect(page.locator("#risk-score-preview")).to_contain_text("20 · Critical")
    assert console_errors == []


def test_ui_manifest_covers_every_ui_route() -> None:
    from app.main import app

    manifest = json.loads(
        (ROOT / "tests" / "e2e" / "ui_coverage_manifest.json").read_text(encoding="utf-8")
    )
    routes = manifest["routes"]
    assert routes
    manifest_keys = {(item["method"], item["path"]) for item in routes}
    excluded = {"/health"}
    app_keys = {
        (method, route.path)
        for route in app.routes
        for method in sorted(getattr(route, "methods", None) or [])
        if getattr(route, "path", "").startswith("/")
        and not getattr(route, "path", "").startswith("/api/")
        and not getattr(route, "path", "").startswith("/static")
        and not getattr(route, "path", "").startswith("/__coverage")
        and getattr(route, "path", "") not in excluded
        and method not in {"HEAD", "OPTIONS"}
    }
    assert manifest_keys == app_keys
    missing_tests = {
        name
        for item in routes
        for name in item["covered_by"]
        if name not in globals() or not name.startswith("test_")
    }
    assert not missing_tests
    for item in routes:
        assert item["covered_by"], item


def test_ui_manifest_pages_load(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        john_id = int(
            connection.execute("SELECT id FROM users WHERE username = 'john'").fetchone()[0]
        )
        entry_id = int(
            connection.execute(
                "SELECT id FROM daily_entries WHERE user_id = ? ORDER BY id LIMIT 1",
                (john_id,),
            ).fetchone()[0]
        )
        project_id = int(
            connection.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()[0]
        )
        followup_id = int(
            connection.execute("SELECT id FROM failure_follow_ups ORDER BY id LIMIT 1").fetchone()[
                0
            ]
        )

    for path in ("/login", "/register", "/forgot-password"):
        response = page.goto(f"{live_server}{path}")
        assert response is not None and response.ok, path

    login(page, live_server, "john")
    john_pages = [
        "/",
        "/identity",
        "/entries",
        "/entries/new",
        f"/entries/{entry_id}",
        f"/entries/{entry_id}/edit",
        "/followups",
        "/followups/new",
        f"/followups/{followup_id}",
        "/search/activity",
        "/reports",
        "/projects",
        "/projects/progress",
        f"/projects/{project_id}",
        "/raid",
        "/raid/new?kind=risks",
        "/notifications",
        "/notifications/dropdown",
        "/notifications/badge",
        "/account/password",
    ]
    for path in john_pages:
        response = page.goto(f"{live_server}{path}")
        assert response is not None and response.ok, path

    sign_out(page)
    login(page, live_server, "manager")
    response = page.goto(f"{live_server}/roles/request")
    assert response is not None and response.ok, "/roles/request"

    sign_out(page)
    login(page, live_server, "admin1")
    admin_pages = [
        "/admin",
        "/admin/users",
        "/admin/users/new",
        f"/admin/users/{john_id}",
        "/admin/roles",
        "/admin/lookups/activity-types",
        "/admin/settings",
        "/admin/calendar",
        "/admin/backups",
        "/capacity",
        "/audit",
        f"/projects/{project_id}/edit",
    ]
    for path in admin_pages:
        response = page.goto(f"{live_server}{path}")
        assert response is not None and response.ok, path
    assert console_errors == []


def test_project_requests_week_view_and_on_hold_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    # Manager submits a project creation request.
    login(page, live_server, "manager")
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
    login(page, live_server, "admin1")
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
    login(page, live_server, "manager")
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
    login(page, live_server, "john")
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


def test_admin_role_requests_roles_and_lookups_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.goto(f"{live_server}/roles/request")
    for name, code in (("QA Auditor", "qa_auditor"), ("QA Viewer", "qa_viewer")):
        page.fill("#f-name", name)
        page.fill("#f-code", code)
        page.locator("select[name='scope_entry.create']").select_option("own")
        page.click("button:has-text('Submit role request for Admin approval')")
        expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)

    login(page, live_server, "admin1")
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
    page.once("dialog", lambda dialog: dialog.accept())
    engineer.locator("button:has-text('Save Automation Engineer permissions')").click()
    expect(page.locator(".alert-success")).to_be_visible()

    page.goto(f"{live_server}/admin/lookups")
    expect(page).to_have_url(f"{live_server}/admin/lookups/activity-types")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    item = page.locator("li.list-group-item").first
    item.locator("input[name='label']").fill("Documentation reviewed")
    item.locator("button:has-text('Save')").click()
    expect(page.locator("li.list-group-item").first.locator("input[name='label']")).to_have_value(
        "Documentation reviewed"
    )
    sign_out(page)
    assert console_errors == []


def test_project_assignment_edit_and_progress_override_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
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
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button:has-text('Record override')")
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

    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("form[action$='/archive'] button").first.click()
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_notifications_read_and_open_ui(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        admin_id = connection.execute("SELECT id FROM users WHERE username = 'admin1'").fetchone()[
            0
        ]
        connection.execute(
            "INSERT INTO notifications (recipient_user_id, actor_user_id, category, entity_type,"
            " entity_id, title, summary, link_url, is_read, created_at) VALUES"
            " (?, NULL, 'request', 'coverage', 0, 'Coverage notification', '',"
            " '/notifications', 0, CURRENT_TIMESTAMP)",
            (admin_id,),
        )
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/notifications")
    expect(page.locator("main")).to_be_visible()
    page.locator("form[action$='/read'] button").first.click()
    page.goto(f"{live_server}/notifications")
    page.locator("form[action$='/open'] button").first.click()
    expect(page.locator("main")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_project_deliverable_edit_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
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

    login(page, live_server, "admin1")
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

    login(page, live_server, "john")
    page.goto(risk_url)
    expect(page.locator("main")).to_contain_text("Read-only risk view")
    sign_out(page)

    login(page, live_server, "engineer2")
    page.goto(f"{live_server}/followups/{followup_id}")
    expect(page.locator("h1")).to_contain_text("Follow-up #")
    sign_out(page)
    assert console_errors == []


def test_search_projects_raid_dashboard_audit_filters_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")

    page.goto(f"{live_server}/search/activity")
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


def test_entry_source_lookup_toggles_and_confirmed_work_ui(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    # source_id: copy a previous entry into a new draft.
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-29")
    page.locator("#copy-source").select_option(index=0)
    page.fill("#copy-date", "2026-11-30")
    page.click("button:has-text('Copy into new draft')")
    expect(page.locator(".alert-success, .alert-info")).to_be_visible()
    sign_out(page)

    # Lookup edit field: sort_order (assert by the field id so reordering doesn't matter).
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/lookups")
    expect(page).to_have_url(f"{live_server}/admin/lookups/activity-types")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    order_input = page.locator("li.list-group-item").first.locator("input[name='sort_order']")
    field_id = order_input.get_attribute("id")
    order_input.fill("5")
    page.locator("li.list-group-item").first.locator("button:has-text('Save')").click()
    expect(page.locator(f"#{field_id}")).to_have_value("5")

    # is_testing / is_active on the same item, then restore active.
    item = page.locator(f"#{field_id}").locator("xpath=ancestor::li[1]")
    if item.locator("input[name='is_testing']").count():
        item.locator("input[name='is_testing']").check()
    item.locator("input[name='is_active']").uncheck()
    item.locator("button:has-text('Save')").click()
    expect(page.locator(f"#{field_id}")).to_be_visible()
    item = page.locator(f"#{field_id}").locator("xpath=ancestor::li[1]")
    item.locator("input[name='is_active']").check()
    item.locator("button:has-text('Save')").click()
    expect(page.locator(f"#{field_id}")).to_be_visible()

    # confirmed_work_ids: review an entry whose project work is flagged as unassigned.
    with sqlite3.connect(live_database) as connection:
        entry_id = connection.execute(
            "SELECT d.id FROM daily_entries d JOIN users u ON u.id = d.user_id "
            "WHERE u.username = 'john' ORDER BY d.id LIMIT 1"
        ).fetchone()[0]
        work_id = connection.execute(
            "SELECT id FROM project_work_entries WHERE daily_entry_id = ? ORDER BY id LIMIT 1",
            (entry_id,),
        ).fetchone()[0]
        connection.execute(
            "UPDATE project_work_entries SET assignment_warning = 1,"
            " assignment_confirmed_by_id = NULL WHERE id = ?",
            (work_id,),
        )
    sign_out(page)
    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/entries/{entry_id}")
    confirm = page.locator("input[name='confirmed_work_ids'][value='" + str(work_id) + "']")
    if confirm.count():
        confirm.check()
    page.click("button[value='review']")
    expect(page.locator("main")).to_be_visible()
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
    login(page, live_server, "admin1")
    response = page.goto(f"{live_server}/admin")
    assert response is not None and response.status == 200
    expect(page.locator("h1")).to_contain_text("Administration")
    sign_out(page)
    # A denied page deliberately returns 403, which the browser logs as a resource error.
    assert all("403 (Forbidden)" in error for error in console_errors)


@pytest.mark.parametrize("size", [(1440, 900), (1280, 800), (1024, 768)])
def test_desktop_geometry_no_horizontal_overflow(
    page: Page, live_server: str, size: tuple[int, int], console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": size[0], "height": size[1]})
    login(page, live_server, "manager")
    for path in (
        "/",
        "/entries",
        "/projects",
        "/raid",
        "/followups",
        "/search/activity",
        "/reports",
        "/capacity",
    ):
        page.goto(f"{live_server}{path}")
        overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 0, f"{path} overflows by {overflow}px at {size}"

    page.goto(f"{live_server}/entries/new?work_date=2026-11-30")
    position = page.evaluate(
        "() => getComputedStyle(document.querySelector('.summary-card')).position"
    )
    assert position == ("static" if size[0] < 1200 else "sticky")
    sign_out(page)
    assert console_errors == []


def test_reduced_motion_clamps_transitions_and_renders_charts(
    browser: playwright_api.Browser, live_server: str
) -> None:
    context = browser.new_context(reduced_motion="reduce")
    try:
        page = context.new_page()
        login(page, live_server, "manager")
        page.goto(f"{live_server}/?work_date=2026-11-16")
        duration = page.evaluate(
            "() => getComputedStyle(document.querySelector('.btn')).transitionDuration"
        )
        assert duration in {"0.01ms", "1e-05s", "0s"}, duration
        expect(page.locator("#chart-tests svg")).to_have_count(1)
    finally:
        context.close()


XSS_PAYLOAD = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'


def test_xss_payloads_are_escaped(page: Page, live_server: str, console_errors: list[str]) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/projects/1?tab=overview")
    page.fill("#comments textarea[name='body']", XSS_PAYLOAD)
    page.click("#comments form:has(textarea) button:has-text('Post comment')")
    expect(page.locator("#comments")).to_contain_text(XSS_PAYLOAD)
    assert page.evaluate("() => window.__xss") is None
    assert page.locator("#comments img[src='x']").count() == 0
    assert page.locator("#comments script").count() == 0
    sign_out(page)
    assert console_errors == []


def test_keyboard_skip_link_and_sidebar_menu(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.goto(f"{live_server}/")
    page.keyboard.press("Tab")
    assert "skip-link" in page.evaluate("() => document.activeElement.className")
    page.keyboard.press("Enter")
    assert page.evaluate("() => document.activeElement.id") == "main-content"

    toggle = page.locator("#sidebar-user-toggle")
    toggle.focus()
    page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.locator(".sidebar-user-menu")).to_be_visible()
    page.keyboard.press("Escape")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    sign_out(page)
    assert console_errors == []


@pytest.mark.parametrize("size", [(1440, 900), (960, 768)])
def test_shell_header_and_sidebar_stay_pinned_while_scrolling(
    page: Page, live_server: str, size: tuple[int, int], console_errors: list[str]
) -> None:
    """Regression: sticky shell elements could be painted over the page after scrolling."""
    page.set_viewport_size({"width": size[0], "height": size[1]})
    login(page, live_server, "manager")
    page.goto(f"{live_server}/")
    header = page.locator(".app-header")
    sidebar = page.locator("#sidebar")
    assert header.evaluate("el => getComputedStyle(el).position") == "fixed"

    for scroll in ("bottom", "top", "bottom"):
        page.evaluate(
            "where => where === 'bottom' "
            "? window.scrollTo(0, document.documentElement.scrollHeight) "
            ": window.scrollTo(0, 0)",
            scroll,
        )
        page.wait_for_timeout(100)
        box = header.bounding_box()
        assert box is not None and abs(box["y"]) <= 1, box

    if size[0] >= 992:
        assert sidebar.evaluate("el => getComputedStyle(el).position") == "fixed"
        box = sidebar.bounding_box()
        assert box is not None and abs(box["y"] - 60) <= 1, box
    else:
        expect(sidebar).to_be_hidden()
        page.click("button[aria-controls='sidebar']")
        expect(sidebar).to_be_visible()
        page.locator("#sidebar .btn-close").focus()
        page.keyboard.press("Escape")
        expect(sidebar).to_be_hidden()

    sign_out(page)
    assert console_errors == []


def test_compact_laptop_offcanvas_drawer(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 960, "height": 768})
    login(page, live_server, "manager")
    sidebar = page.locator("#sidebar")
    expect(sidebar).to_be_hidden()
    toggle = page.locator("button[aria-controls='sidebar']")
    expect(toggle).to_be_visible()
    toggle.click()
    expect(sidebar).to_be_visible()
    page.locator("#sidebar .btn-close").focus()
    page.keyboard.press("Escape")
    expect(sidebar).to_be_hidden()
    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0
    assert console_errors == []


def test_interactive_control_target_size(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    small: list[dict[str, object]] = []
    for path in ("/", "/entries/new?work_date=2026-11-30", "/projects", "/raid?tab=risks"):
        page.goto(f"{live_server}{path}")
        controls = page.evaluate(
            """() => Array.from(document.querySelectorAll(
                    'button, .btn, select, ' +
                    'input:not([type=hidden]):not([type=checkbox]):not([type=radio])'
                )).filter(el => el.offsetParent !== null).map(el => {
                    const r = el.getBoundingClientRect();
                    return {tag: el.tagName, cls: String(el.className), w: r.width, h: r.height};
                }).filter(box => box.w < 24 || box.h < 24)"""
        )
        small.extend({"path": path, **box} for box in controls)
    assert not small, f"Controls under the 24x24px target: {small[:20]}"
    sign_out(page)
    assert console_errors == []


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

    sign_out(page)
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


def test_success_flash_can_be_dismissed(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        engineer_id = connection.execute(
            "SELECT id FROM users WHERE username = 'engineer2'"
        ).fetchone()[0]
        connection.execute(
            "UPDATE user_credentials SET locked_until = '2099-01-01 00:00:00' WHERE user_id = ?",
            (engineer_id,),
        )
    login(page, live_server, "admin1")
    page.click("#theme-toggle")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.goto(f"{live_server}/admin/users/{engineer_id}")
    page.locator("button:has-text('Unlock')").click()
    flash = page.locator(".flash-area .alert-success")
    expect(flash).to_contain_text("can sign in again.")
    close = flash.locator(".btn-close")
    close.focus()
    outline = page.evaluate(
        """() => {
          const style = getComputedStyle(document.activeElement);
          return {style: style.outlineStyle, width: style.outlineWidth, color: style.outlineColor};
        }"""
    )
    assert outline["style"] != "none"
    assert outline["width"] != "0px"
    close.click()
    expect(flash).to_be_hidden()
    sign_out(page)
    assert console_errors == []


def test_double_submit_guard_and_pageshow_restore(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/projects/1?tab=overview")

    # Dispatch the submit event directly so the guard is exercised without a real
    # network navigation (a held POST would block Playwright's click).
    result = page.evaluate(
        """async () => {
            const form = [...document.querySelectorAll('form')].find(
                (item) => item.querySelector('textarea[name=body]')
            );
            const first = new Event('submit', {bubbles: true, cancelable: true});
            form.dispatchEvent(first);
            await new Promise((resolve) => setTimeout(resolve, 20));
            const button = form.querySelector('button[type=submit]');
            const state = {
                submitting: form.dataset.submitting ?? null,
                disabled: button.disabled,
                busy: button.getAttribute('aria-busy'),
            };
            const second = new Event('submit', {bubbles: true, cancelable: true});
            form.dispatchEvent(second);
            return {state, prevented: second.defaultPrevented};
        }"""
    )
    assert result["state"] == {"submitting": "1", "disabled": True, "busy": "true"}
    assert result["prevented"] is True

    restored = page.evaluate(
        """() => {
            const form = [...document.querySelectorAll('form')].find(
                (item) => item.querySelector('textarea[name=body]')
            );
            const button = form.querySelector('button[type=submit]');
            window.dispatchEvent(new PageTransitionEvent('pageshow'));
            return {
                submitting: form.dataset.submitting ?? null,
                disabled: button.disabled,
                busy: button.getAttribute('aria-busy'),
            };
        }"""
    )
    assert restored == {"submitting": None, "disabled": False, "busy": None}
    sign_out(page)
    assert console_errors == []


def test_success_flash_auto_dismisses(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        engineer_id = connection.execute(
            "SELECT id FROM users WHERE username = 'engineer2'"
        ).fetchone()[0]
        connection.execute(
            "UPDATE user_credentials SET locked_until = '2099-01-01 00:00:00' WHERE user_id = ?",
            (engineer_id,),
        )
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/users/{engineer_id}")
    page.locator("button:has-text('Unlock')").click()
    flash = page.locator(".flash-area .alert-success")
    expect(flash).to_contain_text("can sign in again.")
    expect(flash).to_be_hidden(timeout=9000)
    sign_out(page)
    assert console_errors == []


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


def test_notification_badge_caps_and_decrements(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        manager_id = connection.execute(
            "SELECT id FROM users WHERE username = 'manager'"
        ).fetchone()[0]
        connection.execute("DELETE FROM notifications WHERE recipient_user_id = ?", (manager_id,))
        connection.executemany(
            "INSERT INTO notifications (recipient_user_id, actor_user_id, category,"
            " entity_type, entity_id, title, summary, link_url, is_read, created_at)"
            " VALUES (?, NULL, 'coverage-bulk', 'bulk', ?, ?, '', '/notifications', 0,"
            " CURRENT_TIMESTAMP)",
            [(manager_id, index, f"Bulk notification {index}") for index in range(100)],
        )
    try:
        login(page, live_server, "manager")
        badge = page.locator("#nav-bell-badge")
        expect(badge).to_have_text("99+")
        page.click("#notification-bell-btn")
        dropdown = page.locator("#notifications-dropdown-body")
        expect(dropdown).to_contain_text("100 unread")
        dropdown.locator(".notification-item-mark button").first.click()
        expect(badge).to_have_text("99")
        expect(dropdown).to_contain_text("99 unread")
        sign_out(page)
        assert console_errors == []
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute("DELETE FROM notifications WHERE category = 'coverage-bulk'")


def test_stale_version_conflict_on_project_edit(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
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
    login(page, live_server, "admin1")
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
    login(page, live_server, "manager")
    page.goto(f"{live_server}/search/activity")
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


def test_comment_and_nested_reply_lifecycle(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/projects/1?tab=overview")
    page.fill("#comments textarea[name='body']", "Parent comment for nested reply")
    page.click("#comments form:has(textarea) button:has-text('Post comment')")
    expect(page.locator("#comments")).to_contain_text("Parent comment for nested reply")

    comment = (
        page.locator("#comments .comment-item")
        .filter(has_text="Parent comment for nested reply")
        .first
    )
    parent_toggle = comment.locator(":scope > details.comment-replies > summary")
    parent_reply = comment.locator(":scope > details.small")
    parent_reply.locator("summary").click()
    parent_reply.locator("input[name='body']").fill("Nested reply text")
    parent_reply.locator("button:has-text('Reply')").click()

    expect(parent_toggle).to_contain_text("Show 1 reply")
    expect(comment.locator(":scope > details.comment-replies")).not_to_have_attribute("open", "")
    parent_toggle.click()
    nested = page.locator("#comments .comment-item").filter(has_text="Nested reply text").last
    expect(nested).to_be_visible()

    nested_reply = nested.locator(":scope > details.small")
    nested_reply.locator("summary").click()
    nested_reply.locator("input[name='body']").fill("Third-level reply text")
    nested_reply.locator("button:has-text('Reply')").click()

    parent_toggle.click()
    nested_toggle = nested.locator(":scope > details.comment-replies > summary")
    expect(nested_toggle).to_contain_text("Show 1 reply")
    nested_toggle.click()
    third = page.locator("#comments .comment-item").filter(has_text="Third-level reply text").last
    expect(third).to_be_visible()
    sign_out(page)
    assert console_errors == []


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
    login(page, live_server, "manager")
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


def test_entry_approval_return_lock_and_unlock_workflow(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    # Owner logs a draft and submits it.
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-24")
    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("Approval workflow entry")
    row.locator('[data-field="hours"]').fill("2")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("submitted")
    entry_url = page.url.split("?")[0]
    entry_id = entry_url.rstrip("/").split("/")[-1]

    # A submitted entry is read-only: the edit page redirects to the detail view.
    response = page.goto(f"{entry_url}/edit")
    assert response is not None and response.status == 200
    expect(page).to_have_url(re.compile(rf"/entries/{entry_id}$"))
    expect(page.locator("main")).to_contain_text("only Draft or Returned entries can be edited")

    # Lead tries a too-short reason: the browser blocks it inline before any dialog.
    sign_out(page)
    login(page, live_server, "validation-lead")
    page.goto(entry_url)
    page.fill("#review-reason", "short")
    page.click("button[value='return']")
    expect(page.locator("#review-reason-client-error")).to_contain_text(
        "Enter at least 10 characters"
    )
    page.goto(entry_url)
    page.fill("#review-reason", "Please add more detail to the summary.")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='return']")
    expect(page.locator(".alert-success")).to_contain_text("returned")

    # Owner edits the returned entry and resubmits.
    sign_out(page)
    login(page, live_server, "john")
    response = page.goto(f"{entry_url}/edit")
    assert response is not None and response.status == 200
    page.locator(".work-row-toggle").first.click()
    page.fill('[data-field="title"]', "Approval workflow entry updated")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("submitted")

    # Manager reviews and locks it; manager sees no unlock control.
    sign_out(page)
    login(page, live_server, "manager")
    page.goto(entry_url)
    page.click("button[value='review']")
    expect(page.locator(".alert-success")).to_contain_text("reviewed")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='lock']")
    expect(page.locator(".alert-success")).to_contain_text("locked")
    assert page.locator("button[value='unlock']").count() == 0

    csrf = page.evaluate("() => document.querySelector(\"input[name='csrf_token']\").value")
    response = page.request.post(
        f"{live_server}/entries/{entry_id}/transition",
        form={"csrf_token": csrf, "action": "unlock", "reason": "Bypass attempt"},
    )
    assert response.status == 403

    # Owner also cannot unlock.
    sign_out(page)
    login(page, live_server, "john")
    page.goto(entry_url)
    assert page.locator("button[value='unlock']").count() == 0

    # Admin unlocks with a reason and the entry returns to the engineer.
    sign_out(page)
    login(page, live_server, "admin1")
    page.goto(entry_url)
    page.fill("#review-reason", "Unlocking so the engineer can amend it.")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='unlock']")
    expect(page.locator(".alert-success")).to_contain_text("unlocked and returned")
    expect(page.locator("h1 + div")).to_contain_text("Returned")
    sign_out(page)
    # The short-reason 422 and the denied unlock post are expected.
    assert all(
        "403 (Forbidden)" in error or "422 (Unprocessable Content)" in error
        for error in console_errors
    )


def test_entry_work_conditionals_and_raid_linking(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-21")
    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="Documentation")
    row.locator('[data-field="title"]').fill("Conditional RAID work")
    row.locator('[data-field="hours"]').fill("3")
    row.locator('[data-field="work_item_progress_pct"]').fill("65")

    details = row.locator(".work-extra-details")
    details.locator("summary").click()
    details.locator('[data-field="workstream"]').fill("Quality")
    details.locator('[data-field="work_completed"]').fill("Completed the coverage matrix")
    details.locator('[data-field="progress_made"]').fill("Linked risks and dependencies")

    # A blocked status reveals blocker fields even without the checkbox.
    row.locator('[data-field="status"]').select_option("blocked")
    expect(row.locator(".blocker-fields")).to_be_visible()
    row.locator('[data-field="blocker_title"]').fill("Conditional blocker")

    row.locator('[data-field="has_risk"]').check()
    expect(row.locator(".risk-fields")).to_be_visible()
    row.locator('[data-field="risk_title"]').fill("Conditional linked risk")
    row.locator('[data-field="risk_impact"]').select_option("4")

    row.locator('[data-field="has_dependency"]').check()
    expect(row.locator(".dependency-fields")).to_be_visible()
    row.locator('[data-field="dependency_title"]').fill("Conditional linked dependency")
    row.locator('[data-field="dependency_required_by"]').fill("2026-12-15")

    page.click("button[value='draft']")
    expect(page.locator(".alert-success")).to_contain_text("Draft saved")
    entry_url = page.url.split("?")[0]

    page.goto(f"{entry_url}/edit")
    page.locator(".work-row-toggle").first.click()
    row = page.locator(".work-row").first
    expect(row.locator(".work-extra-details")).to_have_attribute("open", "")
    expect(row.locator(".blocker-fields")).to_be_visible()

    page.goto(f"{live_server}/raid?tab=risks")
    expect(page.locator("main")).to_contain_text("Conditional linked risk")
    page.goto(f"{live_server}/raid?tab=blockers")
    expect(page.locator("main")).to_contain_text("Conditional blocker")
    page.goto(f"{live_server}/raid?tab=dependencies")
    expect(page.locator("main")).to_contain_text("Conditional linked dependency")
    sign_out(page)
    assert console_errors == []


def test_dashboard_team_charts_palette_and_resize(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.goto(f"{live_server}/?work_date=2026-11-16", wait_until="networkidle")
    page.evaluate("() => localStorage.setItem('dt-theme', 'light')")
    page.reload(wait_until="networkidle")

    chart_ids = [
        "chart-effort-trend",
        "chart-utilization-trend",
        "chart-allocation",
        "chart-tests",
        "chart-health",
        "chart-progress",
        "chart-progress-trend",
        "chart-automation-velocity",
    ]
    for chart_id in chart_ids:
        node = page.locator(f"#{chart_id}")
        expect(node).to_be_visible()
        rendered = node.locator("svg").count() or node.evaluate(
            "el => el.classList.contains('empty-state')"
        )
        assert rendered, f"{chart_id} neither rendered nor empty"

    light = page.evaluate(
        "() => window.echarts.getInstanceByDom("
        "document.getElementById('chart-tests')).getOption().color"
    )
    assert light == ["#0000C9", "#006EB2", "#187D5A", "#A96508", "#6B4FBB", "#707382"]

    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(400)
    before = page.locator("#chart-tests svg").bounding_box()["width"]
    page.set_viewport_size({"width": 1024, "height": 768})
    page.wait_for_timeout(500)
    after = page.locator("#chart-tests svg").bounding_box()["width"]
    assert abs(after - before) > 10

    page.click("#theme-toggle")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.wait_for_timeout(300)
    dark = page.evaluate(
        "() => window.echarts.getInstanceByDom("
        "document.getElementById('chart-tests')).getOption().color"
    )
    assert dark == ["#6397FF", "#68D1FF", "#58C99A", "#E7B45A", "#B9A6FF", "#9698A7"]
    sign_out(page)
    assert console_errors == []


def test_entry_project_dropdown_hides_expired_assignment(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        row = connection.execute(
            "SELECT a.id, a.end_date FROM project_assignments a"
            " JOIN projects p ON p.id = a.project_id"
            " JOIN users u ON u.id = a.user_id"
            " WHERE p.code = 'P2' AND u.username = 'john'"
        ).fetchone()
        assert row is not None
        assignment_id, original_end = row
        connection.execute(
            "UPDATE project_assignments SET end_date = ? WHERE id = ?",
            ((date.today() - timedelta(days=1)).isoformat(), assignment_id),
        )
    try:
        login(page, live_server, "john")
        page.goto(f"{live_server}/entries/new")
        row_locator = page.locator(".work-row").first
        expect(
            row_locator.locator('[data-field="project_id"] option', has_text="P1")
        ).to_have_count(1)
        expect(
            row_locator.locator('[data-field="project_id"] option', has_text="P2")
        ).to_have_count(0)

        # A backdated entry inside the assignment window still offers the project.
        backdated = (date.today() - timedelta(days=2)).isoformat()
        page.goto(f"{live_server}/entries/new?work_date={backdated}")
        row_locator = page.locator(".work-row").first
        expect(
            row_locator.locator('[data-field="project_id"] option', has_text="P2")
        ).to_have_count(1)
        sign_out(page)
        assert console_errors == []
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute(
                "UPDATE project_assignments SET end_date = ? WHERE id = ?",
                (original_end, assignment_id),
            )


def test_project_capacity_tab_kpis_and_empty_state(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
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


def test_admin_backup_creation_lists_file(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    backups_dir = live_database.with_name("backups")
    before = {path.name for path in backups_dir.glob("*.db")} if backups_dir.exists() else set()
    try:
        login(page, live_server, "admin1")
        page.goto(f"{live_server}/admin/backups")
        if page.locator("text=No backups found.").count():
            expect(page.locator("text=No backups found.")).to_be_visible()
        page.click("button:has-text('Create backup now')")
        expect(page.locator(".alert-success")).to_contain_text("Backup created:")
        expect(page.locator("table")).to_contain_text(".db")
        expect(page.locator("main")).to_contain_text("Size (KB)")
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
    login(page, live_server, "admin1")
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


def test_leave_tracker_personal_and_team_calendar_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/leaves")
    expect(page.locator("h1")).to_contain_text("Leave tracker")
    page.fill("#f-start_date", "2026-12-14")
    page.fill("#f-end_date", "2026-12-15")
    page.select_option("#f-leave_type", "pto")
    page.select_option("#f-day_portion", "full")
    page.fill("#f-notes", "Browser leave plan")
    page.click("button:has-text('Save leave plan')")
    expect(page.locator(".alert-success")).to_contain_text("Leave plan saved.")
    expect(page.locator("table")).to_contain_text("Browser leave plan")
    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Remove')")
    expect(page.locator(".alert-success")).to_contain_text("Leave plan removed.")
    sign_out(page)

    login(page, live_server, "manager")
    page.goto(f"{live_server}/leaves/team?view=week&anchor=2026-12-14")
    expect(page.locator("h1")).to_contain_text("Team leave calendar")
    page.select_option("#lt-team", "")
    page.select_option("#lt-user", "")
    page.select_option("#lt-type", "pto")
    page.click("button:has-text('Apply')")
    page.click("a:has-text('Month view')")
    expect(page.locator("main")).to_contain_text("December 2026")
    sign_out(page)
    assert console_errors == []


def test_section10_theme_label_describes_action(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/")
    label = page.locator("#theme-label")
    expect(label).to_have_text("Dark")
    page.click("#theme-toggle")
    expect(label).to_have_text("Light")
    expect(page.locator("#theme-toggle")).to_have_attribute("aria-label", "Switch to light mode")
    page.reload()
    expect(label).to_have_text("Light")
    page.click("#theme-toggle")
    expect(label).to_have_text("Dark")
    assert console_errors == []


def test_section10_leave_legend_and_pto_label(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.goto(f"{live_server}/leaves/team")
    legend = page.locator("[aria-label='Calendar legend']")
    expect(legend).to_contain_text("Leave")
    expect(legend).to_contain_text("Half day")
    expect(legend).to_contain_text("Holiday")
    expect(legend).to_contain_text("Weekend")

    page.goto(f"{live_server}/leaves")
    page.fill("#f-start_date", "2027-03-01")
    page.fill("#f-end_date", "2027-03-01")
    page.select_option("#f-leave_type", label="Paid time off (PTO)")
    page.fill("#f-notes", "QE PTO label check")
    page.click("button:has-text('Save leave plan')")
    expect(page.locator("main")).to_contain_text("Paid time off (PTO)")
    sign_out(page)
    assert console_errors == []


def test_section10_admin_empty_personal_guidance(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    page.click("#tab-my-overview-btn")
    expect(
        page.locator(".dashboard-note", has_text="Admin account has no personal entries")
    ).to_be_visible()
    expect(page.locator("button[data-bs-tab-target='#tab-team-portfolio']")).to_have_text(
        "View team data"
    )
    sign_out(page)
    assert console_errors == []


def test_section10_project_code_required_message(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects WHERE code='P1'").fetchone()[0]
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/projects/{project_id}/edit")
    page.fill("#f-code", "")
    page.click("button:has-text('Save changes')")
    expect(page.locator("#code-error")).to_contain_text("Project code is required.")
    expect(page.locator("main")).not_to_contain_text("Input should be a valid string")
    sign_out(page)
    assert all("422 (Unprocessable Content)" in error for error in console_errors)


def test_section10_zero_hours_are_rejected(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        john_id = connection.execute("SELECT id FROM users WHERE username='john'").fetchone()[0]
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/settings")
    page.fill("#s-standard_workday_hours", "0")
    valid = page.locator("#s-standard_workday_hours").evaluate(
        "el => ({valid: el.checkValidity(), message: el.validationMessage})"
    )
    assert valid["valid"] is False
    assert valid["message"]

    page.goto(f"{live_server}/capacity")
    page.fill(f"#cap-{john_id}", "0")
    valid = page.locator(f"#cap-{john_id}").evaluate(
        "el => ({valid: el.checkValidity(), message: el.validationMessage})"
    )
    assert valid["valid"] is False
    assert valid["message"]
    sign_out(page)
    assert console_errors == []


def test_section10_dashboard_charts_precede_collapsed_details_and_toggle(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    page.click("#tab-my-overview-btn")
    details = page.locator("details.dashboard-disclosure")
    expect(details).to_have_count(12)
    assert page.evaluate(
        "Array.from(document.querySelectorAll('details.dashboard-disclosure')).every(d => !d.open)"
    )
    assert page.evaluate(
        "() => {"
        " const d = document.querySelector('#personal-details').getBoundingClientRect().top;"
        " return Array.from(document.querySelectorAll('[data-chart]'))"
        "   .filter(n => n.id.startsWith('personal-'))"
        "   .every(n => n.getBoundingClientRect().top < d);"
        "}"
    )
    page.click("#tab-team-portfolio-btn")
    assert page.evaluate(
        "() => {"
        " const d = document.querySelector('#team-details').getBoundingClientRect().top;"
        " return Array.from(document.querySelectorAll('#team-charts [data-chart]'))"
        "   .every(n => n.getBoundingClientRect().top < d);"
        "}"
    )
    assert page.evaluate(
        "() => document.querySelector('#team-capacity').getBoundingClientRect().top >"
        " document.querySelector('#chart-automation-velocity').getBoundingClientRect().top"
    )
    page.locator("#team-capacity summary").click()
    expect(page.locator("#team-capacity")).to_have_attribute("open", "")
    page.reload()
    expect(page.locator("#team-capacity")).to_have_attribute("open", "")
    page.locator("#team-capacity summary").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#team-capacity")).not_to_have_attribute("open", "")
    sign_out(page)
    assert console_errors == []


def test_section10_project_charts_precede_collapsed_details(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects WHERE code='P1'").fetchone()[0]
    login(page, live_server, "manager")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}")
    expect(page.locator("details.dashboard-disclosure")).to_have_count(8)
    expect(page.locator("[data-chart]")).to_have_count(13)
    assert page.evaluate(
        "() => {"
        " const d = document.querySelector('#project-details').getBoundingClientRect().top;"
        " return Array.from(document.querySelectorAll('#project-charts [data-chart]'))"
        "   .every(n => n.getBoundingClientRect().top < d);"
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
                   CASE WHEN m.execution_type IN ('automated','mixed')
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
    login(page, live_server, "admin1")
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
    login(page, live_server, "manager")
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
    login(page, live_server, "manager")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}&phase_id={phase_id}")
    effort = page.locator("main .kpi-card", has_text="Effort consumed").inner_text()
    assert "0.00 h" not in effort
    sign_out(page)
    assert console_errors == []


def test_section10_team_exact_date_and_over_capacity_units(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/?team_period=7&work_date=2026-11-16")
    expect(page.locator("#d-period")).to_have_value("exact")
    expect(page.locator("#d-work_date")).to_have_value("2026-11-16")
    kpi = page.locator("#team-dashboard .kpi-card", has_text="Over capacity")
    expect(kpi).to_contain_text("entries /")
    expect(kpi).to_contain_text("engineers")
    sign_out(page)
    assert console_errors == []


def test_section10_chart_legend_has_no_pager(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    texts = page.locator("#chart-effort-trend text").all_text_contents()
    assert "Project work" in texts
    assert "Non-project" in texts
    assert not any(re.fullmatch(r"\d+/\d+", text) for text in texts)
    sign_out(page)
    assert console_errors == []


def test_section10_entry_warning_deduplication(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-18")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("QE duplicate warning check")
    row.locator('[data-field="hours"]').fill("8")
    row.locator(".add-metric").click()
    first = row.locator(".metric-group").first
    first.locator('[data-field="testing_category_id"]').select_option(label="UI")
    first.locator('[data-field="executed"]').fill("2")
    first.locator('[data-field="passed"]').fill("1")
    first.locator('[data-field="failed"]').fill("1")
    row.locator(".add-metric").click()
    second = row.locator(".metric-group").nth(1)
    second.locator('[data-field="testing_category_id"]').select_option(label="API")
    second.locator('[data-field="executed"]').fill("2")
    second.locator('[data-field="passed"]').fill("1")
    second.locator('[data-field="failed"]').fill("1")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    warning = page.locator(".alert-warning", has_text="Failed tests have no follow-up")
    expect(warning).to_have_count(1)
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
    login(page, live_server, "manager")
    page.goto(
        f"{live_server}/projects/progress?project_id={project_id}"
        "&start_date=2026-11-10&end_date=2026-11-20"
    )
    expect(page.locator(f"tr[data-recent-work='{work_id}']")).to_have_count(0)
    sign_out(page)
    assert console_errors == []


def test_section10_personal_range_updates_live(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    page.click("#tab-my-overview-btn")
    range_label = page.locator("#personal-range")
    before = range_label.inner_text()
    today = date.today()
    page.select_option("#p-period", "30")
    expect(range_label).not_to_have_text(before)
    expect(page.locator("#p-start")).to_have_value((today - timedelta(days=29)).isoformat())
    expect(page.locator("#p-end")).to_have_value(today.isoformat())
    page.click("button:has-text('Update my dashboard')")
    assert "personal_period=30" in page.url
    page.click("#tab-my-overview-btn")
    page.select_option("#p-period", "7")
    expect(page.locator("#p-start")).to_have_value((today - timedelta(days=6)).isoformat())
    expect(range_label).to_contain_text((today - timedelta(days=6)).strftime("%d %b %Y"))
    sign_out(page)
    assert console_errors == []


def test_section10_kpi_help_tooltip_is_not_clipped(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/?personal_period=30")
    buttons = page.locator("section[aria-labelledby='personal-heading'] .metric-help")
    first = buttons.first
    last = buttons.nth(5)
    card = first.locator("xpath=ancestor::div[contains(@class,'kpi-card')]").first
    expect(card).to_have_css("overflow", "visible")
    first.hover()
    expect(first).to_have_class(re.compile(r"tooltip-align-start"))
    middle = buttons.nth(2)
    middle.hover()
    middle_card = middle.locator("xpath=ancestor::div[contains(@class,'kpi-card')]").first
    expect(middle_card).to_have_css("z-index", "1090")
    last.hover()
    expect(last).to_have_class(re.compile(r"tooltip-align-end"))
    style = last.evaluate(
        "el => { const s = getComputedStyle(el, '::after');"
        " return {display: s.display, content: s.content, right: s.right, left: s.left}; }"
    )
    assert style["display"] == "block"
    assert style["content"] not in {"none", "normal", '""'}
    assert style["right"] == "0px"
    for title in ("Tests executed", "Pass rate", "Failure rate"):
        card = page.locator("section[aria-labelledby='personal-heading'] .kpi-card", has_text=title)
        expect(card.locator(".metric-help")).to_have_count(1)
    sign_out(page)
    assert console_errors == []


def test_section10_chart_series_colors_are_distinguishable(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects WHERE code='P1'").fetchone()[0]
    login(page, live_server, "manager")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}")

    def colors(selector: str) -> tuple[list[str], int]:
        result = page.evaluate(
            """selector => {
              const chart = document.querySelector(selector);
              const seen = new Set();
              let dashed = 0;
              const excluded = ['none', '#E0E0E0', '#C9C9C9', '#ccc', '#000', 'rgb(0,0,0)'];
              chart?.querySelectorAll('path').forEach(path => {
                const stroke = path.getAttribute('stroke');
                if (!stroke || excluded.includes(stroke)) return;
                seen.add(stroke);
                if (path.getAttribute('stroke-dasharray')) dashed += 1;
              });
              return {colors: Array.from(seen), dashed};
            }""",
            selector,
        )
        return result["colors"], result["dashed"]

    progress_colors, dashed = colors("#c-progress")
    assert len(progress_colors) >= 2
    assert dashed >= 1
    defect_colors, _ = colors("#c-defects")
    assert len(defect_colors) >= 2

    page.click("#theme-toggle")
    progress_dark, dashed_dark = colors("#c-progress")
    assert len(progress_dark) >= 2 and dashed_dark >= 1
    assert progress_dark != progress_colors
    sign_out(page)
    assert console_errors == []


def test_section10_profile_link_and_mobile_edit(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.locator("#sidebar-user-toggle").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#sidebar-user-menu")).to_contain_text("My Profile")
    page.click("a[href='/account/profile']")
    expect(page.locator("h1")).to_have_text("My Profile")
    expect(page.locator("main")).to_contain_text("john.sample@pfizer.com")
    page.fill("#f-mobile", "+1 555 010 1234")
    page.click("button:has-text('Save profile')")
    expect(page.locator("#profile-mobile")).to_have_text("+1 555 010 1234")
    page.reload()
    expect(page.locator("#profile-mobile")).to_have_text("+1 555 010 1234")
    sign_out(page)
    assert console_errors == []


def test_section10_dark_risk_matrix_total_contrast(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.goto(f"{live_server}/raid")
    if page.locator("html").get_attribute("data-theme") != "dark":
        page.click("#theme-toggle")
    result = page.locator(".matrix-total").evaluate(
        """element => {
          const parse = value => {
            const match = value.match(/rgba?\\(([^)]+)\\)/);
            if (!match) return null;
            const parts = match[1].split(',').map(Number);
            return {r: parts[0], g: parts[1], b: parts[2], a: parts[3] ?? 1};
          };
          const luminance = ({r, g, b}) => {
            const channel = value => {
              value /= 255;
              return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
            };
            return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
          };
          let node = element;
          let background = null;
          while (node && node !== document.documentElement) {
            const candidate = parse(getComputedStyle(node).backgroundColor);
            if (candidate && candidate.a > 0.01) { background = candidate; break; }
            node = node.parentElement;
          }
          const foreground = parse(getComputedStyle(element).color);
          const first = luminance(foreground);
          const fallback = parse(getComputedStyle(document.body).backgroundColor);
          const second = luminance(background || fallback);
          return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
        }"""
    )
    assert result >= 3
    sign_out(page)
    assert console_errors == []


def test_section10_chart_tooltips_separate_labels_and_values(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.goto(f"{live_server}/")

    def show_tip(selector: str) -> list[str]:
        page.evaluate(
            """selector => {
              const instance = window.echarts?.getInstanceByDom(document.querySelector(selector));
              instance?.dispatchAction({type: 'showTip', seriesIndex: 0, dataIndex: 0});
            }""",
            selector,
        )
        page.wait_for_timeout(250)
        return page.evaluate(
            """() => Array.from(document.querySelectorAll('div'))
              .filter(element => {
                const style = getComputedStyle(element);
                return style.position === 'absolute' && style.display !== 'none'
                  && element.innerText.trim();
              })
              .map(element => element.innerText.trim())"""
        )

    pie_texts = show_tip("#chart-health")
    assert any(": " in text and "(" in text for text in pie_texts), pie_texts
    axis_texts = show_tip("#chart-effort-trend")
    assert any("Project work:" in text for text in axis_texts), axis_texts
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
    login(page, live_server, "manager")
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


def test_section10_static_assets_are_versioned(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    page.goto(f"{live_server}/")
    sources = page.locator("script[src*='/static/js/'], link[href*='/static/css/']").evaluate_all(
        "els => els.map(el => el.getAttribute('src') || el.getAttribute('href'))"
    )
    assert sources
    assert all("?v=" in source for source in sources)
    sign_out(page)
    assert console_errors == []


def test_admin_teams_capacity_forecast_and_bulk_review(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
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
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/projects/{project_id}?tab=plan")
    row = page.locator(f"form[action='/projects/{project_id}/phases/{phase_id}']")
    row.locator("input[name='progress_pct']").fill("30")
    row.locator("select[name='status']").select_option("in_progress")
    row.locator("button[type='submit']").click()
    expect(page.locator(".alert-success")).to_contain_text("updated")

    page.goto(f"{live_server}/admin/settings")
    page.fill("#s-end_of_day_time", "22:30")
    page.locator("#s-reportable_entry_statuses-locked").click()
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[data-confirm='Save setting changes?']")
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


def test_week_bulk_submit_and_repeat_last_week(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        taken = {
            row[0]
            for row in connection.execute(
                "SELECT de.work_date FROM daily_entries de JOIN users u ON u.id = de.user_id "
                "WHERE u.username = 'john'"
            )
        }
        project_id = connection.execute("SELECT id FROM projects WHERE code = 'P1'").fetchone()[0]
        activity_id = connection.execute(
            "SELECT id FROM activity_types WHERE is_active = 1 ORDER BY sort_order LIMIT 1"
        ).fetchone()[0]
    day = date(2026, 10, 5)
    while day.isoformat() in taken or day.weekday() >= 5:
        day += timedelta(days=1)
    login(page, live_server, "john")
    token = page.get_attribute("meta[name='csrf-token']", "content")
    created = page.request.post(
        f"{live_server}/api/v1/daily-entries",
        data=json.dumps(
            {
                "work_date": day.isoformat(),
                "job_function": "Automation Engineer",
                "standard_capacity_hours": "8",
                "works": [
                    {
                        "project_id": project_id,
                        "activity_type_id": activity_id,
                        "title": "Week work",
                        "hours": "2",
                    }
                ],
            }
        ),
        headers={"x-csrf-token": token or "", "content-type": "application/json"},
    )
    assert created.ok, created.text()
    page.goto(f"{live_server}/entries?week={day.isoformat()}")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button:has-text('Submit week drafts')")
    expect(page.locator(".alert-success")).to_contain_text("Submitted")

    page.goto(f"{live_server}/entries/new?work_date=2027-01-05")
    page.click("button[name='repeat']")
    expect(page.locator("main")).to_contain_text("no entry from the same weekday last week")
    sign_out(page)
    assert console_errors == []


def test_record_rendered_templates(page: Page, live_server: str) -> None:
    response = page.request.get(f"{live_server}/__coverage/templates")
    assert response.ok
    names = response.json().get("templates", [])
    coverage_tracker.write_templates(names)


def test_section11_team_dashboard_has_no_mojibake(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    summary = page.locator("[data-testid='team-summary']").locator("xpath=following-sibling::p[1]")
    expect(summary).to_contain_text("Showing")
    assert "â€" not in page.content()
    assert "—" in summary.inner_text()
    sign_out(page)
    assert console_errors == []


def test_section11_notification_text_wraps_and_actions_stay_visible(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        user_id = connection.execute("SELECT id FROM users WHERE username = 'admin1'").fetchone()[0]
        connection.execute(
            "INSERT INTO notifications (recipient_user_id, category, entity_type,"
            " entity_id, title, summary, link_url, is_read, created_at)"
            " VALUES (?, 'raid', 'risk', 1, 'Long notification', ?, '/', 0, datetime('now'))",
            (user_id, "Y" * 300),
        )
        connection.commit()
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/notifications")
    page.evaluate(
        """() => {
          const title = document.querySelector('.notification-row-title');
          if (title) title.textContent = 'X'.repeat(300);
        }"""
    )
    metrics = page.evaluate(
        """() => {
          const title = document.querySelector('.notification-row-title');
          const row = title?.closest('.list-group-item');
          const button = row
            ? [...row.querySelectorAll('button')].find((node) =>
                /Mark read|Open/.test(node.innerText)
              )
            : null;
          return {
            found: Boolean(title && row && button),
            rowWidth: row?.getBoundingClientRect().width || 0,
            rowScroll: row?.scrollWidth || 0,
            buttonRight: button?.getBoundingClientRect().right || 0,
            viewport: window.innerWidth,
          };
        }"""
    )
    assert metrics["found"], metrics
    assert metrics["rowScroll"] <= metrics["rowWidth"] + 2
    assert 0 < metrics["buttonRight"] <= metrics["viewport"]
    sign_out(page)
    assert console_errors == []


def test_section11_long_project_name_wraps_table(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/projects")
    page.evaluate(
        """() => {
          const cell = document.querySelector('table tbody tr td:nth-child(2)');
          const span = cell && cell.querySelector('.table-truncate-name');
          if (span) span.textContent = 'L'.repeat(200);
          else if (cell) cell.textContent = 'L'.repeat(200);
        }"""
    )
    widths = page.evaluate(
        """() => {
          const wrap = document.querySelector('.table-responsive');
          return {client: wrap.clientWidth, scroll: wrap.scrollWidth};
        }"""
    )
    assert widths["scroll"] <= widths["client"] + 2
    sign_out(page)
    assert console_errors == []


def test_section11_settings_and_lookup_copy_are_human_readable(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/settings")
    expect(page.locator("body")).not_to_contain_text("standard_workday_hours")
    page.goto(f"{live_server}/admin/lookups")
    expect(page).to_have_url(f"{live_server}/admin/lookups/activity-types")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    expect(page.locator("main label[for^='l-']").first).to_have_text("Label")
    expect(page.locator("main label[for^='o-']").first).to_have_text("Order")
    sign_out(page)
    assert console_errors == []


def test_section11_reports_invalid_range_not_a_permission_problem(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/reports?start_date=2030-01-01&end_date=2020-01-01")
    expect(page.locator("main")).to_contain_text("Fix the filters")
    expect(page.locator("main")).not_to_contain_text("cannot export CSV files")
    expect(page.locator("main")).to_contain_text("start date must be on or before the end")
    sign_out(page)
    assert console_errors == []


def test_section11_project_request_preserves_values_on_error(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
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
    login(page, live_server, "manager")
    page.goto(f"{live_server}/followups/new")
    expect(page.locator("#f-affected_tests")).to_have_value("")
    page.click("button:has-text('Create follow-up')")
    expect(page.locator("#error-summary")).to_contain_text("Follow-up summary is required.")
    expect(page.locator("#error-summary")).not_to_contain_text("Input should be")
    sign_out(page)


def test_section11_notification_badge_id_is_unique(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.evaluate("document.getElementById('notification-bell-btn').click()")
    expect(page.locator(".dropdown-menu.show")).to_be_visible()
    page.wait_for_selector(".notification-menu-list", timeout=3000)
    count = page.evaluate("document.querySelectorAll('#nav-bell-badge').length")
    assert count == 1
    sign_out(page)
    assert console_errors == []


def test_section11_entry_controls_align_and_have_visible_borders(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        entry_id = connection.execute(
            "SELECT id FROM daily_entries ORDER BY id LIMIT 1"
        ).fetchone()[0]
    login(page, live_server, "admin1")
    page.evaluate("() => localStorage.setItem('dt-theme', 'light')")
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.goto(f"{live_server}/entries/{entry_id}", wait_until="networkidle")
    alignment = page.evaluate(
        """() => {
          const selector = [
            '.entry-actions > .btn',
            '.entry-actions .entry-copy-form input',
            '.entry-actions .entry-copy-form button',
          ].join(',');
          const controls = Array.from(document.querySelectorAll(selector));
          const heights = controls.map((el) => el.getBoundingClientRect().height);
          const offCentre = Array.from(document.querySelectorAll('.entry-actions > .btn'))
            .filter((el) => {
              const box = el.getBoundingClientRect();
              const range = document.createRange();
              range.selectNodeContents(el);
              const text = range.getBoundingClientRect();
              return Math.abs(
                (box.top + box.height / 2) - (text.top + text.height / 2)
              ) > 3;
            }).length;
          return {heights, offCentre};
        }"""
    )
    assert alignment["heights"], alignment
    assert all(abs(height - 40) <= 1 for height in alignment["heights"]), alignment
    assert alignment["offCentre"] == 0, alignment

    page.set_viewport_size({"width": 1366, "height": 768})
    page.goto(f"{live_server}/entries/{entry_id}/edit", wait_until="networkidle")
    day = page.evaluate(
        """() => ['f-work_date', 'f-standard_capacity_hours', 'f-day_status', 'f-job_function']
          .map((id) => {
            const input = document.getElementById(id);
            const label = document.querySelector(`label[for="${id}"]`);
            return {
              width: input.getBoundingClientRect().width,
              labelHeight: label.getBoundingClientRect().height,
            };
          })"""
    )
    assert all(item["width"] >= 250 for item in day), day
    assert all(item["labelHeight"] <= 24 for item in day), day

    borders = page.evaluate(
        """() => {
          const input = getComputedStyle(document.getElementById('f-work_date')).borderColor;
          const button = getComputedStyle(document.querySelector('#add-work')).borderColor;
          return {input, button};
        }"""
    )
    assert borders["input"] == "rgb(138, 138, 138)", borders
    assert borders["button"] == "rgb(0, 0, 201)", borders
    sign_out(page)
    assert console_errors == []


def test_section11_project_dashboard_reaches_bottom_details(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "manager")
    page.set_viewport_size({"width": 1920, "height": 812})
    page.goto(f"{live_server}/projects/progress?project_id=1", wait_until="networkidle")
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


def test_section11_dark_comment_surface_uses_theme_colour(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.evaluate("() => localStorage.setItem('dt-theme', 'dark')")
    page.goto(f"{live_server}/", wait_until="networkidle")
    colours = page.evaluate(
        """() => {
          const probe = document.createElement('div');
          probe.className = 'bg-light-subtle';
          probe.textContent = 'probe';
          document.body.appendChild(probe);
          const style = getComputedStyle(probe);
          const result = {background: style.backgroundColor, color: style.color};
          probe.remove();
          return result;
        }"""
    )
    assert colours["background"] == "rgb(24, 27, 38)", colours
    assert colours["color"] == "rgb(255, 255, 255)", colours
    sign_out(page)
    assert console_errors == []


def test_phase_c_d_new_ui_features(page: Page, live_server: str, console_errors: list[str]) -> None:
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/teams", wait_until="networkidle")
    expect(page.locator("h1")).to_contain_text("Teams")
    page.fill("#t-name", "E2E Automation Team")
    page.fill("#t-code", "E2E-TEAM")
    page.click("form[action='/admin/teams'] button[type='submit']")
    page.wait_for_load_state("networkidle")
    expect(page.locator("table")).to_contain_text("E2E-TEAM")

    page.goto(f"{live_server}/raid/new?kind=risks", wait_until="networkidle")
    expect(page.locator("#risk-score-preview")).to_contain_text("Score preview:")

    page.goto(f"{live_server}/capacity/forecast", wait_until="networkidle")
    expect(page.locator("h1")).to_contain_text("Roadmap & Capacity Forecast")

    page.goto(f"{live_server}/entries/new", wait_until="networkidle")
    first_row = page.locator(".work-row").first
    first_row.locator("select[data-field='project_id']").select_option(index=1)
    first_row.locator("select[data-field='activity_type_id']").select_option(index=1)
    first_row.locator(".quick-hours-btn").first.click()
    expect(page.locator("#totals-panel")).to_contain_text("1.00")
    sign_out(page)
    assert console_errors == []


def test_ui_ux_audit_fixes(page: Page, live_server: str, console_errors: list[str]) -> None:
    login(page, live_server, "admin1")

    # 1. Activity Search: Save/Load preset without CSP errors and q param preserved.
    page.goto(f"{live_server}/search/activity?q=test&status=submitted", wait_until="networkidle")
    expect(page.locator("#s-q")).to_have_value("test")
    expect(page.locator("#s-estatus")).to_have_value("submitted")
    page.click("#save-search-preset")
    expect(page.locator("#save-search-preset")).to_contain_text("Filter saved!")
    page.click("#load-search-preset")
    page.wait_for_load_state("networkidle")

    # 2. Dashboard: editing From date switches period to custom.
    page.goto(f"{live_server}/", wait_until="networkidle")
    page.click("#tab-my-overview-btn")
    page.fill("#p-start", "2026-12-01")
    page.dispatch_event("#p-start", "change")
    expect(page.locator("#p-period")).to_have_value("custom")

    # 3. Entry form: Add project work shows inline hint when required fields are empty.
    page.goto(f"{live_server}/entries/new", wait_until="networkidle")
    first_row = page.locator(".work-row").first
    first_row.locator("select[data-field='project_id']").select_option(index=1)
    page.click("#add-work")
    expect(first_row.locator(".work-row-add-hint")).to_be_visible()

    # 4. Admin Teams & Roles: accessible labels and role-scope-select.
    page.goto(f"{live_server}/admin/teams", wait_until="networkidle")
    expect(page.locator("input[name='name'][form^='team-edit-']").first).to_have_attribute(
        "aria-label", re.compile("Team name")
    )
    page.goto(f"{live_server}/admin/roles", wait_until="networkidle")
    expect(page.locator("select.role-scope-select").first).to_be_visible()

    # 5. Mobile (390x844): no horizontal page overflow on forecast & entries.
    page.set_viewport_size({"width": 390, "height": 844})
    for path in ("/capacity/forecast", "/entries"):
        page.goto(f"{live_server}{path}", wait_until="networkidle")
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        assert overflow is False, f"Unexpected horizontal overflow on {path}"

    page.set_viewport_size({"width": 1280, "height": 800})
    sign_out(page)
    assert console_errors == []

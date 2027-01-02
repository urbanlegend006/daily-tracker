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
    # Globals start empty per worker process; the controller clears old ledger files once.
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
        try:
            with opener.open(f"{base}/__coverage/templates", timeout=5) as response:
                names = json.loads(response.read().decode("utf-8")).get("templates", [])
            coverage_tracker.write_templates(names)
        except Exception:
            pass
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


# Session cookies are reused across tests so each sign-in is one cheap HTTP call,
# not a browser trip through the login form and the dashboard.
_ROLE_COOKIES: dict[str, list[dict]] = {}


def _http_sign_in(page: Page, base: str, username: str, password: str) -> list[dict]:
    request = page.context.request
    page_response = request.get(f"{base}/login")
    match = re.search(r'name="csrf_token" value="([^"]+)"', page_response.text())
    assert match is not None, "CSRF token not found on login page"
    request.post(
        f"{base}/login",
        form={
            "email": f"{username}.sample@pfizer.com",
            "password": password,
            "csrf_token": match.group(1),
        },
        max_redirects=0,
    )
    return page.context.cookies()


def use_actor(page: Page, base: str, username: str, password: str = TEST_PASSWORD) -> None:
    """Act as a sample user without loading any page (the test navigates next)."""
    role = ROLE_BY_USER.get(username)
    if role:
        coverage_tracker.note_actor(role)
    cookies = _ROLE_COOKIES.get(username)
    if cookies is None:
        _ROLE_COOKIES[username] = _http_sign_in(page, base, username, password)
        return
    page.context.add_cookies(cookies)
    # The cached session may have ended (password reset, deactivation); sign in again if so.
    check = page.context.request.get(f"{base}/notifications/badge", max_redirects=0)
    if check.status != 200:
        page.context.clear_cookies()
        _ROLE_COOKIES[username] = _http_sign_in(page, base, username, password)


def login(page: Page, base: str, username: str, password: str = TEST_PASSWORD) -> None:
    """Sign in a sample user and land on the dashboard."""
    use_actor(page, base, username, password)
    page.goto(f"{base}/")
    expect(page.locator("h1")).to_contain_text("Dashboard")


def ui_sign_out(page: Page) -> None:
    """Sign out through the sidebar account card (for tests of the sign-out UI itself)."""
    sidebar = page.locator("#sidebar")
    if not sidebar.is_visible():
        page.click("button[aria-controls='sidebar']")
        expect(sidebar).to_be_visible()
    page.locator("#sidebar-account .account-action-signout").click()


def sign_out(page: Page) -> None:
    """Drop the session locally without a browser navigation.

    localStorage is left alone so the field-coverage ledger survives until test teardown;
    each test has a fresh browser context anyway.
    """
    page.context.clear_cookies()


def run_axe_sweep(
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
        f"/projects/progress?project_id={project_id}",
        "/project-requests",
        "/raid?tab=risks",
        "/raid?tab=blockers",
        "/raid?tab=dependencies",
        "/raid?tab=actions",
        "/followups",
        "/followups/new",
        "/leaves",
        "/leaves/team",
        "/leaves/team?view=month",
        "/search/activity",
        f"/search/activity?selected_entry={entry_id}",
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
            page.goto(f"{live_server}{path}", wait_until="load")
            results = axe.run(page)
            if results.violations_count:
                failures.append((path, results.generate_report()))

    audit(manager_paths)

    # Open dashboard disclosures and expanded team queues are audited too.
    page.goto(f"{live_server}/?personal_period=30", wait_until="load")
    for summary in ("#personal-more-metrics > summary", "#personal-more-analytics > summary"):
        node = page.locator(summary)
        details = node.locator("xpath=..")
        if node.count() and not details.evaluate("el => el.open"):
            node.click()
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/ (personal disclosures expanded)", results.generate_report()))

    page.goto(f"{live_server}/?team_tab=1&team_period=7", wait_until="load")
    for summary in (
        "#team-pending > summary",
        "#team-capacity > summary",
        "#team-more-analytics > summary",
    ):
        node = page.locator(summary)
        details = node.locator("xpath=..")
        if node.count() and not details.evaluate("el => el.open"):
            node.click()
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/?team_tab=1 (queues expanded)", results.generate_report()))

    # Notification dropdown and expanded details are audited too.
    page.goto(f"{live_server}/notifications", wait_until="load")
    page.click("#notification-bell-btn")
    expect(page.locator("#notifications-dropdown-body")).to_be_visible()
    page.wait_for_timeout(400)
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/notifications (dropdown)", results.generate_report()))

    page.goto(f"{live_server}/projects/{project_id}?tab=plan", wait_until="load")
    details = page.locator("#deliverables details")
    if details.count():
        details.first.locator("summary").click()
        results = axe.run(page)
        if results.violations_count:
            failures.append(("/projects/{id}?tab=plan (expanded)", results.generate_report()))

    # Visible account card and mobile account popover are audited too.
    page.goto(f"{live_server}/", wait_until="load")
    expect(page.locator("#sidebar-account")).to_be_visible()
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/#sidebar-account", results.generate_report()))

    original_viewport = page.viewport_size or {"width": 1280, "height": 720}
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/", wait_until="load")
    page.click("#header-account-toggle")
    expect(page.locator("#header-account-menu")).to_be_visible()
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/#header-account-menu (390px)", results.generate_report()))
    page.keyboard.press("Escape")
    expect(page.locator("#header-account-menu")).to_be_hidden()
    page.set_viewport_size(original_viewport)

    sign_out(page)
    use_actor(page, live_server, "admin1")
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
    page.goto(f"{live_server}/projects/onboard", wait_until="load")
    page.click("button:has-text('Onboard project')")
    results = axe.run(page)
    if results.violations_count:
        failures.append(("/projects/onboard (errors)", results.generate_report()))

    assert not failures, "\n\n".join(f"{path} ({theme})\n{report}" for path, report in failures)
    sign_out(page)
    # The sweep deliberately visits a 404 page and submits an empty form (422).
    assert all(
        "404 (Not Found)" in error
        or "422 (Unprocessable Content)" in error
        or "422 (Unprocessable Entity)" in error
        for error in console_errors
    )


def confirm_modal(page: Page, *, accept: bool = True) -> None:
    """Confirm or cancel the in-app Bootstrap confirmation modal (#dt-confirm-modal)."""
    modal = page.locator("#dt-confirm-modal")
    expect(modal).to_be_visible()
    if accept:
        modal.locator("#dt-confirm-accept").click()
    else:
        modal.locator("button[data-bs-dismiss='modal']").last.click()
        expect(modal).to_be_hidden()

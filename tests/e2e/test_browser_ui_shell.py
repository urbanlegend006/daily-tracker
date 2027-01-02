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
    playwright_api,
    run_axe_sweep,
    sign_out,
    ui_sign_out,
    use_actor,
)


def test_search_role_visibility_and_mobile_navigation(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "validation-lead")
    nav = page.locator("#sidebar")
    expect(nav).to_contain_text("Project Requests")
    expect(nav).not_to_contain_text("Project Onboarding")
    expect(nav).not_to_contain_text("Administration")
    page.goto(f"{live_server}/search/activity")
    page.locator("summary:has-text('Advanced filters')").click()
    page.fill("#s-work_date", "2026-11-16")
    page.click("button:has-text('Search')")
    expect(page.locator("[data-entry-id]")).to_have_count(1)
    page.locator("#results a:has-text('Inspect')").first.click()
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
    page.select_option("#d-period", "exact")
    expect(page.locator("#d-work_date")).to_be_visible()
    page.fill("#d-work_date", "2026-11-16")
    expect(page.locator("#d-start")).to_have_value("")
    expect(page.locator("#d-end")).to_have_value("")
    page.select_option("#d-period", "7")
    expect(page.locator("#d-work_date")).to_have_value("")
    expect(page.locator("#d-start")).not_to_have_value("")
    expect(page.locator("#sidebar-account")).to_be_visible()
    expect(page.locator("#sidebar-account")).to_contain_text("Profile")
    expect(page.locator("#sidebar-account")).to_contain_text("Sign out")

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


def test_dashboard_and_progress_charts_render(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/?work_date=2026-11-16")
    expect(page.locator("[data-testid='team-summary']")).to_contain_text("2026")
    page.locator("#team-more-analytics > summary").click()
    expect(page.locator("#chart-tests svg")).to_have_count(1)
    expect(page.locator("#chart-progress")).to_contain_text("no data")
    page.goto(f"{live_server}/projects/progress?project_id=2")
    page.locator("#project-more-quality-charts > summary").click()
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

    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/?work_date=2026-11-16")
    expect(html).to_have_attribute("data-theme", "dark")
    page.locator("#team-more-analytics > summary").click()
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
    use_actor(page, live_server, "john")

    # Untouched entry shows a neutral readiness state; problems appear after an attempt.
    page.goto(f"{live_server}/entries/new?work_date=2026-11-27")
    expect(page.locator("#totals-panel dl.summary-list").first).to_be_visible()
    problems = page.locator("#totals-panel .summary-problems")
    expect(problems).to_have_count(1)
    expect(problems).to_be_hidden()
    page.click("button[value='submit']")
    confirm_modal(page)
    expect(problems).to_be_visible()

    page.goto(f"{live_server}/raid?tab=risks")
    expect(page.locator(".matrix-summary")).to_contain_text("Open risks in scope")
    expect(page.locator(".matrix-summary .matrix-total")).to_be_visible()
    sign_out(page)

    use_actor(page, live_server, "manager")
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
    assert all(
        "422 (Unprocessable Content)" in error or "422 (Unprocessable Entity)" in error
        for error in console_errors
    )


def test_design_system_surfaces_and_controls(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.goto(f"{live_server}/login")
    expect(page.locator(".auth-shell-login .auth-card")).to_be_visible()
    expect(page.locator(".auth-hero")).to_have_count(0)
    expect(page.locator(".auth-backdrop")).to_have_count(0)

    page.goto(f"{live_server}/register")
    expect(page.locator(".auth-hero")).to_be_visible()
    assert "linear-gradient" in page.evaluate(
        "getComputedStyle(document.querySelector('.auth-hero')).backgroundImage"
    )

    use_actor(page, live_server, "manager")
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
    assert styles["primaryRadius"] == "8px"
    assert styles["primaryBorder"] == "1px"
    assert styles["cardRadius"] == "12px"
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


def test_accessibility_axe_login_and_dashboard(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    axe = Axe()
    page.goto(f"{live_server}/login", wait_until="load")
    expect(page.locator("#f-email")).to_be_visible()
    login_results = axe.run(page)
    assert login_results.violations_count == 0, login_results.generate_report()

    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/", wait_until="load")
    expect(page.locator("main")).to_be_visible()
    dashboard_results = axe.run(page)
    assert dashboard_results.violations_count == 0, dashboard_results.generate_report()
    assert console_errors == []


def test_ui_manifest_covers_every_ui_route() -> None:
    from app.main import app

    manifest = json.loads(
        (ROOT / "tests" / "e2e" / "ui_coverage_manifest.json").read_text(encoding="utf-8")
    )
    routes = manifest["routes"]
    assert routes
    manifest_keys = {(item["method"], item["path"]) for item in routes}
    excluded = {"/health", "/favicon.ico"}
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
    sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in Path(__file__).resolve().parent.glob("test_*.py")
    )
    missing_tests = {
        name for item in routes for name in item["covered_by"] if f"def {name}(" not in sources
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

    use_actor(page, live_server, "john")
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
    use_actor(page, live_server, "manager")
    response = page.goto(f"{live_server}/roles/request")
    assert response is not None and response.ok, "/roles/request"

    sign_out(page)
    use_actor(page, live_server, "admin1")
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


@pytest.mark.parametrize("size", [(1440, 900), (1280, 800), (1024, 768)])
def test_desktop_geometry_no_horizontal_overflow(
    page: Page, live_server: str, size: tuple[int, int], console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": size[0], "height": size[1]})
    use_actor(page, live_server, "manager")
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
        use_actor(page, live_server, "manager")
        page.goto(f"{live_server}/?work_date=2026-11-16")
        duration = page.evaluate(
            "() => getComputedStyle(document.querySelector('.btn')).transitionDuration"
        )
        assert duration in {"0.01ms", "1e-05s", "0s"}, duration
        page.locator("#team-more-analytics > summary").click()
        expect(page.locator("#chart-tests svg")).to_have_count(1)
    finally:
        context.close()


XSS_PAYLOAD = '<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'


def test_xss_payloads_are_escaped(page: Page, live_server: str, console_errors: list[str]) -> None:
    use_actor(page, live_server, "john")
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
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/")
    page.keyboard.press("Tab")
    assert "skip-link" in page.evaluate("() => document.activeElement.className")
    page.keyboard.press("Enter")
    assert page.evaluate("() => document.activeElement.id") == "main-content"

    account = page.locator("#sidebar-account")
    expect(account).to_be_visible()
    actions = account.locator(".account-action")
    expect(actions).to_have_count(2)
    actions.nth(0).focus()
    assert page.evaluate(
        "() => document.activeElement.classList.contains('account-action-profile')"
    )
    page.keyboard.press("Tab")
    assert page.evaluate(
        "() => document.activeElement.classList.contains('account-action-signout')"
    )
    sign_out(page)
    assert console_errors == []


@pytest.mark.parametrize("size", [(1440, 900), (960, 768)])
def test_shell_header_and_sidebar_stay_pinned_while_scrolling(
    page: Page, live_server: str, size: tuple[int, int], console_errors: list[str]
) -> None:
    """Regression: sticky shell elements could be painted over the page after scrolling."""
    page.set_viewport_size({"width": size[0], "height": size[1]})
    use_actor(page, live_server, "manager")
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
    use_actor(page, live_server, "john")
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
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/users/{engineer_id}")
    page.locator("button:has-text('Unlock')").click()
    flash = page.locator(".flash-area .alert-success")
    expect(flash).to_contain_text("can sign in again.")
    expect(flash).to_be_hidden(timeout=9000)
    sign_out(page)
    assert console_errors == []


def test_dashboard_team_charts_palette_and_resize(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/?work_date=2026-11-16", wait_until="load")
    page.evaluate("() => localStorage.setItem('dt-theme', 'light')")
    page.reload(wait_until="load")
    page.locator("#team-more-analytics > summary").click()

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
    assert light == [
        "#0000C9",
        "#006EB2",
        "#187D5A",
        "#A96508",
        "#6B4FBB",
        "#9C3D7A",
        "#005E5E",
        "#B23A48",
        "#3F6C9E",
        "#7A5A2E",
        "#4E7D3A",
        "#7B4B94",
    ]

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
    assert dark == [
        "#6397FF",
        "#68D1FF",
        "#58C99A",
        "#E7B45A",
        "#B9A6FF",
        "#F39AC7",
        "#5ED6C8",
        "#F07888",
        "#A8C7FF",
        "#D7C48C",
        "#9FD17A",
        "#D2A8F0",
    ]
    sign_out(page)
    assert console_errors == []


def test_leave_tracker_personal_and_team_calendar_ui(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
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
    page.locator("details.lv-earlier summary").click()
    page.click("button:has-text('Remove')")
    confirm_modal(page)
    expect(page.locator(".alert-success")).to_contain_text("Leave plan removed.")
    sign_out(page)

    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/leaves/team?view=week&anchor=2026-12-14")
    expect(page.locator("h1")).to_contain_text("Team leave calendar")
    page.locator(".lv-filters summary").click()
    page.select_option("#lt-team", "")
    page.select_option("#lt-user", "")
    page.select_option("#lt-type", "pto")
    page.click("button:has-text('Apply')")
    page.click("a:has-text('Month')")
    expect(page.locator("main")).to_contain_text("December 2026")
    sign_out(page)
    assert console_errors == []


def test_section10_theme_label_describes_action(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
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
    use_actor(page, live_server, "manager")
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
    use_actor(page, live_server, "admin1")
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
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/projects/{project_id}/edit")
    page.fill("#f-code", "")
    page.click("button:has-text('Save changes')")
    expect(page.locator("#code-error")).to_contain_text("Project code is required.")
    expect(page.locator("main")).not_to_contain_text("Input should be a valid string")
    sign_out(page)
    assert all(
        "422 (Unprocessable Content)" in error or "422 (Unprocessable Entity)" in error
        for error in console_errors
    )


def test_section10_zero_hours_are_rejected(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        john_id = connection.execute("SELECT id FROM users WHERE username='john'").fetchone()[0]
    use_actor(page, live_server, "admin1")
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
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    page.click("#tab-my-overview-btn")
    details = page.locator("details.dashboard-disclosure")
    expect(details).to_have_count(9)
    assert page.evaluate(
        "Array.from(document.querySelectorAll('#personal-details details.dashboard-disclosure'))"
        ".every(d => !d.open)"
    )
    assert page.evaluate(
        "['team-at-risk', 'team-blockers', 'team-overdue']"
        ".every(id => document.getElementById(id).open)"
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
        " const d = document.querySelector('#team-details');"
        " return Array.from(document.querySelectorAll('#team-charts [data-chart]'))"
        "   .every(n => Boolean(n.compareDocumentPosition(d)"
        "     & Node.DOCUMENT_POSITION_FOLLOWING));"
        "}"
    )
    assert page.evaluate(
        "() => {"
        " const charts = document.querySelector('#team-charts');"
        " return ['team-pending', 'team-at-risk', 'team-blockers', 'team-capacity']"
        "   .every(id => Boolean(document.getElementById(id)"
        "     .compareDocumentPosition(charts) & Node.DOCUMENT_POSITION_FOLLOWING));"
        "}"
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


def test_section10_team_exact_date_and_over_capacity_units(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/?team_period=7&work_date=2026-11-16")
    expect(page.locator("#d-period")).to_have_value("exact")
    expect(page.locator("#d-work_date")).to_have_value("2026-11-16")
    kpi = page.locator("#team-dashboard .kpi-card", has_text="Over capacity")
    expect(kpi).to_contain_text("affected")
    expect(kpi).to_contain_text("engineers")
    sign_out(page)
    assert console_errors == []


def test_section10_chart_legend_has_no_pager(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    texts = page.locator("#chart-effort-trend text").all_text_contents()
    assert "Project work" in texts
    assert "Non-project" in texts
    assert not any(re.fullmatch(r"\d+/\d+", text) for text in texts)
    sign_out(page)
    assert console_errors == []


def test_section10_personal_range_updates_live(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    from app.utils.timeutil import local_today

    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    page.click("#tab-my-overview-btn")
    range_label = page.locator("#personal-range")
    before = range_label.inner_text()
    today = local_today()
    page.select_option("#p-period", "30")
    expect(range_label).to_have_text(before)
    expect(range_label).to_have_attribute("data-pending", "true")
    expect(page.locator("#p-start")).to_have_value((today - timedelta(days=29)).isoformat())
    expect(page.locator("#p-end")).to_have_value(today.isoformat())
    page.click("button:has-text('Update my dashboard')")
    assert "personal_period=30" in page.url
    page.click("#tab-my-overview-btn")
    expect(range_label).to_contain_text((today - timedelta(days=29)).strftime("%d %b %Y"))
    page.select_option("#p-period", "7")
    expect(page.locator("#p-start")).to_have_value((today - timedelta(days=6)).isoformat())
    expect(range_label).to_have_attribute("data-pending", "true")
    sign_out(page)
    assert console_errors == []


def _clone_entry_for_recent_day(live_database: Path, username: str) -> None:
    """Copy a seeded entry (with its work and metrics) to the latest weekday so it is reportable."""
    from app.utils.timeutil import local_today

    new_day = local_today() - timedelta(days=1)
    while new_day.weekday() >= 5:
        new_day -= timedelta(days=1)
    with sqlite3.connect(live_database) as connection:
        connection.row_factory = sqlite3.Row
        source = connection.execute(
            "SELECT de.id FROM daily_entries de JOIN users u ON u.id = de.user_id "
            "WHERE u.username = ? ORDER BY de.work_date DESC LIMIT 1",
            (username,),
        ).fetchone()
        assert source is not None
        src_id = source["id"]
        entry_row = dict(
            connection.execute("SELECT * FROM daily_entries WHERE id = ?", (src_id,)).fetchone()
        )
        entry_row.pop("id")
        next_entry_id = (
            connection.execute("SELECT COALESCE(MAX(id), 0) FROM daily_entries").fetchone()[0] + 1
        )
        entry_row["entry_code"] = f"DE-{next_entry_id:06d}"
        entry_row["work_date"] = new_day.isoformat()
        entry_row["status"] = "submitted"
        columns = ", ".join(entry_row)
        marks = ", ".join("?" for _ in entry_row)
        new_entry_id = connection.execute(
            f"INSERT INTO daily_entries ({columns}) VALUES ({marks})", tuple(entry_row.values())
        ).lastrowid
        for work in connection.execute(
            "SELECT * FROM project_work_entries WHERE daily_entry_id = ?", (src_id,)
        ).fetchall():
            work_row = dict(work)
            work_row.pop("id")
            next_work_id = (
                connection.execute(
                    "SELECT COALESCE(MAX(id), 0) FROM project_work_entries"
                ).fetchone()[0]
                + 1
            )
            work_row["work_code"] = f"WT-{next_work_id:06d}"
            work_row["daily_entry_id"] = new_entry_id
            w_columns = ", ".join(work_row)
            w_marks = ", ".join("?" for _ in work_row)
            new_work_id = connection.execute(
                f"INSERT INTO project_work_entries ({w_columns}) VALUES ({w_marks})",
                tuple(work_row.values()),
            ).lastrowid
            for metric in connection.execute(
                "SELECT * FROM test_metric_entries WHERE work_entry_id = ?", (work["id"],)
            ).fetchall():
                metric_row = dict(metric)
                metric_row.pop("id")
                metric_row["work_entry_id"] = new_work_id
                m_columns = ", ".join(metric_row)
                m_marks = ", ".join("?" for _ in metric_row)
                connection.execute(
                    f"INSERT INTO test_metric_entries ({m_columns}) VALUES ({m_marks})",
                    tuple(metric_row.values()),
                )
        connection.commit()


def test_section10_kpi_help_tooltip_is_not_clipped(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    _clone_entry_for_recent_day(live_database, "john")
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/?personal_period=30")
    buttons = page.locator("[data-primary-metrics] .metric-help")
    expect(buttons).to_have_count(3)
    first = buttons.first
    last = buttons.nth(2)
    card = first.locator("xpath=ancestor::div[contains(@class,'kpi-card')]").first
    expect(card).to_have_css("overflow", "visible")
    first.hover()
    expect(first).to_have_class(re.compile(r"tooltip-align-start"))
    middle = buttons.nth(1)
    middle.hover()
    middle_card = middle.locator("xpath=ancestor::div[contains(@class,'kpi-card')]").first
    expect(middle_card).to_have_css("z-index", "1090")
    last.hover()
    main_rect = page.locator("#main-content").bounding_box()
    last_rect = last.bounding_box()
    assert main_rect is not None and last_rect is not None
    if last_rect["x"] + 160 > main_rect["x"] + main_rect["width"]:
        expect(last).to_have_class(re.compile(r"tooltip-align-end"))
    else:
        style = last.evaluate(
            "el => { const s = getComputedStyle(el, '::after');"
            " return {display: s.display, content: s.content}; }"
        )
        assert style["display"] == "block"
        assert style["content"] not in {"none", "normal", '""'}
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
        for snapshot_date, planned, actual in (
            ("2026-11-01", 4000, 3500),
            ("2026-11-15", 6000, 5200),
        ):
            connection.execute(
                "INSERT INTO project_progress_snapshots "
                "(project_id, snapshot_date, planned_bp, calculated_bp, approved_bp, "
                "actual_effort_min, rule_version, is_override, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 0, 'progress-v1', 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                (project_id, snapshot_date, planned, actual, actual),
            )
        connection.commit()
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}")
    page.locator("#project-more-quality-charts > summary").click()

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
    profile_link = page.locator("#sidebar-account .account-action-profile")
    expect(profile_link).to_be_visible()
    profile_link.click()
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
    use_actor(page, live_server, "manager")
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
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/")
    page.click("#tab-team-portfolio-btn")
    page.locator("#team-more-analytics > summary").click()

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


def test_section10_static_assets_are_versioned(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/")
    sources = page.locator("script[src*='/static/js/'], link[href*='/static/css/']").evaluate_all(
        "els => els.map(el => el.getAttribute('src') || el.getAttribute('href'))"
    )
    assert sources
    assert all("?v=" in source for source in sources)
    sign_out(page)
    assert console_errors == []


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
    use_actor(page, live_server, "admin1")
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
    use_actor(page, live_server, "admin1")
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


def test_section11_reports_invalid_range_not_a_permission_problem(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/reports?start_date=2030-01-01&end_date=2020-01-01")
    expect(page.locator("main")).to_contain_text("Fix the filters")
    expect(page.locator("main")).not_to_contain_text("cannot export CSV files")
    expect(page.locator("main")).to_contain_text("start date must be on or before the end")
    sign_out(page)
    assert console_errors == []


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
            "SELECT d.id FROM daily_entries d JOIN users u ON u.id = d.user_id "
            "WHERE u.username = 'john' ORDER BY d.id LIMIT 1"
        ).fetchone()[0]
        connection.execute("UPDATE daily_entries SET status = 'draft' WHERE id = ?", (entry_id,))
        connection.commit()
    login(page, live_server, "john")
    page.evaluate("() => localStorage.setItem('dt-theme', 'light')")
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.goto(f"{live_server}/entries/{entry_id}", wait_until="load")
    alignment = page.evaluate(
        """() => {
          const selector = [
            '.entry-actions > .btn',
            '.entry-actions .entry-copy-form input:not([type="hidden"])',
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
    copy_alignment = page.evaluate(
        """() => {
          const labelEl = document.querySelector('.entry-copy-form .form-label');
          const inputEl = document.querySelector('.entry-copy-form input[type="date"]');
          if (!labelEl || !inputEl) return null;
          const label = labelEl.getBoundingClientRect();
          const input = inputEl.getBoundingClientRect();
          return {
            labelCentre: label.top + label.height / 2,
            inputCentre: input.top + input.height / 2,
            labelRight: label.right,
            inputLeft: input.left,
          };
        }"""
    )
    if copy_alignment is not None:
        assert abs(copy_alignment["labelCentre"] - copy_alignment["inputCentre"]) <= 3, (
            copy_alignment
        )
        assert copy_alignment["labelRight"] <= copy_alignment["inputLeft"] + 1, copy_alignment

    page.set_viewport_size({"width": 1366, "height": 768})
    page.goto(f"{live_server}/entries/{entry_id}/edit", wait_until="load")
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
    assert borders["button"] == "rgb(138, 138, 138)", borders
    sign_out(page)
    assert console_errors == []


def test_section11_dark_comment_surface_uses_theme_colour(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "admin1")
    page.evaluate("() => localStorage.setItem('dt-theme', 'dark')")
    page.goto(f"{live_server}/", wait_until="load")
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


def test_ui_ux_audit_fixes(page: Page, live_server: str, console_errors: list[str]) -> None:
    use_actor(page, live_server, "admin1")

    # 1. Activity Search: Save/Load preset without CSP errors and q param preserved.
    page.goto(f"{live_server}/search/activity?q=test&status=submitted", wait_until="load")
    expect(page.locator("#s-q")).to_have_value("test")
    expect(page.locator("#s-estatus")).to_have_value("submitted")
    page.click("#save-search-preset")
    expect(page.locator("#save-search-preset")).to_contain_text("Filter saved!")
    page.click("#load-search-preset")
    page.wait_for_load_state("networkidle")

    # 2. Dashboard: custom range reveals the date fields and editing From keeps custom.
    page.goto(f"{live_server}/", wait_until="load")
    page.click("#tab-my-overview-btn")
    expect(page.locator("#p-start")).to_be_hidden()
    page.select_option("#p-period", "custom")
    expect(page.locator("#p-start")).to_be_visible()
    page.fill("#p-start", "2026-12-01")
    page.dispatch_event("#p-start", "change")
    expect(page.locator("#p-period")).to_have_value("custom")

    # 3. Entry form: Add project work shows inline hint when required fields are empty.
    page.goto(f"{live_server}/entries/new", wait_until="load")
    first_row = page.locator(".work-row").first
    first_row.locator("select[data-field='project_id']").select_option(index=1)
    page.click("#add-work")
    expect(first_row.locator(".work-row-add-hint")).to_be_visible()

    # 4. Admin Teams & Roles: accessible labels and role-scope-select.
    page.goto(f"{live_server}/admin/teams", wait_until="load")
    expect(page.locator("input[name='name'][form^='team-edit-']").first).to_have_attribute(
        "aria-label", re.compile("Team name")
    )
    page.goto(f"{live_server}/admin/roles", wait_until="load")
    expect(page.locator("select.role-scope-select").first).to_be_visible()

    # 5. Mobile (390x844): no horizontal page overflow on forecast & entries.
    page.set_viewport_size({"width": 390, "height": 844})
    for path in ("/capacity/forecast", "/entries"):
        page.goto(f"{live_server}{path}", wait_until="load")
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        assert overflow is False, f"Unexpected horizontal overflow on {path}"

    page.set_viewport_size({"width": 1280, "height": 800})
    sign_out(page)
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


def test_sidebar_account_actions_are_visible_ordered_and_keyboard_reachable(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 720})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    account = page.locator("#sidebar-account")
    expect(account).to_be_visible()
    expect(page.locator("#sidebar-user-toggle")).to_have_count(0)
    expect(page.locator("#sidebar-user-menu")).to_have_count(0)

    actions = account.locator(".account-action")
    expect(actions).to_have_count(2)
    labels = [text.strip() for text in actions.all_inner_texts()]
    assert labels == ["Profile", "Sign out"], labels
    for index in range(2):
        expect(actions.nth(index)).to_be_visible()

    before = [actions.nth(index).bounding_box() for index in range(2)]
    assert all(box is not None for box in before), before
    tops = [box["y"] for box in before if box is not None]
    assert max(tops) - min(tops) <= 1, before

    account.hover()
    page.wait_for_timeout(200)
    after = [actions.nth(index).bounding_box() for index in range(2)]
    assert all(box is not None for box in after), after
    for first, second in zip(before, after, strict=False):
        assert first is not None and second is not None
        assert abs(second["y"] - first["y"]) <= 1, (before, after)

    actions.nth(0).focus()
    assert page.evaluate(
        "() => document.activeElement.classList.contains('account-action-profile')"
    )
    page.keyboard.press("Tab")
    assert page.evaluate(
        "() => document.activeElement.classList.contains('account-action-signout')"
    )
    sign_out(page)
    assert console_errors == []


def test_admin_sidebar_shows_all_links_on_laptop_and_scrolls_active_into_view(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1249, "height": 715})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    metrics = page.evaluate(
        """() => {
          const nav = document.querySelector('.sidebar-nav');
          const navRect = nav.getBoundingClientRect();
          return {
            navTop: navRect.top,
            navBottom: navRect.bottom,
            clientHeight: nav.clientHeight,
            scrollHeight: nav.scrollHeight,
            links: [...nav.querySelectorAll('a')].map((a) => {
              const rect = a.getBoundingClientRect();
              return {href: a.getAttribute('href'), top: rect.top, bottom: rect.bottom};
            }),
          };
        }"""
    )
    assert metrics["scrollHeight"] <= metrics["clientHeight"] + 1, metrics
    hidden = [
        link["href"]
        for link in metrics["links"]
        if link["top"] < metrics["navTop"] - 1 or link["bottom"] > metrics["navBottom"] + 1
    ]
    assert hidden == [], metrics
    expect(page.locator("#sidebar a[href='/admin']")).to_be_visible()
    expect(page.locator("#sidebar a[href='/audit']")).to_be_visible()

    page.set_viewport_size({"width": 1280, "height": 520})
    page.goto(f"{live_server}/capacity")
    active = page.evaluate(
        """() => {
          const nav = document.querySelector('.sidebar-nav');
          const link = nav.querySelector('.nav-link.active');
          const navRect = nav.getBoundingClientRect();
          const linkRect = link.getBoundingClientRect();
          return {
            navTop: navRect.top,
            navBottom: navRect.bottom,
            top: linkRect.top,
            bottom: linkRect.bottom,
            scrollTop: nav.scrollTop,
            overflows: nav.scrollHeight > nav.clientHeight,
          };
        }"""
    )
    assert active["overflows"] is True
    assert active["top"] >= active["navTop"] - 1 and active["bottom"] <= active["navBottom"] + 1, (
        active
    )
    assert active["scrollTop"] > 0, active
    sign_out(page)
    assert console_errors == []


def test_personal_dashboard_kpi_units_stay_on_one_line_desktop_and_mobile(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1249, "height": 715})
    login(page, live_server, "john")

    def unit_values() -> list[dict[str, object]]:
        if page.locator("#tab-my-overview-btn").count() > 0:
            page.click("#tab-my-overview-btn")
        return page.evaluate(
            """() => {
              const cards = document.querySelectorAll('.kpi-value-unit');
              return [...cards].map((el) => {
                const style = getComputedStyle(el);
                const rect = el.getBoundingClientRect();
                return {
                  text: el.textContent.trim(),
                  height: rect.height,
                  lineHeight: parseFloat(style.lineHeight),
                };
              });
            }"""
        )

    desktop = unit_values()
    assert len(desktop) >= 2, desktop
    for value in desktop:
        assert float(value["height"]) <= float(value["lineHeight"]) * 1.4, value

    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/")
    mobile = unit_values()
    assert len(mobile) >= 2, mobile
    for value in mobile:
        assert float(value["height"]) <= float(value["lineHeight"]) * 1.4, value
    sign_out(page)
    assert console_errors == []


def test_project_detail_tabs_stay_on_a_single_row(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1249, "height": 715})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/projects/1")
    tabs = page.evaluate(
        """() => [...document.querySelectorAll('.project-tabs .nav-link')].map((a) => {
          const rect = a.getBoundingClientRect();
          return {text: a.innerText.trim(), top: rect.top};
        })"""
    )
    assert len(tabs) >= 9, tabs
    tops = [tab["top"] for tab in tabs]
    assert max(tops) - min(tops) <= 1, tabs
    assert page.locator(".project-tabs").evaluate("el => getComputedStyle(el).overflowX") == "auto"
    sign_out(page)
    assert console_errors == []


def test_leave_tracker_date_inputs_span_card_width_and_stack(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    login(page, live_server, "john")
    page.goto(f"{live_server}/leaves")
    boxes = page.evaluate(
        """() => ['f-start_date', 'f-end_date'].map((id) => {
          const rect = document.getElementById(id).getBoundingClientRect();
          return {id, width: rect.width, top: rect.top, bottom: rect.bottom};
        })"""
    )
    assert all(box["width"] >= 240 for box in boxes), boxes
    assert boxes[1]["top"] >= boxes[0]["bottom"] - 1, boxes
    sign_out(page)
    assert console_errors == []


def test_activity_search_review_filter_aligns_with_neighbouring_controls(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    for width in (1249, 1024):
        page.set_viewport_size({"width": width, "height": 760})
        page.goto(f"{live_server}/search/activity")
        page.locator("summary:has-text('Advanced filters')").click()
        expect(page.locator("label[for='s-review']")).to_have_text("Follow-up status")
        positions = page.evaluate(
            """() => ['s-review', 's-has_risk', 's-has_blocker'].map((id) => {
              const rect = document.getElementById(id).getBoundingClientRect();
              return {id, top: rect.top, height: rect.height};
            })"""
        )
        tops = [item["top"] for item in positions]
        assert max(tops) - min(tops) <= 1, (width, positions)
        assert positions[0]["height"] <= 42, positions[0]
    sign_out(page)
    assert console_errors == []


def test_change_password_page_aligns_with_page_heading(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/account/password")
    offsets = page.evaluate(
        """() => {
          const heading = document.querySelector('main h1').getBoundingClientRect();
          const card = document.querySelector('main section.card').getBoundingClientRect();
          return {headingLeft: heading.left, cardLeft: card.left, cardWidth: card.width};
        }"""
    )
    assert abs(offsets["headingLeft"] - offsets["cardLeft"]) <= 1, offsets
    assert 360 <= offsets["cardWidth"] <= 780, offsets
    sign_out(page)
    assert console_errors == []


def test_entries_empty_state_keeps_cta_inside_dashed_panel(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    use_actor(page, live_server, "admin2")
    page.goto(f"{live_server}/entries")
    panel = page.locator(".empty-state").first
    expect(panel).to_be_visible()
    cta = panel.locator("a[href='/entries/new']")
    expect(cta).to_be_visible()
    panel_box = panel.bounding_box()
    cta_box = cta.bounding_box()
    assert panel_box and cta_box
    assert panel_box["y"] <= cta_box["y"] <= panel_box["y"] + panel_box["height"]
    sign_out(page)
    assert console_errors == []


def test_audit_filter_actions_sit_left_aligned_on_toolbar_row(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/audit")
    metrics = page.evaluate(
        """() => {
          const first = document.querySelector("#a-type").getBoundingClientRect();
          const firstCol = document.querySelector("#a-type").parentElement.getBoundingClientRect();
          const actions = document.querySelector(".audit-actions").getBoundingClientRect();
          const button = document.querySelector(".audit-actions .btn").getBoundingClientRect();
          return {
            firstLeft: first.left,
            firstColLeft: firstCol.left,
            actionsLeft: actions.left,
            buttonLeft: button.left,
          };
        }"""
    )
    assert abs(metrics["buttonLeft"] - metrics["firstLeft"]) <= 1, metrics
    assert abs(metrics["actionsLeft"] - metrics["firstColLeft"]) <= 1, metrics
    sign_out(page)
    assert console_errors == []

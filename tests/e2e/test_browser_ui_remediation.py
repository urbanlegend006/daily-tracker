# ruff: noqa: F401, F811
"""Browser regressions for the UI/UX remediation batch."""

from __future__ import annotations

import re

from tests.e2e.browser_support import (
    Page,
    _record_coverage,
    _record_fields,
    _write_coverage_ledger,
    console_errors,
    expect,
    live_database,
    live_server,
    login,
    playwright_api,
    sign_out,
    use_actor,
)


def test_notification_badge_poll_targets_itself_and_dropdown_stays_usable(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    login(page, live_server, "john")
    span = page.locator('#notification-bell-btn [hx-get="/notifications/badge"]')
    expect(span).to_have_attribute("hx-target", "this")
    page.click("#notification-bell-btn")
    dropdown = page.locator("#notifications-dropdown-body")
    expect(dropdown).to_be_visible()
    # Simulate the periodic badge request and verify the dropdown content survives.
    page.evaluate(
        """() => {
          const url = '/notifications/badge';
          const span = document.querySelector('#notification-bell-btn [hx-get="' + url + '"]');
          window.htmx.ajax('GET', url, {source: span, target: span, swap: 'innerHTML'});
        }"""
    )
    page.wait_for_timeout(300)
    expect(dropdown).to_be_visible()
    expect(page.locator("#nav-bell-badge")).to_have_count(1)
    sign_out(page)
    assert console_errors == []


def test_role_gated_team_leave_and_capacity_links(page: Page, live_server: str) -> None:
    use_actor(page, live_server, "validation-lead")
    page.goto(f"{live_server}/")
    expect(page.locator("#sidebar a[href='/leaves/team']")).to_have_count(0)
    page.goto(f"{live_server}/capacity/forecast")
    expect(page.get_by_role("link", name="Current capacity")).to_have_count(0)
    sign_out(page)

    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/")
    expect(page.locator("#sidebar a[href='/leaves/team']")).to_be_visible()
    page.goto(f"{live_server}/capacity/forecast")
    expect(page.get_by_role("link", name="Current capacity")).to_be_visible()
    sign_out(page)


def test_entry_totals_pane_stays_visible_and_scrolls_inside_sticky_panel(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-30")
    expect(page.locator("#totals-panel")).to_contain_text("Available capacity")
    panel = page.locator(".summary-card")
    styles = panel.evaluate(
        """(el) => {
          const style = getComputedStyle(el);
          return {overflowY: style.overflowY, maxHeight: style.maxHeight};
        }"""
    )
    assert styles["overflowY"] == "auto", styles
    assert styles["maxHeight"] != "none", styles

    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("Totals persistence check")
    row.locator('[data-field="hours"]').fill("8")
    row.locator(".add-metric").click()
    group = row.locator(".metric-group").first
    group.locator('[data-field="testing_category_id"]').select_option(index=1)
    group.locator('[data-field="executed"]').fill("4")
    group.locator('[data-field="passed"]').fill("5")
    expect(page.locator("#totals-panel")).to_contain_text("Must be fixed before submission")
    expect(page.locator('#totals-panel [data-total="project"]')).to_be_visible()
    expect(page.locator("#totals-panel .summary-list dd").first).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_sidebar_fits_on_900px_viewport_and_charts_use_readable_labels(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 900})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    fit = page.evaluate(
        """() => {
          const nav = document.querySelector('.sidebar-nav');
          const account = document.querySelector('#sidebar-account').getBoundingClientRect();
          const navRect = nav.getBoundingClientRect();
          const links = [...nav.querySelectorAll('a')].map((link) => link.getBoundingClientRect());
          const hidden = links.filter((rect) => (
            rect.bottom > navRect.bottom + 1 || rect.top < navRect.top - 1
          )).length;
          return {
            scrollHeight: nav.scrollHeight,
            clientHeight: nav.clientHeight,
            hidden,
            accountTop: account.top,
            navBottom: navRect.bottom,
          };
        }"""
    )
    assert fit["scrollHeight"] <= fit["clientHeight"] + 1, fit
    assert fit["hidden"] == 0, fit
    expect(page.locator("#sidebar a[href='/audit']")).to_be_visible()
    expect(page.locator("#sidebar-account")).to_be_visible()
    sign_out(page)

    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/?work_date=2026-11-16", wait_until="load")
    page.locator("#team-more-analytics > summary").click()
    chart = page.locator("#chart-allocation")
    expect(chart).to_be_visible()
    option = page.evaluate(
        "() => window.echarts.getInstanceByDom("
        "document.getElementById('chart-allocation')).getOption()"
    )
    x_axis = option["xAxis"][0] if isinstance(option["xAxis"], list) else option["xAxis"]
    assert x_axis["axisLabel"]["interval"] == 0
    assert len(option["color"]) >= 8
    sign_out(page)
    assert console_errors == []


def test_chart_fallback_when_vendor_script_fails(
    browser: playwright_api.Browser, live_server: str
) -> None:
    context = browser.new_context()
    try:
        page = context.new_page()
        page.route("**/echarts.min.js*", lambda route: route.abort())
        login(page, live_server, "manager")
        page.goto(f"{live_server}/?work_date=2026-11-16", wait_until="load")
        expect(page.locator(".chart").first).to_contain_text("Chart unavailable")
    finally:
        context.close()

# ruff: noqa: F401, F811
"""Browser E2E tests for the 7 feature updates."""

import re
import sqlite3

from tests.e2e.browser_support import (
    Page,
    expect,
    live_database,
    live_server,
    use_actor,
)


def test_browser_entry_form_has_manual_automated_toggle_without_mixed(
    page: Page, live_server: str
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new")
    page.locator(".metric-details summary").first.click()
    page.locator(".add-metric").first.click()
    toggle = page.locator(".execution-type-toggle").first
    expect(toggle).to_be_visible()
    expect(toggle).to_contain_text("Manual")
    expect(toggle).to_contain_text("Automated")
    expect(toggle).not_to_contain_text("Mixed")
    # Helper hint explains separating manual and automated metrics.
    expect(page.get_by_text("Log manual and automated tests in separate")).to_be_visible()


def test_browser_dashboard_and_project_charts_have_info_tooltips(
    page: Page, live_server: str
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/")
    # Admin lands on Team & Portfolio tab by default when no personal entry exists.
    headers = page.locator("#tab-team-portfolio .chart-header")
    assert headers.count() >= 4
    expect(headers.first.locator(".metric-help")).to_be_visible()

    page.goto(f"{live_server}/projects/progress?project_id=1")
    expect(page.locator("#c-effort")).to_be_visible()
    expect(
        page.get_by_role("heading", name="Estimated vs. actual effort & daily burn")
    ).to_be_visible()
    expect(
        page.get_by_role("heading", name="Test authoring & automation pipeline")
    ).to_be_visible()
    expect(page.locator(".chart-header .metric-help").first).to_be_visible()
    page.locator(".chart-header .metric-help").first.hover()


def test_browser_entry_search_by_entry_code_and_detail_accordions(
    page: Page, live_server: str, live_database: str
) -> None:
    with sqlite3.connect(live_database) as conn:
        entry_id, entry_code = conn.execute(
            "SELECT id, entry_code FROM daily_entries ORDER BY id LIMIT 1"
        ).fetchone()
    assert re.fullmatch(r"DE-\d{6}", entry_code)

    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/search/activity?q={entry_code}")
    expect(page.locator("#results")).to_contain_text(entry_code)

    page.goto(f"{live_server}/entries/{entry_id}")
    expect(page.get_by_test_id("entry-code")).to_have_text(entry_code)
    expect(page.get_by_test_id("all-projects-totals")).to_be_visible()
    groups = page.locator("details.project-work-group")
    assert groups.count() >= 1
    if groups.count() > 1:
        for idx in range(groups.count()):
            assert groups.nth(idx).get_attribute("open") is None
        page.get_by_role("button", name="Expand all").click()
        assert groups.first.get_attribute("open") is not None
        page.get_by_role("button", name="Collapse all").click()
        assert groups.first.get_attribute("open") is None

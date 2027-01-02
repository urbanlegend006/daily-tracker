# ruff: noqa: F401, F811
"""Browser E2E coverage for UI workflows, accessibility states and responsive layouts."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from tests.e2e.browser_support import (
    Page,
    console_errors,
    expect,
    live_database,
    live_server,
    sign_out,
    use_actor,
)


def _assert_team_queue_order(page: Page) -> None:
    assert page.evaluate(
        """() => {
          const ids = ['team-queues-heading', 'team-pending', 'team-at-risk',
            'team-blockers', 'team-capacity'];
          const nodes = ids.map((id) => document.getElementById(id));
          const charts = document.getElementById('team-charts');
          if (nodes.some((node) => !node) || !charts) return false;
          for (let index = 0; index < nodes.length - 1; index += 1) {
            if (!(nodes[index].compareDocumentPosition(nodes[index + 1])
              & Node.DOCUMENT_POSITION_FOLLOWING)) return false;
          }
          return Boolean(nodes[nodes.length - 1].compareDocumentPosition(charts)
            & Node.DOCUMENT_POSITION_FOLLOWING);
        }"""
    )


CONTRAST_JS = """
([a, b]) => {
  const parse = (value) => {
    const match = value.match(/rgba?\\(([^)]+)\\)/);
    if (!match) return null;
    const parts = match[1].split(',').map(Number);
    return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
  };
  const channel = (v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  };
  const lum = (c) => 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b);
  const fg = parse(a), bg = parse(b);
  if (!fg || !bg) return 0;
  const l1 = lum(fg), l2 = lum(bg);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}
"""


def test_browser_disclosure_persistence_and_system_theme_live(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/?team_period=7", wait_until="load")
    page.locator("#team-at-risk summary").click()
    expect(page.locator("#team-at-risk")).not_to_have_attribute("open", "")
    page.reload(wait_until="load")
    expect(page.locator("#team-at-risk")).not_to_have_attribute("open", "")
    page.locator("#team-submission summary").click()
    page.reload(wait_until="load")
    expect(page.locator("#team-submission")).to_have_attribute("open", "")

    page.evaluate("() => localStorage.setItem('dt-theme', 'system')")
    page.emulate_media(color_scheme="dark")
    page.goto(f"{live_server}/?work_date=2026-11-16", wait_until="load")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    toggle = page.locator("#theme-toggle")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.locator("#team-more-analytics > summary").click()
    expect(page.locator("#chart-tests svg")).to_have_count(1)
    dark_color = page.evaluate(
        "() => window.echarts.getInstanceByDom(document.getElementById('chart-tests'))"
        ".getOption().color[0]"
    )
    assert dark_color == "#6397FF"
    page.emulate_media(color_scheme="light")
    expect(page.locator("html")).to_have_attribute("data-theme", "light")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    light_color = page.evaluate(
        "() => window.echarts.getInstanceByDom(document.getElementById('chart-tests'))"
        ".getOption().color[0]"
    )
    assert light_color == "#0000C9"
    page.evaluate("() => localStorage.removeItem('dt-theme')")
    sign_out(page)
    assert console_errors == []


def test_browser_dashboard_period_toggle_more_analytics_and_htmx_select_all(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/", wait_until="load")
    expect(page.locator("#p-start")).to_be_hidden()
    page.select_option("#p-period", "custom")
    expect(page.locator("#p-start")).to_be_visible()
    expect(page.locator("#p-end")).to_be_visible()
    page.fill("#p-start", "2026-11-01")
    page.fill("#p-end", "2026-11-30")
    page.click("button:has-text('Update my dashboard')")
    page.wait_for_url(re.compile(r"personal_period=custom"))
    assert "personal_start_date=2026-11-01" in page.url
    assert "personal_end_date=2026-11-30" in page.url
    page.locator("#personal-more-analytics > summary").click()
    expect(page.locator("#personal-allocation")).to_be_visible()
    expect(
        page.locator("#personal-allocation svg, #personal-allocation.empty-state")
    ).to_have_count(1)
    sign_out(page)

    use_actor(page, live_server, "admin1")
    page.goto(
        f"{live_server}/?team_period=custom&start_date=2026-11-01&end_date=2026-11-30",
        wait_until="load",
    )
    expect(page.locator("#d-start")).to_be_visible()
    _assert_team_queue_order(page)
    if page.locator("#team-pending").count() and not page.locator("#team-pending").evaluate(
        "el => el.open"
    ):
        page.locator("#team-pending > summary").click()
    submit = page.locator("#team-dashboard [data-select-all-submit]")
    if submit.count():
        expect(submit).to_be_disabled()
        master = page.locator("#bulk-review-select-all")
        master.check()
        expect(submit).to_be_enabled()
        expect(page.locator("[data-select-all-count]")).to_contain_text("selected")
    # HTMX filter refresh re-initialises select-all state from zero and keeps queue order.
    page.select_option("#d-user", label="John")
    page.click("button:has-text('Apply filters')")
    page.wait_for_load_state("networkidle")
    expect(page.locator("#team-dashboard")).to_be_visible()
    refreshed_submit = page.locator("#team-dashboard [data-select-all-submit]")
    if refreshed_submit.count():
        expect(refreshed_submit).to_be_disabled()
        expect(page.locator("[data-select-all-count]")).to_contain_text("submitted")
    _assert_team_queue_order(page)
    expect(page.locator("#team-at-risk")).to_have_attribute("open", "")

    # Exact date is usable without first supplying work_date and submits correctly.
    page.goto(f"{live_server}/?team_tab=1&team_period=7", wait_until="load")
    page.select_option("#d-period", "exact")
    expect(page.locator("#d-work_date")).to_be_visible()
    page.fill("#d-work_date", "2026-11-16")
    page.click("button:has-text('Apply filters')")
    page.wait_for_load_state("networkidle")
    assert "work_date=2026-11-16" in page.url and "team_period=exact" in page.url
    expect(page.locator("#d-work_date")).to_have_value("2026-11-16")

    # Invalid custom-range values remain visible and enabled for correction.
    page.goto(
        f"{live_server}/?personal_period=custom&personal_start_date=2026-11-30"
        "&personal_end_date=2026-11-01",
        wait_until="load",
    )
    expect(page.locator("#p-start")).to_be_visible()
    expect(page.locator("#p-start")).to_have_value("2026-11-30")
    expect(page.locator("#p-end")).to_have_value("2026-11-01")
    expect(page.locator("#p-start")).to_be_enabled()
    sign_out(page)
    assert console_errors == []


def test_browser_entry_ledger_ruler_and_saved_work_confirm_modal(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-27", wait_until="load")
    expect(page.locator("#add-work")).to_have_class(re.compile(r"btn-outline-secondary"))
    page.click("#add-work")
    row = page.locator(".work-row").first
    project_select = row.locator("select[data-field='project_id']")
    project_select.select_option(index=1)
    selected_label = project_select.locator("option:checked").inner_text()
    project_code = selected_label.split(" — ")[0]
    row.locator("select[data-field='activity_type_id']").select_option(index=1)
    row.locator("[data-field='title']").fill("Ledger summary test")
    row.locator("[data-field='hours']").fill("2")
    row.locator("[data-field='status']").select_option("completed")
    row.locator("[data-field='has_blocker']").check()
    row.locator("[data-field='blocker_title']").fill("Blocked on test environment")
    summary = row.locator(".work-row-summary")
    expect(summary.locator(".work-row-code")).to_have_text(project_code)
    expect(summary.locator(".work-row-title")).to_have_text("Ledger summary test")
    expect(summary.locator(".work-row-hours")).to_have_text("2 h")
    expect(summary.locator(".work-row-status")).to_have_text("Completed")
    expect(summary.locator(".ledger-marker")).to_have_text(["Blocker"])
    expect(page.locator(".capacity-ruler-ticks span")).to_have_count(5)
    expect(page.locator(".capacity-ruler-ticks")).to_contain_text("8 h")

    row.locator("[data-field='has_blocker']").uncheck()
    # Save the row as a draft, then reopen it: removing saved work uses the styled confirm modal.
    page.click("button[name='intent'][value='draft']")
    page.wait_for_load_state("networkidle")
    page.wait_for_url(re.compile(r"/entries/\d+$"))
    page.goto(f"{page.url.split('?')[0]}/edit", wait_until="load")
    saved_row = page.locator(".work-row").first
    expect(saved_row).to_be_visible()
    initial_rows = page.locator(".work-row").count()
    saved_row.locator(".remove-work").click()
    expect(page.locator("#dt-confirm-modal")).to_be_visible()
    expect(page.locator("#dt-confirm-message")).to_contain_text("Remove this saved project work")
    page.locator("#dt-confirm-modal button[data-bs-dismiss='modal']").first.click()
    expect(page.locator("#dt-confirm-modal")).to_be_hidden()
    expect(page.locator(".work-row")).to_have_count(initial_rows)
    saved_row.locator(".remove-work").click()
    page.locator("#dt-confirm-accept").click()
    expect(page.locator(".work-row")).to_have_count(initial_rows - 1)
    sign_out(page)
    assert console_errors == []


def test_browser_dark_primary_outline_and_segmented_contrast(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-10-02", wait_until="load")
    page.evaluate("() => localStorage.setItem('dt-theme', 'dark')")
    page.reload(wait_until="load")
    button = page.locator("button.btn-outline-primary", has_text="Save draft")
    button.hover()
    colors = button.evaluate(
        "el => { const s = getComputedStyle(el); return [s.color, s.backgroundColor]; }"
    )
    ratio = page.evaluate(CONTRAST_JS, colors)
    assert ratio >= 4.5, (colors, ratio)

    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator(".metric-details summary").click()
    row.locator(".add-metric").click()
    metric = row.locator(".metric-group").first
    automated = metric.locator("label.btn[for^='exec-type-'][for$='-automated']")
    automated.click()
    seg = automated.evaluate(
        "el => { const s = getComputedStyle(el); return [s.color, s.backgroundColor]; }"
    )
    seg_ratio = page.evaluate(CONTRAST_JS, seg)
    assert seg_ratio >= 4.5, (seg, seg_ratio)
    page.evaluate("() => localStorage.removeItem('dt-theme')")
    sign_out(page)
    assert console_errors == []


def test_browser_effort_tooltip_pill_and_accessible_table(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as conn:
        row = conn.execute(
            "SELECT id FROM projects WHERE planned_effort_min > 0 ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None:
            project_id = conn.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()[0]
            conn.execute(
                "UPDATE projects SET planned_effort_min = 4800 WHERE id = ?", (project_id,)
            )
            conn.commit()
        else:
            project_id = row[0]
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/projects/progress?project_id={project_id}", wait_until="load")
    figure = page.locator("#c-effort").locator("xpath=ancestor::figure")
    figure.locator("details summary").click()
    table = figure.locator("table")
    header_text = (table.locator("thead").text_content() or "").lower()
    for header in (
        "daily hours (h)",
        "engineer breakdown",
        "cumulative actual (h)",
        "effort status",
    ):
        assert header in header_text
    region = figure.locator(".table-responsive")
    expect(region).to_have_attribute("tabindex", "0")
    expect(region).to_have_attribute("role", "region")

    spec = json.loads(page.locator("#c-effort-data").text_content())
    candidates = [
        i
        for i, (actual, est) in enumerate(
            zip(spec["actual_cumulative"], spec["estimated_cumulative"], strict=True)
        )
        if actual is not None and est is not None and est > 0
    ]
    assert candidates
    for theme in ("light", "dark"):
        page.evaluate("theme => localStorage.setItem('dt-theme', theme)", theme)
        page.reload(wait_until="load")
        page.wait_for_timeout(300)
        found = False
        for index in candidates[-8:]:
            page.evaluate(
                """index => {
                  const inst = window.echarts.getInstanceByDom(document.getElementById('c-effort'));
                  inst.dispatchAction({type: 'showTip', seriesIndex: 1, dataIndex: index});
                }""",
                index,
            )
            page.wait_for_timeout(80)
            pill = page.locator(".dt-chart-tip-pill").first
            if pill.count() and pill.is_visible():
                classes = pill.get_attribute("class") or ""
                assert "tone-" in classes
                assert "style=" not in (pill.get_attribute("outerHTML") or "")
                colors = pill.evaluate(
                    "el => { const s = getComputedStyle(el); return [s.color, s.backgroundColor]; }"
                )
                ratio = page.evaluate(CONTRAST_JS, colors)
                assert ratio >= 4.5, (theme, classes, colors, ratio)
                found = True
                break
        assert found, f"no effort tooltip pill rendered in {theme} theme"
    page.evaluate("() => localStorage.removeItem('dt-theme')")
    sign_out(page)
    assert console_errors == []


def test_browser_project_picker_sections_and_search_workspace_and_raid(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    with sqlite3.connect(live_database) as conn:
        code = conn.execute("SELECT code FROM projects ORDER BY id LIMIT 1").fetchone()[0]
    page.goto(f"{live_server}/projects/progress?q={code}", wait_until="load")
    expect(page.locator("[data-picker-project], [data-picker-summary]").first).to_be_visible()
    expect(page.locator(".search-ribbon")).to_be_visible()
    expect(page.locator("a:has-text('Open dashboard')")).to_have_count(0)
    page.locator("[data-picker-project] th a").first.click()
    page.wait_for_load_state("networkidle")
    expect(page.locator(".chart-jump a")).to_have_count(3)
    expect(page.locator("#c-effort")).to_be_visible()
    expect(page.locator("#c-health")).to_be_hidden()
    page.locator("#project-more-governance-charts > summary").click()
    expect(page.locator("#c-health")).to_be_visible()
    expect(page.locator("#c-health svg, #c-health.empty-state")).to_have_count(1)
    page.locator(".chart-jump a[href='#test-quality']").click()
    expect(page.locator("#test-quality")).to_be_in_viewport()
    expect(page.locator("#test-quality")).to_be_focused()
    sign_out(page)

    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/search/activity?work_date=2026-11-16", wait_until="load")
    first_row = page.locator("[data-entry-id]").first
    expect(first_row).to_be_visible()
    expect(page.locator(".filter-chip").first).to_be_visible()
    first_row.locator("a:has-text('Inspect')").click()
    page.wait_for_load_state("networkidle")
    expect(page.locator("#inspector-heading")).to_be_focused()
    expect(page.locator(".search-results-table tr.is-selected")).to_have_count(1)
    expect(page.locator("a[aria-current='true']")).to_contain_text("Inspect")
    metric_regions = page.locator(
        ".search-inspector [role='region'][aria-label^='Test metrics for']"
    )
    if metric_regions.count():
        expect(metric_regions.first).to_have_attribute("tabindex", "0")
        expect(metric_regions.first).to_have_attribute("role", "region")
        metric_regions.first.focus()
        assert page.evaluate("() => document.activeElement.getAttribute('aria-label')").startswith(
            "Test metrics for"
        )
    page.locator("a[aria-label='Close entry inspection']").click()
    page.wait_for_load_state("networkidle")
    expect(page.locator(".search-inspector-empty")).to_be_visible()
    chip = page.locator(".filter-chip").first
    chip.click()
    page.wait_for_load_state("networkidle")
    assert "work_date=" not in page.url

    with sqlite3.connect(live_database) as conn:
        project_id = conn.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()[0]
        owner_id = conn.execute("SELECT id FROM users WHERE username = 'manager'").fetchone()[0]
        conn.execute(
            "INSERT INTO risks (project_id, title, category, probability, impact, risk_score, "
            "severity, status, identified_date, owner_id, created_by_id, version, created_at, "
            "updated_at) VALUES (?, 'Unique 5x4 browser risk', 'technical', 5, 4, 20, "
            "'critical', 'open', '2026-11-01', ?, ?, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (project_id, owner_id, owner_id),
        )
        conn.commit()
    page.goto(f"{live_server}/raid?tab=risks", wait_until="load")
    matrix_link = page.locator(".raid-matrix-link").first
    expect(matrix_link).to_be_visible()
    matrix_link.click()
    page.wait_for_load_state("networkidle")
    assert "probability=" in page.url and "impact=" in page.url
    expect(page.locator(".is-selected-matrix-cell .raid-matrix-link")).to_have_attribute(
        "aria-current", "true"
    )
    expect(page.locator(".filter-chip", has_text="Probability")).to_be_visible()
    page.locator(".filter-chip", has_text="Probability").click()
    page.wait_for_load_state("networkidle")
    assert "probability=" not in page.url
    sign_out(page)
    assert console_errors == []


def test_browser_project_picker_search_submits_without_selecting_project(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    with sqlite3.connect(live_database) as conn:
        code = conn.execute("SELECT code FROM projects ORDER BY id LIMIT 1").fetchone()[0]
    page.goto(f"{live_server}/projects/progress", wait_until="load")
    expect(page.locator("#pp-q")).to_be_visible()
    page.fill("#pp-q", code)
    page.click("button:has-text('Show')")
    page.wait_for_url(re.compile(r"q="))
    assert f"q={code}" in page.url
    expect(page.locator("[data-picker-project]")).to_have_count(1)
    expect(page.locator("[data-picker-project]")).to_contain_text(code)
    expect(page.locator("#pp-project")).to_have_value("")
    sign_out(page)
    assert console_errors == []


def _free_work_date(live_database: Path, username: str) -> str:
    with sqlite3.connect(live_database) as conn:
        user_id = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]
        candidate = date(2026, 12, 1)
        while conn.execute(
            "SELECT 1 FROM daily_entries WHERE user_id = ? AND work_date = ?",
            (user_id, candidate.isoformat()),
        ).fetchone():
            candidate += timedelta(days=1)
    return candidate.isoformat()


def test_browser_saved_work_removal_opens_modal_on_incomplete_draft(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    work_date = _free_work_date(live_database, "john")
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date={work_date}", wait_until="load")
    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator("select[data-field='project_id']").select_option(index=1)
    row.locator("select[data-field='activity_type_id']").select_option(index=1)
    row.locator("[data-field='title']").fill("Incomplete removal draft")
    row.locator("[data-field='hours']").fill("2")
    row.locator("[data-field='status']").select_option("completed")
    page.click("button[name='intent'][value='draft']")
    page.wait_for_load_state("networkidle")
    page.wait_for_url(re.compile(r"/entries/\d+$"))
    page.goto(f"{page.url.split('?')[0]}/edit", wait_until="load")

    saved_row = page.locator(".work-row").first
    if saved_row.locator(".work-row-toggle").inner_text().strip() == "Edit":
        saved_row.locator(".work-row-toggle").click()
    saved_row.locator("[data-field='title']").fill("")
    saved_row.locator(".remove-work").click()
    expect(page.locator("#dt-confirm-modal")).to_be_visible()
    expect(page.locator("#dt-confirm-message")).to_contain_text("Remove this saved project work")
    page.locator("#dt-confirm-accept").click()
    expect(page.locator(".work-row")).to_have_count(0)
    sign_out(page)
    assert console_errors == []


def test_browser_entry_live_region_announces_only_structural_changes(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    work_date = _free_work_date(live_database, "john")
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date={work_date}", wait_until="load")
    assert page.locator("#work-list").get_attribute("aria-live") is None
    status = page.locator("#work-list-status")
    expect(status).to_have_attribute("aria-live", "polite")
    expect(status).to_have_text("")
    row = page.locator(".work-row").first
    row.locator("select[data-field='project_id']").select_option(index=1)
    row.locator("select[data-field='activity_type_id']").select_option(index=1)
    row.locator("[data-field='title']").fill("First row title")
    expect(status).to_have_text("")
    page.click("#add-work")
    expect(status).to_have_text("Project work 2 added")
    second = page.locator(".work-row").nth(1)
    second.locator("[data-field='title']").fill("Editing should stay quiet")
    expect(status).to_have_text("Project work 2 added")
    second.locator(".remove-work").click()
    expect(status).to_have_text("Project work 2 removed")
    expect(page.locator(".work-row")).to_have_count(1)
    sign_out(page)
    assert console_errors == []


def test_browser_getting_started_empty_state_and_sidebar_labels(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/", wait_until="load")
    expect(page.locator("#first-steps")).to_be_visible()
    expect(page.locator("#first-steps")).to_contain_text(
        "Daily Tracker is where you record your workday and track team capacity."
    )
    assert page.evaluate(
        "() => {"
        " const card = document.querySelector('#first-steps');"
        " const analytics = document.querySelector('#personal-analytics-heading');"
        " return Boolean(card.compareDocumentPosition(analytics)"
        "   & Node.DOCUMENT_POSITION_FOLLOWING);"
        "}"
    )
    nav = page.locator("#sidebar")
    expect(nav).to_contain_text("Daily entries")
    expect(nav).not_to_contain_text("My Daily Activity")
    expect(nav).to_contain_text("Risks and Actions")
    expect(page.locator("#needs-attention-heading")).to_be_visible()
    expect(page.locator(".needs-attention-footer")).to_contain_text("Risks and Actions")

    page.goto(
        f"{live_server}/?personal_period=custom&personal_start_date=2020-01-01"
        "&personal_end_date=2020-01-02",
        wait_until="load",
    )
    empty = page.locator("[data-empty-analytics]")
    expect(empty).to_be_visible()
    expect(empty.locator('a:has-text("Start today\'s entry")')).to_be_visible()
    empty.locator('a:has-text("Start today\'s entry")').click()
    page.wait_for_load_state("networkidle")
    assert re.search(r"/entries/(new|\d+)", page.url)
    sign_out(page)
    assert console_errors == []


def test_browser_login_focused_access_layout(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{live_server}/login", wait_until="load")
    expect(page.locator(".auth-hero")).to_have_count(0)
    expect(page.locator(".auth-backdrop")).to_have_count(0)
    card = page.locator(".auth-shell-login .auth-card")
    expect(card).to_be_visible()
    box = card.bounding_box()
    assert box is not None and 440 <= box["width"] <= 461, box
    assert abs((box["x"] + box["width"] / 2) - 720) <= 2, box
    expect(page.locator(".auth-shell-login .text-eyebrow")).to_have_text("Workspace access")
    expect(page.locator("h1")).to_have_text("Sign in")
    expect(page.locator("a[href='/forgot-password']")).to_be_visible()
    expect(page.locator(".auth-login-footer")).to_contain_text("New to Daily Tracker?")
    expect(page.locator(".auth-login-footer a[href='/register']")).to_be_visible()
    expect(page.locator("#f-email")).to_have_attribute("autocapitalize", "none")
    expect(page.locator("#f-email")).to_have_attribute("spellcheck", "false")
    page.fill("#f-password", "secret-value")
    toggle = page.locator("[data-password-toggle]")
    toggle.click()
    expect(page.locator("#f-password")).to_have_attribute("type", "text")
    expect(page.locator("#f-password")).to_have_value("secret-value")
    assert console_errors == []

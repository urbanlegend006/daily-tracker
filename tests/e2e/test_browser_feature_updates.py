# ruff: noqa: F401, F811
"""Browser E2E tests for the 7 feature updates."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta

from tests.e2e.browser_support import (
    Page,
    console_errors,
    expect,
    live_database,
    live_server,
    sign_out,
    use_actor,
)


def _free_work_date(database: str, username: str = "john") -> str:
    with sqlite3.connect(database) as conn:
        user_id = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]
        existing = {
            row[0]
            for row in conn.execute(
                "SELECT work_date FROM daily_entries WHERE user_id = ?", (user_id,)
            )
        }
    day = date.today() - timedelta(days=35)
    while day.isoformat() in existing or day.weekday() >= 5:
        day -= timedelta(days=1)
    return day.isoformat()


def _entry_row(database: str, username: str, work_date: str) -> tuple[int, int]:
    with sqlite3.connect(database) as conn:
        row = conn.execute(
            """
            SELECT d.id, u.id
            FROM daily_entries d JOIN users u ON u.id = d.user_id
            WHERE u.username = ? AND d.work_date = ? AND d.archived_at IS NULL
            ORDER BY d.id DESC LIMIT 1
            """,
            (username, work_date),
        ).fetchone()
    assert row is not None
    return int(row[0]), int(row[1])


def test_browser_entry_form_toggle_validation_and_project_groups(
    page: Page, live_server: str, live_database: str, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as conn:
        assignment = conn.execute(
            """
            SELECT pa.id, pa.is_active, p.id
            FROM project_assignments pa
            JOIN projects p ON p.id = pa.project_id
            JOIN users u ON u.id = pa.user_id
            WHERE u.username = 'john' AND p.code = 'P2'
            ORDER BY pa.id LIMIT 1
            """
        ).fetchone()
        assert assignment is not None
        assignment_id, old_active, p2_id = assignment
        conn.execute("UPDATE project_assignments SET is_active = 0 WHERE id = ?", (assignment_id,))
        conn.commit()
    try:
        use_actor(page, live_server, "john")
        work_date = _free_work_date(live_database)
        page.goto(f"{live_server}/entries/new?work_date={work_date}")
        options = page.evaluate(
            "() => JSON.parse(document.getElementById('entry-options').textContent)"
        )
        assigned = [project for project in options["projects"] if project["assigned"]]
        other = [project for project in options["projects"] if not project["assigned"]]
        assert assigned and other

        page.click("#add-work")
        row = page.locator(".work-row").first
        project_select = row.locator('[data-field="project_id"]')
        expect(project_select.locator("optgroup[label='My assigned projects']")).to_have_count(1)
        expect(project_select.locator("optgroup[label='Other active projects']")).to_have_count(1)
        project_select.select_option(label=assigned[0]["label"])
        row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
        row.locator('[data-field="title"]').fill("Execution type toggle check")
        row.locator('[data-field="hours"]').fill("2")
        row.locator(".add-metric").click()
        toggle = row.locator(".execution-type-toggle").first
        expect(toggle).to_be_visible()
        expect(toggle).to_contain_text("Manual")
        expect(toggle).to_contain_text("Automated")
        expect(toggle).not_to_contain_text("Mixed")
        expect(row.get_by_text("Use a separate test-metric group for manual")).to_be_visible()
        group = row.locator(".metric-group").first
        group.locator('[data-field="testing_category_id"]').select_option(index=1)
        execution_input = group.locator('[data-field="execution_type"]')
        expect(execution_input).to_have_value("manual")
        group.locator(".execution-type-toggle label", has_text="Automated").click()
        expect(execution_input).to_have_value("automated")
        page.click("button[value='draft']")
        expect(page.locator(".alert-success")).to_contain_text("Draft saved")

        with sqlite3.connect(live_database) as conn:
            saved = conn.execute(
                """
                SELECT m.execution_type
                FROM test_metric_entries m
                JOIN project_work_entries w ON w.id = m.work_entry_id
                JOIN daily_entries d ON d.id = w.daily_entry_id
                JOIN users u ON u.id = d.user_id
                WHERE u.username = 'john' AND d.work_date = ?
                ORDER BY m.id DESC LIMIT 1
                """,
                (work_date,),
            ).fetchone()
        assert saved == ("automated",)

        # Client validation explains what to fix using plain field prompts and counts.
        page.goto(f"{live_server}/entries/new?work_date={_free_work_date(live_database)}")
        page.fill("#f-standard_capacity_hours", "")
        page.click("#add-work")
        row = page.locator(".work-row").first
        row.locator('[data-field="project_id"]').select_option(label=assigned[0]["label"])
        page.click("button[value='submit']")
        errors = page.locator("#client-errors")
        expect(errors).to_contain_text("Enter available capacity in hours.")
        expect(errors).to_contain_text("Project work 1: choose an activity type.")
        expect(errors).to_contain_text("Project work 1: enter an activity title.")

        row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
        row.locator('[data-field="title"]').fill("Validation copy check")
        row.locator('[data-field="hours"]').fill("2")
        row.locator(".add-metric").click()
        group = row.locator(".metric-group").first
        group.locator('[data-field="testing_category_id"]').select_option(index=1)
        group.locator('[data-field="executed"]').fill("4")
        group.locator('[data-field="passed"]').fill("5")
        page.click("button[value='submit']")
        expect(errors).to_contain_text(
            "Project work 1, test-metric group 1: Passed (5) cannot exceed executed (4)."
        )
    finally:
        with sqlite3.connect(live_database) as conn:
            conn.execute(
                "UPDATE project_assignments SET is_active = ? WHERE id = ?",
                (old_active, assignment_id),
            )
            conn.commit()
    sign_out(page)
    assert console_errors == []


def test_browser_dashboard_and_project_charts_tooltips_and_responsive(
    page: Page, live_server: str, live_database: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/?work_date=2026-11-16")
    headers = page.locator("#tab-team-portfolio .chart-header")
    assert headers.count() >= 4
    help_button = headers.first.locator(".metric-help")
    expect(help_button).to_be_visible()
    help_button.click()
    expect(help_button).to_have_attribute("aria-expanded", "true")
    expect(help_button).to_have_class(re.compile(r"tooltip-open"))
    style = help_button.evaluate("el => getComputedStyle(el, '::after').display")
    assert style == "block"
    page.keyboard.press("Escape")
    expect(help_button).to_have_attribute("aria-expanded", "false")

    confined = page.evaluate(
        """() => {
          const inst = window.echarts.getInstanceByDom(document.getElementById('chart-tests'));
          const option = inst.getOption();
          return option.tooltip[0].confine;
        }"""
    )
    assert confined is True

    page.evaluate(
        """() => {
          const node = document.getElementById('chart-effort-trend');
          window.echarts.getInstanceByDom(node).dispatchAction({
            type: 'showTip', seriesIndex: 0, dataIndex: 0
          });
        }"""
    )
    expect(page.locator(".dt-chart-tip").first).to_contain_text("Project work")
    expect(page.locator(".dt-chart-tip").first).to_contain_text("h")

    with sqlite3.connect(live_database) as conn:
        project_id = conn.execute("SELECT id FROM projects WHERE code = 'P1'").fetchone()[0]
    page.goto(f"{live_server}/projects/progress?project_id={project_id}")
    expect(page.locator("#c-effort")).to_be_visible()
    expect(
        page.get_by_role("heading", name="Estimated vs. actual effort & daily burn")
    ).to_be_visible()
    expect(page.get_by_role("heading", name="Test authoring & automation pipeline")).to_be_visible()
    effort_spec = json.loads(page.locator("#c-effort-data").text_content())
    effort_option = page.evaluate(
        "() => window.echarts.getInstanceByDom(document.getElementById('c-effort')).getOption()"
    )
    assert isinstance(effort_option["yAxis"], list) and len(effort_option["yAxis"]) == 2
    series_names = [series["name"] for series in effort_option["series"]]
    assert "Daily effort (all users)" in series_names
    assert "Estimated effort" in series_names
    assert f"+{effort_spec['amber_threshold_pct']:g}% Amber threshold" in series_names
    assert f"+{effort_spec['red_threshold_pct']:g}% Red threshold" in series_names
    if len(effort_spec["categories"]) > 35:
        assert len(effort_option["dataZoom"]) == 2

    page.evaluate(
        """() => {
          const inst = window.echarts.getInstanceByDom(document.getElementById('c-effort'));
          inst.dispatchAction({type: 'showTip', seriesIndex: 0, dataIndex: 0});
        }"""
    )
    tip = page.locator(".dt-chart-tip").last
    expect(tip).to_contain_text("Daily total")
    expect(tip).to_contain_text("Cumulative actual")

    page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    expect(page.locator("#c-effort")).to_be_visible()
    mobile_option = page.evaluate(
        "() => window.echarts.getInstanceByDom(document.getElementById('c-effort')).getOption()"
    )
    assert mobile_option["xAxis"][0]["axisLabel"]["rotate"] == 30
    width = page.locator("#c-effort").bounding_box()["width"]
    assert width <= 390
    help_button = (
        page.locator("#c-effort").locator("xpath=ancestor::section").locator(".metric-help").first
    )
    help_button.click()
    expect(help_button).to_have_attribute("aria-expanded", "true")
    sign_out(page)
    assert console_errors == []


def test_browser_entry_search_ids_and_project_groups(
    page: Page, live_server: str, live_database: str, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT d.id, d.entry_code
            FROM daily_entries d
            JOIN project_work_entries w ON w.daily_entry_id = d.id
            GROUP BY d.id
            ORDER BY d.id LIMIT 1
            """
        ).fetchone()
        assert row is not None
        entry_id, entry_code = int(row["id"]), row["entry_code"]
        works = conn.execute(
            "SELECT * FROM project_work_entries WHERE daily_entry_id = ? ORDER BY id",
            (entry_id,),
        ).fetchall()
        work_code = works[0]["work_code"]
        projects = {int(work["project_id"]) for work in works}
        inserted_code = None
        if len(projects) < 2:
            second_project = conn.execute(
                "SELECT id FROM projects WHERE status = 'active' AND id <> ? ORDER BY id LIMIT 1",
                (works[0]["project_id"],),
            ).fetchone()
            assert second_project is not None
            copied = dict(works[0])
            copied.pop("id")
            inserted_code = f"WT-TEST-{entry_id:06d}"
            copied["work_code"] = inserted_code
            copied["project_id"] = second_project["id"]
            copied["title"] = "Second project browser check"
            columns = ", ".join(copied)
            marks = ", ".join("?" for _ in copied)
            conn.execute(
                f"INSERT INTO project_work_entries ({columns}) VALUES ({marks})",
                tuple(copied.values()),
            )
            conn.commit()
    assert re.fullmatch(r"DE-\d{6}", entry_code)
    assert re.fullmatch(r"WT-\d{6}", work_code)

    try:
        use_actor(page, live_server, "admin1")
        page.goto(f"{live_server}/search/activity?q={entry_code}")
        expect(page.locator("#results")).to_contain_text(entry_code)
        page.goto(f"{live_server}/search/activity?q={work_code}")
        expect(page.locator("#results")).to_contain_text(entry_code)

        page.goto(f"{live_server}/entries/{entry_id}")
        expect(page.get_by_test_id("entry-code")).to_have_text(entry_code)
        expect(page.get_by_test_id("all-projects-totals")).to_be_visible()
        groups = page.locator("details.project-work-group")
        assert groups.count() >= 2
        for index in range(groups.count()):
            assert groups.nth(index).get_attribute("open") is None
        page.get_by_role("button", name="Expand all").click()
        for index in range(groups.count()):
            assert groups.nth(index).get_attribute("open") is not None
        page.get_by_role("button", name="Collapse all").click()
        for index in range(groups.count()):
            assert groups.nth(index).get_attribute("open") is None
        expect(page.get_by_role("button", name="Expand all")).to_be_visible()
    finally:
        if inserted_code:
            with sqlite3.connect(live_database) as conn:
                conn.execute(
                    "DELETE FROM project_work_entries WHERE work_code = ?",
                    (inserted_code,),
                )
                conn.commit()
    sign_out(page)
    assert console_errors == []


def test_browser_pending_review_tabs_and_select_all(
    page: Page, live_server: str, live_database: str, console_errors: list[str]
) -> None:
    inserted_id: int | None = None
    with sqlite3.connect(live_database) as conn:
        conn.row_factory = sqlite3.Row
        entries = [
            dict(row)
            for row in conn.execute(
                """
                SELECT id, status, work_date FROM daily_entries
                WHERE archived_at IS NULL AND status <> 'draft'
                ORDER BY work_date DESC, id DESC LIMIT 2
                """
            ).fetchall()
        ]
        if len(entries) < 2:
            source = conn.execute(
                "SELECT * FROM daily_entries WHERE id = ? ORDER BY id LIMIT 1",
                (entries[0]["id"],),
            ).fetchone()
            assert source is not None
            clone = dict(source)
            clone.pop("id")
            inserted_id = int(
                conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM daily_entries").fetchone()[0]
            )
            clone["entry_code"] = f"DE-{inserted_id:06d}"
            candidate = date.fromisoformat(clone["work_date"]) - timedelta(days=1)
            while conn.execute(
                "SELECT 1 FROM daily_entries WHERE user_id = ? AND work_date = ? "
                "AND archived_at IS NULL",
                (clone["user_id"], candidate.isoformat()),
            ).fetchone():
                candidate -= timedelta(days=1)
            clone["work_date"] = candidate.isoformat()
            clone["created_at"] = clone["updated_at"] = "2026-12-19 00:00:00"
            columns = ", ".join(clone)
            marks = ", ".join("?" for _ in clone)
            conn.execute(
                f"INSERT INTO daily_entries ({columns}) VALUES ({marks})",
                tuple(clone.values()),
            )
            entries.append(
                {"id": inserted_id, "status": "submitted", "work_date": candidate.isoformat()}
            )
        original = [
            (int(entry["id"]), entry["status"]) for entry in entries if entry["id"] != inserted_id
        ]
        for entry in entries:
            conn.execute(
                "UPDATE daily_entries SET status = 'submitted' WHERE id = ?", (entry["id"],)
            )
        conn.commit()
        dates = sorted(entry["work_date"] for entry in entries)
    try:
        use_actor(page, live_server, "admin1")
        page.goto(f"{live_server}/?team_period=custom&start_date={dates[0]}&end_date={dates[-1]}")
        expect(page.locator("#team-dashboard")).to_be_visible()
        summary = page.locator("summary", has_text="Pending reviews").first
        if page.locator("#pending-reviews-tab-content").is_hidden():
            summary.click()
        expect(page.locator("#pending-entries-tab")).to_be_visible()
        expect(page.locator("#pending-followups-tab")).to_be_visible()
        page.click("#pending-followups-tab")
        expect(page.locator("#pending-followups-pane")).to_be_visible()
        page.click("#pending-entries-tab")
        expect(page.locator("#pending-entries-pane")).to_be_visible()

        boxes = page.locator("#pending-entries-pane input[name='entry_ids']")
        count = boxes.count()
        assert count >= 2
        select_all = page.locator("#bulk-review-select-all")
        select_all.check()
        counter = page.locator("[data-select-all-count]")
        expect(counter).to_contain_text(f"({count} of {count} selected)")
        boxes.first.uncheck()
        expect(select_all).not_to_be_checked()
        indeterminate = select_all.evaluate("el => el.indeterminate")
        assert indeterminate is True
        expect(counter).to_contain_text(f"({count - 1} of {count} selected)")
    finally:
        with sqlite3.connect(live_database) as conn:
            for entry_id, status in original:
                conn.execute("UPDATE daily_entries SET status = ? WHERE id = ?", (status, entry_id))
            if inserted_id is not None:
                conn.execute("DELETE FROM daily_entries WHERE id = ?", (inserted_id,))
            conn.commit()
    sign_out(page)
    assert console_errors == []

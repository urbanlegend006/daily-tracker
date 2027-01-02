# ruff: noqa: F401, F811
"""Browser coverage for UI Design Change #1."""

from __future__ import annotations

import re
import sqlite3
from datetime import date
from pathlib import Path

from tests.e2e.browser_support import (
    _FIELD_INIT,
    _ROLE_COOKIES,
    ROLE_BY_USER,
    Page,
    _record_coverage,
    _record_fields,
    _write_coverage_ledger,
    console_errors,
    expect,
    live_database,
    live_server,
    sign_out,
    use_actor,
)


def _clone_entry_for_today(live_database: Path, username: str) -> int:
    """Copy a seeded entry with its work/metrics to today, or return today's entry id."""
    from app.utils.timeutil import local_today

    today = local_today().isoformat()
    with sqlite3.connect(live_database) as connection:
        connection.row_factory = sqlite3.Row
        user_id = connection.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        ).fetchone()["id"]
        existing = connection.execute(
            "SELECT id FROM daily_entries WHERE user_id = ? AND work_date = ?",
            (user_id, today),
        ).fetchone()
        if existing is not None:
            return int(existing["id"])
        source = connection.execute(
            "SELECT id FROM daily_entries WHERE user_id = ? ORDER BY work_date DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        assert source is not None
        source_id = source["id"]
        entry_row = dict(
            connection.execute("SELECT * FROM daily_entries WHERE id = ?", (source_id,)).fetchone()
        )
        entry_row.pop("id")
        next_entry_id = (
            connection.execute("SELECT COALESCE(MAX(id), 0) FROM daily_entries").fetchone()[0] + 1
        )
        entry_row["entry_code"] = f"DE-{next_entry_id:06d}"
        entry_row["work_date"] = today
        entry_row["status"] = "submitted"
        columns = ", ".join(entry_row)
        marks = ", ".join("?" for _ in entry_row)
        new_entry_id = connection.execute(
            f"INSERT INTO daily_entries ({columns}) VALUES ({marks})", tuple(entry_row.values())
        ).lastrowid
        for work in connection.execute(
            "SELECT * FROM project_work_entries WHERE daily_entry_id = ?", (source_id,)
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
        return int(new_entry_id)


def _set_entry_metrics(live_database: Path, entry_id: int, **values: int) -> None:
    with sqlite3.connect(live_database) as connection:
        assignments = ", ".join(f"{column} = ?" for column in values)
        connection.execute(
            f"UPDATE daily_entries SET {assignments} WHERE id = ?",
            (*values.values(), entry_id),
        )
        connection.commit()


def test_week_ledger_desktop_mobile_and_states(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/entries?week=2026-11-16", wait_until="load")

    expect(page.locator(".week-ledger-days .week-day")).to_have_count(7)
    expect(page.locator(".week-ledger-scroll")).to_have_attribute(
        "aria-label", "Daily ledger for week of 16 Nov 2026"
    )
    assert page.locator(".week-day a a, .week-day a button").count() == 0

    monday = page.locator(".week-ledger-days .week-day").first
    assert monday.locator("a.week-day-link").count() == 1
    assert re.fullmatch(
        r"/entries/\d+", monday.locator("a.week-day-link").get_attribute("href") or ""
    )
    expect(monday.locator(".week-day-action")).to_have_text("Open")
    expect(monday).to_contain_text("8.00 h")

    missing = page.locator(".week-day.is-missing")
    assert missing.count() >= 1
    first_missing = missing.first
    expect(first_missing).to_contain_text("Missing")
    expect(first_missing.locator(".week-day-action")).to_have_text("Add entry")
    assert "/entries/new?work_date=" in (first_missing.locator("a").get_attribute("href") or "")

    weekends = page.locator(".week-day.is-weekend")
    expect(weekends).to_have_count(2)
    for index in range(2):
        assert weekends.nth(index).locator("a").count() == 0
        expect(weekends.nth(index)).to_contain_text("No entry")

    footer = page.locator(".week-ledger-total")
    expect(footer).to_be_visible()
    expect(footer).to_contain_text("logged")
    expect(footer).to_contain_text("missing")
    for label in ("Project", "Recorded", "Available"):
        expect(footer.locator("dt", has_text=label)).to_have_count(1)
    expect(footer.locator("dd")).to_have_count(3)

    # At 1280 the 7-column grid fits; equal columns share one row without clipped content.
    geometry = page.evaluate(
        """() => {
          const days = [...document.querySelectorAll('.week-day')];
          const boxes = days.map(el => el.getBoundingClientRect());
          const scroller = document.querySelector('.week-ledger-scroll');
          return {
            tops: boxes.map(box => Math.round(box.top)),
            widths: boxes.map(box => box.width),
            scrollLeftMax: scroller.scrollWidth - scroller.clientWidth,
            overflowX: getComputedStyle(scroller).overflowX,
            clipped: days.map(el => el.scrollWidth - el.clientWidth),
          };
        }"""
    )
    assert len(set(geometry["tops"])) == 1, geometry
    assert max(geometry["widths"]) - min(geometry["widths"]) <= 1, geometry
    assert geometry["scrollLeftMax"] <= 1, geometry
    assert geometry["overflowX"] == "auto", geometry
    assert all(delta <= 1 for delta in geometry["clipped"]), geometry

    # At 1024 the track minimum (8rem) keeps content readable and the scroller handles overflow.
    page.set_viewport_size({"width": 1024, "height": 800})
    page.goto(f"{live_server}/entries?week=2026-11-16", wait_until="load")
    narrow = page.evaluate(
        """() => {
          const scroller = document.querySelector('.week-ledger-scroll');
          const days = [...document.querySelectorAll('.week-day')];
          return {
            overflowX: getComputedStyle(scroller).overflowX,
            scrollWidth: scroller.scrollWidth,
            clientWidth: scroller.clientWidth,
            minDayWidth: Math.min(...days.map(el => el.getBoundingClientRect().width)),
            clipped: days.map(el => el.scrollWidth - el.clientWidth),
            docOverflow: document.documentElement.scrollWidth - window.innerWidth,
          };
        }"""
    )
    assert narrow["overflowX"] == "auto", narrow
    assert narrow["scrollWidth"] > narrow["clientWidth"], narrow
    assert narrow["minDayWidth"] >= 127, narrow
    assert all(delta <= 1 for delta in narrow["clipped"]), narrow
    assert narrow["docOverflow"] <= 1, narrow
    page.locator(".week-ledger-scroll").evaluate("el => { el.scrollLeft = 180; }")
    assert page.locator(".week-ledger-scroll").evaluate("el => el.scrollLeft") > 0

    # Phone: swipe hint is visible and horizontal scrolling reaches the rest of the week.
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/entries?week=2026-11-16", wait_until="load")
    hint = page.locator("[data-responsive-scroll-hint]")
    expect(hint).to_be_visible()
    expect(hint).to_contain_text("Swipe horizontally to see the week")
    mobile = page.evaluate(
        """() => {
          const scroller = document.querySelector('.week-ledger-scroll');
          return {
            overflowX: getComputedStyle(scroller).overflowX,
            scrollWidth: scroller.scrollWidth,
            clientWidth: scroller.clientWidth,
            docOverflow: document.documentElement.scrollWidth - window.innerWidth,
          };
        }"""
    )
    assert mobile["overflowX"] == "auto", mobile
    assert mobile["scrollWidth"] > mobile["clientWidth"], mobile
    assert mobile["docOverflow"] <= 1, mobile
    page.locator(".week-ledger-scroll").evaluate("el => { el.scrollLeft = 200; }")
    assert page.locator(".week-ledger-scroll").evaluate("el => el.scrollLeft") > 0

    # Today gets its own state, distinct from ordinary days and missing days.
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/entries?week=today", wait_until="load")
    expect(page.locator(".week-day.is-today")).to_have_count(1)
    expect(page.locator(".week-day.is-today .week-day-name .visually-hidden")).to_contain_text(
        "Today"
    )
    expect(page.locator(".week-day.is-weekend")).to_have_count(2)
    expect(page.locator(".week-day.is-missing").first).to_contain_text("Missing")

    sign_out(page)
    assert console_errors == []


def test_week_ledger_meter_over_capacity_and_zero_available(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        row = connection.execute(
            "SELECT d.id, d.calc_project_min, d.calc_non_project_min, d.calc_total_recorded_min, "
            "d.calc_available_min, d.calc_productive_min, d.calc_overtime_min, "
            "d.calc_unaccounted_min FROM daily_entries d JOIN users u ON u.id = d.user_id "
            "WHERE u.username = 'john' AND d.work_date = '2026-11-16'"
        ).fetchone()
    assert row is not None
    entry_id = row[0]
    original = {
        "calc_project_min": row[1],
        "calc_non_project_min": row[2],
        "calc_total_recorded_min": row[3],
        "calc_available_min": row[4],
        "calc_productive_min": row[5],
        "calc_overtime_min": row[6],
        "calc_unaccounted_min": row[7],
    }
    try:
        use_actor(page, live_server, "john")
        page.set_viewport_size({"width": 1280, "height": 800})
        monday = page.locator(".week-ledger-days .week-day").first

        _set_entry_metrics(
            live_database,
            entry_id,
            calc_project_min=480,
            calc_non_project_min=0,
            calc_total_recorded_min=600,
            calc_available_min=480,
            calc_productive_min=480,
            calc_overtime_min=120,
            calc_unaccounted_min=0,
        )
        page.goto(f"{live_server}/entries?week=2026-11-16", wait_until="load")
        expect(monday.locator(".week-day-meter.is-over")).to_have_count(1)
        fill = monday.locator(".week-day-meter-fill")
        expect(fill).to_have_count(1)
        assert fill.evaluate("el => el.getBoundingClientRect().width") >= (
            monday.locator(".week-day-meter-track").evaluate(
                "el => el.getBoundingClientRect().width"
            )
            - 2
        )

        _set_entry_metrics(
            live_database,
            entry_id,
            calc_project_min=300,
            calc_non_project_min=0,
            calc_total_recorded_min=300,
            calc_available_min=0,
            calc_productive_min=300,
            calc_overtime_min=300,
            calc_unaccounted_min=0,
        )
        page.goto(f"{live_server}/entries?week=2026-11-16", wait_until="load")
        expect(monday.locator(".week-day-meter.is-over")).to_have_count(1)
        expect(monday.locator(".week-day-meter-fill")).to_have_count(1)

        _set_entry_metrics(
            live_database,
            entry_id,
            calc_project_min=0,
            calc_non_project_min=0,
            calc_total_recorded_min=0,
            calc_available_min=0,
            calc_productive_min=0,
            calc_overtime_min=0,
            calc_unaccounted_min=0,
        )
        page.goto(f"{live_server}/entries?week=2026-11-16", wait_until="load")
        expect(monday.locator(".week-day-meter-fill")).to_have_count(0)
        expect(monday.locator(".week-day-meter.is-over")).to_have_count(0)
    finally:
        _set_entry_metrics(live_database, entry_id, **original)
        sign_out(page)
    assert console_errors == []


def test_dashboard_day_instrument_meter_rail_and_overtime(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    entry_id = _clone_entry_for_today(live_database, "john")
    _set_entry_metrics(
        live_database,
        entry_id,
        calc_project_min=300,
        calc_non_project_min=90,
        calc_total_recorded_min=390,
        calc_available_min=480,
        calc_productive_min=390,
        calc_overtime_min=0,
        calc_unaccounted_min=90,
    )
    use_actor(page, live_server, "john")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/", wait_until="load")
    page.wait_for_timeout(350)

    instrument = page.locator(".day-instrument")
    expect(instrument).to_be_visible()
    expect(instrument).to_contain_text("Submitted")
    expect(instrument.locator(".day-instrument-action")).to_have_count(0)
    header_action = page.locator("main a.btn-primary", has_text="Open today's entry")
    expect(header_action).to_have_attribute("href", f"/entries/{entry_id}")
    expect(instrument.locator(".kpi-value")).to_have_text("6.50 h")
    expect(instrument).to_contain_text("recorded of 8.00 h available")
    expect(instrument).to_contain_text("capacity utilization")
    expect(instrument.locator(".day-figure-utilization .day-figure-value")).to_contain_text("81.3%")
    expect(instrument.locator(".day-overtime")).to_have_count(0)

    meter = instrument.locator(".day-meter")
    expect(meter).to_have_attribute("role", "img")
    expect(meter).to_have_attribute(
        "aria-label",
        "Time allocation: 5.00 h project, 1.50 h non-project, 1.50 h unaccounted.",
    )
    segments = meter.locator(".day-meter-segment")
    expect(segments).to_have_count(3)
    assert [segments.nth(i).evaluate("el => el.style.width") for i in range(3)] == [
        "62.5%",
        "18.75%",
        "18.75%",
    ]
    legend = instrument.locator(".day-meter-legend li")
    expect(legend).to_have_text(["Project 5.00 h", "Non-project 1.50 h", "Unaccounted 1.50 h"])
    summary = instrument.locator("p[data-testid='personal-summary']")
    expect(summary).to_be_visible()
    assert summary.evaluate("el => getComputedStyle(el).fontSize") == "15px"
    assert summary.evaluate("el => getComputedStyle(el).marginTop") == "13.6px"

    personal = page.locator("section[aria-labelledby='personal-heading']")
    rail = personal.locator("[data-primary-metrics]")
    expect(rail).to_be_visible()
    expect(rail.locator(".kpi-card")).to_have_count(3)
    expect(rail.locator(".kpi-card .kpi-inline-body")).to_have_count(3)
    expect(rail.locator(".kpi-card .metric-help")).to_have_count(3)
    expect(personal.locator(".metric-rail .kpi-card")).to_have_count(6)
    expect(personal.locator(".metric-rail .kpi-card .metric-help")).to_have_count(6)
    for index in range(3):
        expect(rail.locator(".kpi-card").nth(index)).to_have_attribute("role", "group")
    assert rail.locator(".kpi-card").first.evaluate(
        "el => getComputedStyle(el).backgroundColor"
    ) not in {"rgba(0, 0, 0, 0)", "transparent"}
    assert len(rail.evaluate("el => getComputedStyle(el).gridTemplateColumns").split()) == 3
    first_card = rail.locator(".kpi-card").first
    assert first_card.evaluate("el => getComputedStyle(el, '::before').content") in {
        "none",
        "normal",
    }
    expect(personal.locator(".kpi-icon")).to_have_count(0)

    # Tooltip still escapes the rail; hover must not lift the cell.
    first_card.locator(".metric-help").hover()
    expect(first_card).to_have_css("z-index", "1090")
    assert first_card.evaluate("el => getComputedStyle(el).transform") in {
        "none",
        "matrix(1, 0, 0, 1, 0, 0)",
    }
    assert (
        first_card.locator(".metric-help").evaluate("el => getComputedStyle(el, '::after').display")
        == "block"
    )

    # Over capacity shows the word Overtime in amber and only two allocation segments.
    _set_entry_metrics(
        live_database,
        entry_id,
        calc_project_min=360,
        calc_non_project_min=120,
        calc_total_recorded_min=480,
        calc_available_min=360,
        calc_productive_min=480,
        calc_overtime_min=120,
        calc_unaccounted_min=0,
    )
    page.reload(wait_until="load")
    overtime = page.locator(".day-instrument .day-overtime")
    expect(overtime).to_be_visible()
    expect(overtime).to_have_text("Overtime 2.00 h")
    expect(page.locator(".day-instrument")).to_contain_text("Unaccounted 0.00 h")
    reloaded_segments = page.locator(".day-meter .day-meter-segment")
    expect(reloaded_segments).to_have_count(2)
    assert [reloaded_segments.nth(i).evaluate("el => el.style.width") for i in range(2)] == [
        "75%",
        "25%",
    ]
    expect(page.locator(".day-meter")).to_have_attribute(
        "aria-label",
        "Time allocation: 6.00 h project, 2.00 h non-project, 0.00 h unaccounted.",
    )

    sign_out(page)
    assert console_errors == []


def test_dashboard_shift_docket_layout(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{live_server}/", wait_until="load")
    sheet = page.locator(".dashboard-day-sheet")
    expect(sheet).to_be_visible()
    layout = page.evaluate(
        """() => {
          const sheet = document.querySelector('.dashboard-day-sheet');
          const date = document.querySelector('.day-sheet-date');
          const main = document.querySelector('.day-sheet-main');
          const attention = document.querySelector('.day-sheet-attention');
          const day = document.querySelector('.day-sheet-day');
          const d = date.getBoundingClientRect();
          const m = main.getBoundingClientRect();
          const a = attention.getBoundingClientRect();
          return {
            columns: getComputedStyle(sheet).gridTemplateColumns.split(' ').length,
            dateLeft: d.left,
            dateRight: d.right,
            dateWidth: d.width,
            mainLeft: m.left,
            attentionLeft: a.left,
            attentionRight: a.right,
            sheetRight: sheet.getBoundingClientRect().right,
            dayFontSize: getComputedStyle(day).fontSize,
            dayFontWeight: getComputedStyle(day).fontWeight,
            dateShadow: getComputedStyle(date).boxShadow,
            dateBorderRight: getComputedStyle(date).borderRightWidth,
            attentionBorderLeft: getComputedStyle(attention).borderLeftWidth,
            overflow: document.documentElement.scrollWidth - window.innerWidth,
            dateAccessible: date.querySelector('.visually-hidden').textContent.trim(),
          };
        }"""
    )
    assert layout["columns"] == 3, layout
    assert layout["dateLeft"] < layout["mainLeft"] < layout["attentionLeft"], layout
    assert abs(layout["dateWidth"] - 112) <= 2, layout
    assert layout["dayFontSize"] == "32px", layout
    assert layout["dayFontWeight"] in {"700", "bold"}, layout
    assert "inset" in layout["dateShadow"] and "3px" in layout["dateShadow"], layout
    assert layout["dateBorderRight"] == "1px", layout
    assert layout["attentionBorderLeft"] == "1px", layout
    assert layout["attentionRight"] <= layout["sheetRight"] + 1, layout
    assert layout["overflow"] <= 1, layout
    assert layout["dateAccessible"] and re.search(r"\d{4}", layout["dateAccessible"])
    expect(page.locator("#personal-heading")).to_have_text("My day")
    expect(page.locator("#needs-attention-heading")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_dashboard_no_entry_state_and_mobile_rail(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/?personal_period=7", wait_until="load")

    instrument = page.locator(".day-instrument")
    expect(instrument).to_be_visible()
    expect(instrument).to_contain_text("Not started")
    expect(instrument.locator(".kpi-value")).to_have_text("0 h")
    expect(instrument).to_contain_text("recorded · available —")
    expect(instrument.locator(".day-instrument-action")).to_have_count(0)
    header_action = page.locator("main a.btn-primary", has_text="New daily entry")
    expect(header_action).to_have_attribute("href", "/entries/new")
    expect(instrument.locator(".day-meter")).to_have_count(0)
    expect(instrument.locator(".day-meter-legend")).to_have_count(0)

    expect(page.locator("[data-empty-analytics]")).to_contain_text("No activity recorded")
    expect(page.locator("[data-primary-metrics]")).to_have_count(0)
    expect(page.locator(".metric-rail")).to_have_count(0)
    assert page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth") <= 1

    sign_out(page)
    assert console_errors == []


def test_dashboard_update_my_dashboard_stays_on_my_overview_for_admin(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/", wait_until="load")
    expect(page.locator("#tab-team-portfolio-btn")).to_have_class(re.compile(r"\bactive\b"))
    page.click("#tab-my-overview-btn")
    expect(page.locator("#tab-my-overview")).to_be_visible()

    page.select_option("#p-period", "30")
    page.click("button:has-text('Update my dashboard')")
    page.wait_for_url(re.compile(r"personal_period=30"))
    expect(page.locator("#tab-my-overview-btn")).to_have_class(re.compile(r"\bactive\b"))
    expect(page.locator("#tab-my-overview")).to_be_visible()
    expect(page.locator("#tab-team-portfolio")).to_be_hidden()
    assert "team_period" not in page.url
    assert "personal_start_date" not in page.url and "personal_end_date" not in page.url

    # Starting from a URL carrying team filters, a personal update clears those carried params.
    page.goto(f"{live_server}/?team_period=7&work_date=2026-11-16", wait_until="load")
    expect(page.locator("#tab-team-portfolio")).to_be_visible()
    page.click("#tab-my-overview-btn")
    page.click("button:has-text('Update my dashboard')")
    page.wait_for_url(re.compile(r"personal_period="))
    expect(page.locator("#tab-my-overview")).to_be_visible()
    expect(page.locator("#tab-team-portfolio")).to_be_hidden()
    assert "team_period" not in page.url
    assert "work_date" not in page.url

    sign_out(page)
    assert console_errors == []


def test_raid_matrix_counts_legend_hover_and_mobile(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        project_id = connection.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()[0]
        owner_id = connection.execute("SELECT id FROM users WHERE username = 'manager'").fetchone()[
            0
        ]
        connection.execute("DELETE FROM risks")
        bands = {
            16: "critical",
            4: "low",
            2: "low",
            1: "low",
            6: "medium",
            12: "high",
        }
        rows = (
            (4, 4, 3),
            (1, 1, 2),
            (2, 1, 1),
            (2, 2, 4),
            (3, 2, 1),
            (4, 3, 1),
        )
        for probability, impact, count in rows:
            score = probability * impact
            for index in range(count):
                connection.execute(
                    "INSERT INTO risks (project_id, title, category, probability, impact, "
                    "risk_score, severity, status, identified_date, owner_id, created_by_id, "
                    "version, created_at, updated_at) VALUES (?, ?, 'technical', ?, ?, ?, ?, "
                    "'open', '2026-11-01', ?, ?, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                    (
                        project_id,
                        f"Matrix {probability}x{impact} #{index + 1}",
                        probability,
                        impact,
                        score,
                        bands[score],
                        owner_id,
                        owner_id,
                    ),
                )
        connection.commit()

    use_actor(page, live_server, "manager")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/raid?tab=risks", wait_until="load")
    expect(page.locator(".risk-matrix tbody td")).to_have_count(25)
    expect(page.locator(".matrix-total")).to_have_text("12")

    headers = page.locator(".risk-matrix thead th")
    expect(headers).to_have_count(6)
    expect(headers.first).to_have_text("Probability ↓ / Impact →")
    assert headers.all_text_contents()[1:] == ["1", "2", "3", "4", "5"]
    expect(page.locator(".risk-matrix tbody th")).to_have_text(["5", "4", "3", "2", "1"])

    critical_three = page.locator(".risk-matrix td[data-count='3'][data-severity='critical']")
    expect(critical_three).to_have_count(1)
    assert _visible_cell_text(critical_three) == "3"
    expect(critical_three).to_have_class(re.compile(r"\btone-critical\b.*\bis-count-3\b"))
    assert "-3px" in critical_three.evaluate("el => getComputedStyle(el).boxShadow")
    expect(critical_three.locator(".visually-hidden")).to_have_text(
        "Critical, score 16, 3 active risks"
    )

    low_four = page.locator(".risk-matrix td[data-count='4'][data-severity='low']")
    expect(low_four).to_have_count(1)
    assert _visible_cell_text(low_four) == "4"
    assert "-4px" in low_four.evaluate("el => getComputedStyle(el).boxShadow")

    empty = page.locator(".risk-matrix td[data-count='0']").first
    assert "tone-" not in (empty.get_attribute("class") or "")
    visible_empty = empty.evaluate(
        """el => {
          const clone = el.cloneNode(true);
          clone.querySelector('.visually-hidden')?.remove();
          return clone.textContent.trim();
        }"""
    )
    assert visible_empty == ""
    expect(empty.locator(".visually-hidden")).to_contain_text("0 active risks")

    legend = page.locator(".risk-matrix-legend li")
    expect(legend).to_have_text(["Low", "Medium", "High", "Critical"])
    expect(page.locator(".risk-matrix-legend")).to_be_visible()
    expect(page.locator("main")).to_contain_text(
        "Cell colour shows the severity band and printed counts show active risks in scope."
    )
    expect(page.locator("main")).to_contain_text(
        "Bands: Low ≤ 4, Medium ≤ 9, High ≤ 14, Critical above."
    )

    # Hover is a 3px inset focus outline with no lift and no background change.
    before = critical_three.evaluate("el => getComputedStyle(el).backgroundColor")
    critical_three.hover()
    hover = critical_three.evaluate(
        """el => {
          const s = getComputedStyle(el);
          return {
            width: s.outlineWidth,
            style: s.outlineStyle,
            offset: s.outlineOffset,
            color: s.outlineColor,
            background: s.backgroundColor,
            transform: s.transform,
          };
        }"""
    )
    assert hover["width"] == "3px", hover
    assert hover["style"] == "solid", hover
    assert hover["offset"] == "-3px", hover
    assert hover["color"] not in {"rgba(0, 0, 0, 0)", "transparent"}, hover
    assert hover["background"] == before, hover
    assert hover["transform"] in {"none", "matrix(1, 0, 0, 1, 0, 0)"}, hover

    # At phone width the wrapped corner label keeps the grid inside the card.
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/raid?tab=risks", wait_until="load")
    expect(page.locator(".risk-matrix")).to_be_visible()
    mobile = page.evaluate(
        """() => {
          const scroll = document.querySelector('.risk-matrix-scroll');
          const corner = document.querySelector('.risk-matrix-corner').getBoundingClientRect();
          return {
            overflowX: getComputedStyle(scroll).overflowX,
            scrollWidth: scroll.scrollWidth,
            clientWidth: scroll.clientWidth,
            cornerHeight: corner.height,
            docOverflow: document.documentElement.scrollWidth - window.innerWidth,
          };
        }"""
    )
    assert mobile["docOverflow"] <= 1, mobile
    assert mobile["scrollWidth"] <= mobile["clientWidth"] + 1, mobile
    assert mobile["cornerHeight"] > 20, mobile
    expect(page.locator(".risk-matrix-legend")).to_be_visible()

    sign_out(page)
    assert console_errors == []


def _visible_cell_text(locator) -> str:
    return str(
        locator.evaluate(
            """el => {
              const clone = el.cloneNode(true);
              clone.querySelector('.visually-hidden')?.remove();
              return clone.textContent.trim();
            }"""
        )
    )


def test_nav_active_and_empty_state_drop_decorative_gradients(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/", wait_until="load")

    active = page.locator(".app-sidebar .nav-link.active")
    expect(active).to_be_visible()
    active_style = active.evaluate(
        """el => {
          const s = getComputedStyle(el);
          return {
            backgroundImage: s.backgroundImage,
            boxShadow: s.boxShadow,
            backgroundColor: s.backgroundColor,
            borderLeftColor: s.borderLeftColor,
            borderLeftWidth: s.borderLeftWidth,
            borderRadius: s.borderRadius,
          };
        }"""
    )
    assert active_style["backgroundImage"] == "none", active_style
    assert active_style["boxShadow"] == "none", active_style
    assert active_style["backgroundColor"] not in {"rgba(0, 0, 0, 0)", "transparent"}, active_style
    assert active_style["borderLeftColor"] not in {"rgba(0, 0, 0, 0)", "transparent"}, active_style
    assert active_style["borderLeftWidth"] == "3px", active_style
    assert active_style["borderRadius"] == "6px", active_style

    use_actor(page, live_server, "admin2")
    page.goto(f"{live_server}/entries", wait_until="load")
    empty = page.locator(".empty-state").first
    expect(empty).to_be_visible()
    empty_style = empty.evaluate(
        "el => ({ image: getComputedStyle(el).backgroundImage, "
        "border: getComputedStyle(el).borderStyle })"
    )
    assert empty_style["image"] == "none", empty_style
    assert empty_style["border"] == "dashed", empty_style

    sign_out(page)
    assert console_errors == []

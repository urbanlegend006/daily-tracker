# ruff: noqa: F401, F811
"""Browser coverage for the leave horizon, ledger and team calendar redesign."""

from __future__ import annotations

import calendar
import re
import sqlite3
from datetime import date, timedelta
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


def _clear_calendar(live_database: Path) -> None:
    with sqlite3.connect(live_database) as connection:
        connection.execute("DELETE FROM leave_plans")
        connection.execute("DELETE FROM non_working_days")
        connection.commit()


def _user_rows(live_database: Path) -> list[tuple[int, str, str]]:
    with sqlite3.connect(live_database) as connection:
        return list(
            connection.execute(
                "SELECT u.id, u.username, u.display_name FROM users u "
                "WHERE u.is_active = 1 AND u.is_system = 0 AND u.id NOT IN "
                "(SELECT ur.user_id FROM user_roles ur JOIN roles r ON r.id = ur.role_id "
                "WHERE r.code = 'admin') ORDER BY u.display_name"
            ).fetchall()
        )


def _add_plan(
    live_database: Path,
    user_id: int,
    start: date,
    end: date,
    leave_type: str,
    day_portion: str = "full",
    notes: str | None = None,
) -> int:
    with sqlite3.connect(live_database) as connection:
        cursor = connection.execute(
            "INSERT INTO leave_plans (user_id, start_date, end_date, leave_type, day_portion, "
            "notes, created_by_id, version, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (
                user_id,
                start.isoformat(),
                end.isoformat(),
                leave_type,
                day_portion,
                notes,
                user_id,
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)


def _add_holiday(live_database: Path, work_date: date, label: str) -> None:
    with sqlite3.connect(live_database) as connection:
        connection.execute(
            "INSERT INTO non_working_days (work_date, label, created_at, updated_at) "
            "VALUES (?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (work_date.isoformat(), label),
        )
        connection.commit()


def _workdays_in_month(today: date, *, exclude: set[date] | None = None) -> list[date]:
    exclude = exclude or set()
    anchor = today.replace(day=1)
    days = []
    cursor = anchor
    while cursor.month == anchor.month:
        if cursor.weekday() < 5 and cursor not in exclude:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def test_leave_personal_horizon_ledger_disclosures_and_mobile(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    _clear_calendar(live_database)
    from app.utils.timeutil import local_today

    today = local_today()
    horizon_start = today - timedelta(days=today.weekday())
    upcoming_start = horizon_start + timedelta(days=14)
    upcoming_end = upcoming_start + timedelta(days=2)
    past_start = today - timedelta(days=20)
    past_end = past_start + timedelta(days=1)
    john_id = next(
        user_id for user_id, username, _ in _user_rows(live_database) if username == "john"
    )
    upcoming_id = _add_plan(
        live_database,
        john_id,
        upcoming_start,
        upcoming_end,
        "planned_leave",
        notes="Family trip",
    )
    past_id = _add_plan(live_database, john_id, past_start, past_end, "sick", notes="Old sick day")
    half_start = horizon_start + timedelta(days=7)
    _add_plan(
        live_database,
        john_id,
        half_start,
        half_start,
        "planned_leave",
        day_portion="half_pm",
        notes="Afternoon off",
    )
    _add_holiday(live_database, upcoming_start, "Holiday A")
    _add_holiday(live_database, today, "Today Holiday")

    use_actor(page, live_server, "john")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{live_server}/leaves", wait_until="load")

    expect(page.locator("h1")).to_contain_text("Leave tracker")
    expect(page.locator(".lv-horizon")).to_be_visible()
    expect(page.locator(".lv-horizon-day")).to_have_count(42)
    spans = page.locator(".lv-horizon-span")
    expect(spans).to_have_count(2)
    expect(spans.first).to_have_text("PL")
    expect(spans.first).to_have_attribute("href", f"#plan-{upcoming_id}")
    compact_half = page.locator(".lv-horizon-span.is-compact-half")
    expect(compact_half).to_have_count(1)
    expect(compact_half).to_have_text("PL½")
    # A single-day half-day label stays inside its own date cell.
    half_geometry = compact_half.evaluate(
        """el => {
          const cells = [...document.querySelectorAll('.lv-horizon-day')];
          const start = Number(el.style.gridColumnStart) - 1;
          const cell = cells[start].getBoundingClientRect();
          const box = el.getBoundingClientRect();
          return {
            cellLeft: cell.left,
            cellRight: cell.right,
            boxLeft: box.left,
            boxRight: box.right,
            clipped: el.scrollWidth - el.clientWidth,
          };
        }"""
    )
    assert half_geometry["boxLeft"] >= half_geometry["cellLeft"] - 1, half_geometry
    assert half_geometry["boxRight"] <= half_geometry["cellRight"] + 1, half_geometry
    assert half_geometry["clipped"] <= 1, half_geometry
    today_cell = page.locator(".lv-horizon-day.is-today")
    expect(today_cell).to_have_count(1)
    expect(today_cell).to_have_class(re.compile(r"\bis-holiday\b"))

    legend = page.locator("ul.lv-legend")
    expect(legend).to_be_visible()
    expect(legend.locator(".lv-legend-half")).to_have_count(1)
    expect(legend.locator(".lv-legend-weekend")).to_have_count(1)
    for text in (
        "Planned Leave",
        "PTO",
        "Sick",
        "Optional",
        "Other",
        "Half day",
        "Holiday",
        "Weekend",
    ):
        expect(legend).to_contain_text(text)

    upcoming_row = page.locator(f"tr#plan-{upcoming_id}")
    past_row = page.locator(f"tr#plan-{past_id}")
    expect(upcoming_row).to_be_visible()
    expect(upcoming_row).to_contain_text("Overlaps Holiday A")
    expect(upcoming_row).to_contain_text("PL · Planned leave")
    earlier = page.locator("details.lv-earlier")
    expect(earlier).not_to_have_attribute("open", "")
    expect(earlier.locator("summary")).to_have_text("Earlier plans (1)")
    expect(past_row).to_be_hidden()
    earlier.locator("summary").click()
    expect(past_row).to_be_visible()
    expect(past_row).to_contain_text("Old sick day")
    expect(past_row.locator("button:has-text('Remove')")).to_be_visible()

    # Horizon span anchor highlights the ledger row through :target.
    spans.first.click()
    page.wait_for_url(re.compile(rf"#plan-{upcoming_id}$"))
    target = page.locator("tr:target")
    expect(target).to_have_attribute("id", f"plan-{upcoming_id}")
    assert target.evaluate("el => getComputedStyle(el).backgroundColor") not in {
        "rgba(0, 0, 0, 0)",
        "transparent",
    }

    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/leaves", wait_until="load")
    expect(page.locator(".lv-horizon-scroll")).to_be_visible()
    mobile = page.evaluate(
        """() => {
          const scroll = document.querySelector('.lv-horizon-scroll');
          return {
            overflowX: getComputedStyle(scroll).overflowX,
            scrollWidth: scroll.scrollWidth,
            clientWidth: scroll.clientWidth,
            docOverflow: document.documentElement.scrollWidth - window.innerWidth,
          };
        }"""
    )
    assert mobile["overflowX"] == "auto", mobile
    assert mobile["scrollWidth"] > mobile["clientWidth"], mobile
    assert mobile["docOverflow"] <= 1, mobile
    page.locator(".lv-horizon-scroll").evaluate("el => { el.scrollLeft = 250; }")
    assert page.locator(".lv-horizon-scroll").evaluate("el => el.scrollLeft") > 0

    sign_out(page)
    assert console_errors == []


def test_team_month_calendar_full_names_holiday_stack_and_mobile(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    _clear_calendar(live_database)
    from app.utils.timeutil import local_today

    today = local_today()
    anchor = today.replace(day=1)
    workdays = _workdays_in_month(today, exclude={today})
    assert len(workdays) >= 2
    target, half_day = workdays[0], workdays[1]
    users = _user_rows(live_database)
    assert len(users) >= 4
    plans = (
        (users[0], "pto", "Team offsite"),
        (users[1], "sick", None),
        (users[2], "planned_leave", None),
        (users[3], "optional_holiday", None),
    )
    for (user_id, _username, _name), leave_type, notes in plans:
        _add_plan(live_database, user_id, target, target, leave_type, notes=notes)
    _add_plan(
        live_database,
        users[0][0],
        half_day,
        half_day,
        "other",
        day_portion="half_am",
        notes="Morning clinic",
    )
    _add_holiday(live_database, today, "Test Holiday")

    use_actor(page, live_server, "manager")
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.goto(
        f"{live_server}/leaves/team?view=month&anchor={anchor.isoformat()}", wait_until="load"
    )

    toolbar = page.locator(".lv-toolbar")
    expect(toolbar).to_be_visible()
    assert toolbar.evaluate("el => getComputedStyle(el).position") == "sticky"
    expect(toolbar).to_contain_text(anchor.strftime("%B %Y"))
    expect(toolbar.locator(".lv-person-days-value")).to_have_text("4.5")
    expect(page.locator(".lv-month-weekday-head")).to_have_count(7)
    assert page.locator(".lv-month").get_attribute("role") == "group"
    expect(page.locator(".lv-month")).to_have_attribute(
        "aria-label", f"{anchor.strftime('%B %Y')} leave calendar"
    )

    filters = page.locator("details.lv-filters")
    expect(filters).not_to_have_attribute("open", "")
    expect(filters.locator("summary")).to_contain_text("Filters")
    expect(filters.locator("#lt-team")).to_be_hidden()
    filters.locator("summary").click()
    expect(filters).to_have_attribute("open", "")
    expect(filters.locator("#lt-team")).to_be_visible()
    expect(filters.locator("#lt-user")).to_be_visible()
    expect(filters.locator("#lt-type")).to_be_visible()
    expect(filters.locator("button:has-text('Apply')")).to_be_visible()

    month_days = calendar.monthrange(anchor.year, anchor.month)[1]
    leading = anchor.weekday()
    trailing = (7 - ((leading + month_days) % 7)) % 7
    expect(page.locator(".lv-month-day")).to_have_count(month_days + leading + trailing)
    expect(page.locator(".lv-month-pad")).to_have_count(leading + trailing)

    today_cell = page.locator(".lv-month-day.is-today")
    expect(today_cell).to_have_count(1)
    expect(today_cell).to_have_class(re.compile(r"\bis-holiday\b"))
    expect(today_cell).to_contain_text("Test Holiday")
    expect(today_cell.locator(".visually-hidden").first).to_contain_text("Today")
    today_label = today_cell.get_attribute("aria-label")
    assert today_label == f"{today.strftime('%A')} {today.day} {today.strftime('%B %Y')}"

    target_cell = page.locator(
        f".lv-month-day[aria-label='{target.strftime('%A')} {target.day} "
        f"{target.strftime('%B %Y')}']"
    )
    expect(target_cell).to_have_count(1)
    expect(target_cell.locator(".lv-month-chip")).to_have_count(4)
    first_name = users[0][2]
    expect(target_cell).to_contain_text(first_name)
    assert " PT" not in target_cell.inner_text()
    expect(target_cell).to_contain_text("4 out")
    expect(target_cell.locator("details.lv-more summary")).to_have_text("+1 more")
    assert target_cell.locator(".lv-month-chip").filter(has_text=first_name).is_visible()
    more_chip = target_cell.locator("details.lv-more .lv-month-chip")
    expect(more_chip).to_be_hidden()
    target_cell.locator("details.lv-more summary").click()
    expect(more_chip).to_be_visible()

    half_cell = page.locator(
        f".lv-month-day[aria-label='{half_day.strftime('%A')} {half_day.day} "
        f"{half_day.strftime('%B %Y')}']"
    )
    half_chip = half_cell.locator(".lv-month-chip")
    expect(half_chip).to_have_count(1)
    expect(half_chip).to_have_class(re.compile(r"\blv-half-am\b"))
    expect(half_chip).to_contain_text(first_name)
    expect(half_chip).to_contain_text("½")
    assert " OT" not in half_chip.inner_text()
    expect(half_chip).to_have_attribute(
        "title", f"{first_name} — Other, Half (AM) — Morning clinic"
    )

    # Phone: single-column calendar, hidden padding and weekday names beside dates.
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(
        f"{live_server}/leaves/team?view=month&anchor={anchor.isoformat()}", wait_until="load"
    )
    expect(page.locator(".lv-month-weekdays")).to_be_hidden()
    expect(page.locator(".lv-month-pad").first).to_be_hidden()
    expect(page.locator(".lv-month-weekday").first).to_be_visible()
    phone_chip = page.locator(".lv-month-chip").filter(has_text=first_name).first
    expect(phone_chip).to_be_visible()
    assert page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth") <= 1
    target_phone = page.locator(
        f".lv-month-day[aria-label='{target.strftime('%A')} {target.day} "
        f"{target.strftime('%B %Y')}']"
    )
    more_summary = target_phone.locator("details.lv-more summary")
    expect(more_summary).to_be_visible()
    assert more_summary.bounding_box()["height"] >= 43.5

    sign_out(page)
    assert console_errors == []


def test_team_week_codes_holiday_today_out_footer_and_mobile_hint(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    _clear_calendar(live_database)
    from app.utils.timeutil import local_today

    today = local_today()
    monday = today - timedelta(days=today.weekday())
    users = _user_rows(live_database)
    assert len(users) >= 4
    workdays = [
        monday + timedelta(days=offset)
        for offset in range(7)
        if (monday + timedelta(days=offset)).weekday() < 5
        and (monday + timedelta(days=offset)) != today
    ]
    assert len(workdays) >= 2
    plan_day, half_day = workdays[0], workdays[1]
    _add_plan(live_database, users[0][0], plan_day, plan_day, "planned_leave")
    _add_plan(live_database, users[1][0], plan_day, plan_day, "pto")
    _add_plan(live_database, users[2][0], plan_day, plan_day, "sick")
    _add_plan(
        live_database,
        users[0][0],
        half_day,
        half_day,
        "other",
        day_portion="half_am",
        notes="Morning clinic",
    )
    _add_holiday(live_database, today, "Week Holiday")

    use_actor(page, live_server, "manager")
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{live_server}/leaves/team?view=week&anchor={monday.isoformat()}", wait_until="load")

    table = page.locator(".lv-week-table")
    expect(table).to_be_visible()
    expect(page.locator(".lv-week-head")).to_have_count(7)
    today_head = page.locator(".lv-week-head.is-today")
    expect(today_head).to_have_count(1)
    expect(today_head).to_have_class(re.compile(r"\bis-holiday\b"))
    expect(today_head).to_contain_text("Week Holiday")
    expect(page.locator(".table-primary, .table-warning")).to_have_count(0)
    expect(page.locator(".lv-week-cell .status-badge")).to_have_count(0)

    plan_cell = page.locator(".lv-week-cell.lv-week-leave", has_text="PL")
    expect(plan_cell).to_have_count(1)
    expect(plan_cell.locator(".lv-code")).to_have_text("PL")
    expect(plan_cell.locator(".visually-hidden")).to_contain_text("Planned leave, Full day")
    expect(page.locator(".lv-week-cell.lv-week-leave", has_text="PT")).to_have_count(1)
    half = page.locator(".lv-week-cell.lv-week-leave.lv-half-am")
    expect(half).to_have_count(1)
    expect(half.locator(".lv-code")).to_have_text("OT ½")
    expect(half).to_have_attribute("title", "Other — Half (AM) — Morning clinic")
    expect(half.locator(".visually-hidden")).to_contain_text("Other, Half (AM), Morning clinic")

    expect(page.locator(".lv-week-cell.is-holiday", has_text="Week Holiday")).to_have_count(4)
    expect(page.locator(".lv-week-cell.is-weekend").first).to_be_visible()
    expect(page.locator(".lv-weekend-mark").first).to_be_visible()
    expect(page.locator(".lv-week-table tfoot th")).to_have_text("Totals")
    heavy_cells = page.locator(".lv-out-cell.is-heavy")
    expect(heavy_cells).to_have_count(2)
    expect(heavy_cells.first).to_contain_text("high absence")
    expect(heavy_cells.filter(has_text="3")).to_have_count(1)

    # The Total column is right-aligned consistently in header, body and summary.
    total_header = table.locator("thead th.num")
    total_cells = table.locator("tbody td.num")
    total_footer = table.locator("tfoot td.num")
    expect(total_header).to_have_count(1)
    expect(total_cells).to_have_count(len(users))
    expect(total_footer).to_have_count(1)
    for cell in (total_header, total_cells.last, total_footer):
        assert cell.evaluate("el => getComputedStyle(el).textAlign") == "right"

    # Today is one continuous, calm column marker: vertical sides on every cell,
    # a top cap on the header and a bottom cap on the Totals row.
    today_marker = page.evaluate(
        """() => {
          const probe = document.createElement('div');
          document.body.appendChild(probe);
          probe.style.color = 'var(--dt-blue-text)';
          const blueText = getComputedStyle(probe).color;
          probe.style.color = 'var(--dt-accent)';
          const accent = getComputedStyle(probe).color;
          probe.remove();
          const cells = [...document.querySelectorAll('.lv-week-table .is-today')];
          return {
            blueText,
            accent,
            cells: cells.map(el => {
              const s = getComputedStyle(el);
              return {
                tag: el.tagName,
                left: s.borderLeftWidth,
                right: s.borderRightWidth,
                top: s.borderTopWidth,
                bottom: s.borderBottomWidth,
                leftColor: s.borderLeftColor,
                rightColor: s.borderRightColor,
                topColor: s.borderTopColor,
                shadow: s.boxShadow,
              };
            }),
            totalsTop: getComputedStyle(
              document.querySelector('.lv-week-table tfoot td')
            ).borderTopColor,
            totalsWidth: getComputedStyle(
              document.querySelector('.lv-week-table tfoot td')
            ).borderTopWidth,
          };
        }"""
    )
    marker_cells = today_marker["cells"]
    assert len(marker_cells) == len(users) + 2, marker_cells
    assert marker_cells[0]["tag"] == "TH" and marker_cells[-1]["tag"] == "TD"
    for marker in marker_cells:
        assert marker["left"] == "2px" and marker["right"] == "2px", marker
        assert marker["shadow"] == "none", marker
        assert marker["leftColor"] == marker["rightColor"], marker
        assert marker["leftColor"] == today_marker["blueText"], marker
        assert marker["leftColor"] != today_marker["accent"], marker
    assert marker_cells[0]["top"] == "2px", marker_cells[0]
    assert marker_cells[-1]["bottom"] == "2px", marker_cells[-1]
    assert today_marker["totalsWidth"] == "2px", today_marker
    assert today_marker["totalsTop"] == today_marker["blueText"], today_marker

    scroll = page.locator(".lv-week-scroll")
    assert scroll.evaluate("el => getComputedStyle(el).overflowX") == "auto"
    first_name_cell = page.locator(".lv-week-table tbody th").first
    assert first_name_cell.evaluate("el => getComputedStyle(el).position") == "sticky"
    assert first_name_cell.evaluate("el => getComputedStyle(el).borderRightWidth") == "1px"

    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/leaves/team?view=week&anchor={monday.isoformat()}", wait_until="load")
    hint = page.locator("[data-responsive-scroll-hint]")
    expect(hint).to_be_visible()
    expect(hint).to_contain_text("Swipe horizontally")
    mobile = page.evaluate(
        """() => {
          const scroll = document.querySelector('.lv-week-scroll');
          return {
            overflowX: getComputedStyle(scroll).overflowX,
            scrollWidth: scroll.scrollWidth,
            clientWidth: scroll.clientWidth,
            docOverflow: document.documentElement.scrollWidth - window.innerWidth,
          };
        }"""
    )
    assert mobile["overflowX"] == "auto", mobile
    assert mobile["scrollWidth"] > mobile["clientWidth"], mobile
    assert mobile["docOverflow"] <= 1, mobile

    sign_out(page)
    assert console_errors == []

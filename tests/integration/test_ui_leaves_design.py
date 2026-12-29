"""Markup checks for the leave horizon, ledger, toolbar and month calendar."""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

from sqlalchemy import delete, select

from app.models import LeavePlan, NonWorkingDay, Role, User
from app.utils.formatting import fmt_date
from app.utils.timeutil import local_today
from tests.conftest import Env


def _team_users(env: Env) -> list[User]:
    with env.sessions() as session:
        return list(
            session.scalars(
                select(User)
                .where(
                    User.is_active.is_(True),
                    User.is_system.is_(False),
                    ~User.roles.any(Role.code == "admin"),
                )
                .order_by(User.display_name)
            ).all()
        )


def _clear_leave_calendar(env: Env) -> None:
    with env.sessions() as session:
        session.execute(delete(LeavePlan))
        session.execute(delete(NonWorkingDay))
        session.commit()


def _add_plan(
    env: Env,
    user: User,
    start: date,
    end: date,
    leave_type: str,
    day_portion: str = "full",
    notes: str | None = None,
) -> int:
    with env.sessions() as session:
        plan = LeavePlan(
            user_id=user.id,
            start_date=start,
            end_date=end,
            leave_type=leave_type,
            day_portion=day_portion,
            notes=notes,
            created_by_id=user.id,
        )
        session.add(plan)
        session.commit()
        return plan.id


def _add_holiday(env: Env, work_date: date, label: str) -> None:
    with env.sessions() as session:
        session.add(NonWorkingDay(work_date=work_date, label=label))
        session.commit()


def test_personal_horizon_ledger_overlap_and_holiday_sections(env: Env) -> None:
    env.login("john")
    today = local_today()
    horizon_start = today - timedelta(days=today.weekday())
    horizon_end = horizon_start + timedelta(days=41)
    _clear_leave_calendar(env)
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None

    upcoming_start = horizon_start + timedelta(days=14)
    upcoming_end = upcoming_start + timedelta(days=3)
    clipped_start = horizon_start - timedelta(days=3)
    clipped_end = horizon_start + timedelta(days=1)
    past_start = today - timedelta(days=20)
    past_end = past_start + timedelta(days=1)
    assert clipped_end <= horizon_end and upcoming_end <= horizon_end
    assert past_end < horizon_start

    upcoming_id = _add_plan(
        env, john, upcoming_start, upcoming_end, "planned_leave", notes="Upcoming note"
    )
    clipped_id = _add_plan(env, john, clipped_start, clipped_end, "pto", day_portion="half_am")
    single_half_start = horizon_start + timedelta(days=7)
    single_half_id = _add_plan(
        env, john, single_half_start, single_half_start, "optional_holiday", "half_pm"
    )
    past_id = _add_plan(env, john, past_start, past_end, "sick", notes="Old note")
    _add_holiday(env, today, "Today Holiday")
    for offset, label in enumerate(("Holiday A", "Holiday B", "Holiday C")):
        _add_holiday(env, upcoming_start + timedelta(days=offset), label)

    html = env.client.get("/leaves").text
    assert 'class="card shadow-sm lv-horizon-card mb-3"' in html
    assert "3 leave plans in the next 6 weeks." in html
    assert html.count('class="lv-horizon-day') == 42
    assert re.search(r'class="lv-horizon-day[^"]*is-holiday[^"]*is-today[^"]*"', html)
    assert 'title="Holiday: Today Holiday"' in html

    clipped_col_end = (min(clipped_end, horizon_end) - horizon_start).days + 2
    clipped_link = re.search(
        rf'<a class="lv-horizon-span[^"]*lv-pt[^"]*lv-half-am" href="#plan-{clipped_id}" '
        rf'style="grid-column: 1 / {clipped_col_end};" aria-label="([^"]*)"',
        html,
    )
    assert clipped_link is not None
    assert clipped_link.group(1) == (
        f"{fmt_date(clipped_start)} to {fmt_date(clipped_end)}, Paid time off (PTO), Half (AM)"
    )

    upcoming_start_col = (upcoming_start - horizon_start).days + 1
    upcoming_end_col = (upcoming_end - horizon_start).days + 2
    assert (
        f'href="#plan-{upcoming_id}" style="grid-column: {upcoming_start_col} / '
        f'{upcoming_end_col};"' in html
    )
    single_col = (single_half_start - horizon_start).days + 1
    regex_single = (
        r'<a class="lv-horizon-span[^"]*lv-oh[^"]*lv-half-pm[^"]*is-compact-half" '
        rf'href="#plan-{single_half_id}" style="grid-column: {single_col} / '
        rf'{single_col + 1};" aria-label="([^"]*)">'
        r'<span class="lv-horizon-label">OH<span class="lv-half-mark">½</span></span></a>'
    )
    assert re.search(regex_single, html) is not None
    assert f'aria-label="{fmt_date(upcoming_start)} to {fmt_date(upcoming_end)}' in html

    assert '<ul class="lv-legend mb-2" role="list" aria-label="Calendar legend">' in html
    assert (
        '<span class="lv-legend-chip lv-legend-half lv-half-am" aria-hidden="true">'
        "½</span>Half day" in html
    )
    for legend_text in (
        "Planned Leave",
        "PTO",
        "Sick",
        "Optional",
        "Other",
        "Half day",
        "Holiday",
        "Weekend",
    ):
        assert legend_text in html

    assert f'id="plan-{upcoming_id}"' in html
    assert f'id="plan-{past_id}"' in html
    details_index = html.index('<details class="lv-earlier">')
    assert details_index > html.index(f'id="plan-{upcoming_id}"')
    assert details_index < html.index(f'id="plan-{past_id}"')
    if clipped_end < today:
        assert f'id="plan-{clipped_id}"' in html and html.index(
            '<details class="lv-earlier">'
        ) < html.index(f'id="plan-{clipped_id}"')
        assert "Earlier plans (2)" in html
    else:
        assert f'id="plan-{clipped_id}"' in html and html.index(
            f'id="plan-{clipped_id}"'
        ) < html.index('<details class="lv-earlier">')
        assert "Earlier plans (1)" in html
    assert '<details class="lv-earlier">' in html
    assert "lv-ledger is-past" in html
    assert "PL · Planned leave" in html
    assert "PT · Paid time off" in html
    assert "SK · Sick / medical leave" in html
    assert "Overlaps Holiday A, Holiday B +1" in html
    assert "Old note" in html
    assert "Upcoming note" in html


def test_personal_holiday_card_shows_next_eight_and_collapses_older(env: Env) -> None:
    env.login("john")
    today = local_today()
    _clear_leave_calendar(env)
    for offset in range(1, 11):
        _add_holiday(env, today + timedelta(days=offset), f"Future {offset}")
    for offset in (2, 1):
        _add_holiday(env, today - timedelta(days=offset), f"Past {offset}")

    html = env.client.get("/leaves").text
    card = html.split('class="card shadow-sm lv-holidays-card"', 1)[1]
    for offset in range(1, 9):
        assert f"Future {offset}" in card
    assert "Future 9" not in card
    assert "Future 10" not in card
    assert "Past 1" in card and "Past 2" in card
    assert '<details class="lv-earlier-holidays">' in card
    assert "Earlier holidays (2)" in card
    assert '<details class="lv-earlier-holidays" open' not in card


def test_team_month_calendar_toolbar_chips_and_filters(env: Env) -> None:
    env.login("manager")
    today = local_today()
    anchor = today.replace(day=1)
    _clear_leave_calendar(env)
    users = _team_users(env)
    assert len(users) >= 4
    month_days = calendar.monthrange(anchor.year, anchor.month)[1]
    workdays = []
    cursor = anchor
    while cursor.month == anchor.month:
        if cursor.weekday() < 5 and cursor != today:
            workdays.append(cursor)
        cursor += timedelta(days=1)
    assert len(workdays) >= 2
    target, half_day = workdays[0], workdays[1]

    types = ("pto", "sick", "planned_leave", "optional_holiday")
    for index, user in enumerate(users[:4]):
        _add_plan(
            env,
            user,
            target,
            target,
            types[index],
            notes="Team offsite" if index == 0 else None,
        )
    _add_plan(env, users[0], half_day, half_day, "other", "half_am", "Morning only")
    _add_holiday(env, today, "Test Holiday")

    html = env.client.get(f"/leaves/team?view=month&anchor={anchor.isoformat()}").text
    assert 'class="lv-toolbar" role="region" aria-label="Team calendar controls"' in html
    assert f'<span class="lv-toolbar-period">{anchor.strftime("%B %Y")}</span>' in html
    assert '<span class="lv-person-days-value">4.5</span>' in html
    assert "person-days" in html
    assert 'aria-label="Period navigation"' in html
    assert ">Prev<" in html or "> Prev<" in html
    assert "Today" in html and ">Next" in html or ">Next <" in html
    assert 'role="group" aria-label="Calendar view"' in html
    assert "view=week" in html and "view=month" in html
    assert 'class="lv-filters"' in html
    assert 'id="lt-team"' in html and 'id="lt-user"' in html and 'id="lt-type"' in html
    assert 'action="/leaves/team"' in html
    assert ">Apply</button>" in html and ">Clear</a>" in html
    assert "Swipe horizontally" not in html

    filtered = env.client.get(
        f"/leaves/team?view=month&anchor={anchor.isoformat()}&user_id={users[0].id}"
    ).text
    assert '<details class="lv-filters" open>' in filtered

    assert '<ul class="lv-legend mb-2" role="list" aria-label="Calendar legend">' in html
    for day_name in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"):
        assert f">{day_name}</div>" in html

    leading = anchor.weekday()
    trailing = (7 - ((leading + month_days) % 7)) % 7
    assert html.count('class="lv-month-day') == month_days + leading + trailing
    assert html.count('class="lv-month-day lv-month-pad"') == leading + trailing
    if leading:
        first_pad = re.search(
            r'<div class="lv-month-day lv-month-pad" aria-hidden="true">\s*'
            r'<div class="lv-month-date">(\d+)</div>',
            html,
        )
        assert first_pad is not None
        assert int(first_pad.group(1)) == (anchor - timedelta(days=leading)).day
    assert re.search(r'class="lv-month-day[^"]*is-holiday[^"]*is-today[^"]*"', html)
    assert ">Test Holiday</div>" in html
    assert '<span class="visually-hidden">Holiday: Test Holiday</span>' in html
    assert "people out" in html

    assert f'role="group" aria-label="{anchor.strftime("%B %Y")} leave calendar"' in html
    assert (
        f'role="group" aria-label="{today.strftime("%A")} {today.day} '
        f'{today.strftime("%B %Y")}"' in html
    )
    assert (
        f'role="group" aria-label="{target.strftime("%A")} {target.day} '
        f'{target.strftime("%B %Y")}"' in html
    )
    first = users[0]
    first_name = first.display_name
    assert f'<span class="lv-month-person">{first_name}</span>' in html
    assert "lv-month-code" not in html
    assert f'title="{first_name} — Paid time off (PTO), Full day — Team offsite"' in html
    assert "Paid time off (PTO), Full day, Team offsite" in html
    assert "Other, Half (AM), Morning only" in html
    assert '<span class="lv-month-portion" aria-hidden="true">½</span>' in html
    assert "lv-month-chip lv-type lv-ot lv-half lv-half-am" in html
    assert "+1 more</summary>" in html
    assert "4 out" in html
    assert "4 people out" in html


def test_team_week_codes_holiday_today_stacking_and_out_footer(env: Env) -> None:
    env.login("manager")
    today = local_today()
    monday = today - timedelta(days=today.weekday())
    _clear_leave_calendar(env)
    users = _team_users(env)
    assert len(users) >= 3
    workdays = [
        monday + timedelta(days=offset)
        for offset in range(7)
        if (monday + timedelta(days=offset)).weekday() < 5
        and (monday + timedelta(days=offset)) != today
    ]
    assert len(workdays) >= 2
    plan_day, half_day = workdays[0], workdays[1]

    _add_plan(env, users[0], plan_day, plan_day, "planned_leave")
    _add_plan(env, users[1], plan_day, plan_day, "pto")
    _add_plan(env, users[2], plan_day, plan_day, "sick")
    _add_plan(
        env,
        users[0],
        half_day,
        half_day,
        "other",
        day_portion="half_am",
        notes="Morning clinic",
    )
    _add_holiday(env, today, "Week Holiday")

    html = env.client.get(f"/leaves/team?view=week&anchor={monday.isoformat()}").text
    assert "team-leave-table lv-week-table" in html
    assert (
        'class="table-responsive responsive-table-scroll responsive-table-leaves-team '
        'lv-week-scroll"' in html
    )
    assert "Swipe horizontally" in html
    assert html.count('class="lv-week-head') == 7
    assert html.count("text-center lv-out-cell") >= 7
    assert re.search(r'class="lv-week-head[^"]*is-today[^"]*is-holiday[^"]*"', html)
    assert "Holiday: Week Holiday" in html
    assert '<span class="visually-hidden">Today</span>' in html
    assert "table-primary" not in html and "table-warning" not in html
    assert "status-badge" not in html

    assert "lv-week-leave lv-type lv-pl" in html
    assert '<span class="lv-code">PL</span>' in html
    assert "Planned leave, Full day" in html
    assert "lv-week-leave lv-type lv-pt" in html
    assert '<span class="lv-code">PT</span>' in html
    assert "Paid time off (PTO), Full day" in html
    assert "lv-half lv-half-am" in html
    assert '<span class="lv-code">OT ½</span>' in html
    assert "Other, Half (AM), Morning clinic" in html
    assert 'title="Other — Half (AM) — Morning clinic"' in html

    assert "is-weekend" in html
    assert "lv-weekend-mark" in html
    assert '<span class="visually-hidden">Weekend</span>' in html
    assert '<th scope="row" class="lv-week-name">Totals</th>' in html
    assert re.search(r'<td class="text-center lv-out-cell is-today">', html) is not None
    assert html.count("lv-out-cell is-heavy") == 2
    assert html.count(" high absence</span>") == 2
    assert '3<span class="visually-hidden"> high absence</span>' in html
    assert '1<span class="visually-hidden"> high absence</span>' in html

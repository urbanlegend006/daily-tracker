"""Markup checks for the week ledger, day instrument, metric rail and severity field."""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select

from app.calculations.risk import risk_score, risk_severity
from app.models import DailyEntry, Project, Risk, User
from app.utils.timeutil import local_today
from tests.conftest import Env


def _john_entry(env: Env, work_date: date) -> DailyEntry:
    with env.sessions() as session:
        user_id = session.scalar(select(User.id).where(User.username == "john"))
        entry = session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == user_id,
                DailyEntry.work_date == work_date,
            )
        )
    assert entry is not None
    return entry


def _week_day_html(html: str, index: int = 0) -> str:
    parts = html.split('<li class="week-day')[1:]
    assert len(parts) == 7
    return parts[index].split("</li>", 1)[0]


def _set_entry_metrics(
    env: Env,
    entry_id: int,
    *,
    project: int,
    non_project: int,
    available: int,
    recorded: int | None = None,
    productive: int | None = None,
    overtime: int = 0,
    unaccounted: int = 0,
) -> None:
    recorded = project + non_project if recorded is None else recorded
    productive = project if productive is None else productive
    with env.sessions() as session:
        entry = session.get(DailyEntry, entry_id)
        assert entry is not None
        entry.calc_project_min = project
        entry.calc_non_project_min = non_project
        entry.calc_total_recorded_min = recorded
        entry.calc_available_min = available
        entry.calc_productive_min = productive
        entry.calc_overtime_min = overtime
        entry.calc_unaccounted_min = unaccounted
        session.commit()


def test_week_ledger_renders_semantic_structure_and_footer(env: Env) -> None:
    env.login("john")
    entry = _john_entry(env, date(2026, 11, 16))
    response = env.client.get("/entries?week=2026-11-16")
    assert response.status_code == 200
    html = response.text

    assert 'class="card shadow-sm week-ledger"' in html
    assert 'aria-labelledby="week-heading"' in html
    assert '<h2 class="visually-hidden" id="week-heading">Week of 16 Nov 2026</h2>' in html
    assert '<ol class="week-ledger-days" role="list">' in html
    assert 'role="region" aria-label="Daily ledger for week of 16 Nov 2026" tabindex="0"' in html
    assert "Swipe horizontally to see the week" in html
    assert "responsive-scroll-hint d-md-none" in html
    assert "Read-only overview" in html
    assert 'aria-label="Week navigation"' in html
    assert "List view" in html

    assert html.count('class="week-day-link"') == 5
    assert html.count('class="week-day-link week-day-static"') == 2
    assert len(re.findall(r'<li class="[^"]*is-weekend', html)) == 2
    assert len(re.findall(r'<li class="[^"]*is-missing', html)) == 4

    monday = _week_day_html(html, 0)
    assert f'href="/entries/{entry.id}"' in monday
    assert ">8.00 h<" in monday
    assert ">of 8.00 h available<" in monday
    assert ">8.00 h project<" in monday
    assert ">Open<" in monday
    assert 'style="width: 100.0%"' in monday or 'style="width: 100%"' in monday

    tuesday = _week_day_html(html, 1)
    assert 'href="/entries/new?work_date=2026-11-17"' in tuesday
    assert "Missing" in tuesday
    assert ">Add entry<" in tuesday
    assert "week-day-meter-fill" not in tuesday

    saturday = _week_day_html(html, 5)
    assert "<a " not in saturday
    assert "week-day-link week-day-static" in saturday
    assert "No entry" in saturday
    assert "Add entry" not in saturday

    # A day with an action is one whole link and never nests another interactive element.
    for day_html in (_week_day_html(html, i) for i in range(5)):
        assert day_html.count("<a ") == 1
        assert "<a " not in day_html.split("</a>", 1)[1]
        assert "<button" not in day_html

    assert '<footer class="week-ledger-total">' in html
    assert '<h3 class="visually-hidden">Week total</h3>' in html
    assert "1 logged" in html
    assert 'class="week-total-missing is-missing">4 missing</span>' in html
    for label in ("Project", "Recorded", "Available"):
        assert f"<dt>{label}</dt>" in html
    assert html.count("<dd>8.00 h</dd>") == 3


def test_week_ledger_today_and_weekend_states(env: Env) -> None:
    env.login("john")
    html = env.client.get("/entries?week=today").text
    assert html.count(" is-today") == 1
    assert '<span class="visually-hidden"> Today</span>' in html
    assert html.count(" is-weekend") == 2
    today_html = next(
        part.split("</li>", 1)[0]
        for part in html.split('<li class="week-day')[1:]
        if "is-today" in part
    )
    assert 'class="week-day' in today_html
    assert ">—<" in today_html


def test_week_ledger_meter_handles_over_capacity_and_zero_available(env: Env) -> None:
    env.login("john")
    entry = _john_entry(env, date(2026, 11, 16))

    _set_entry_metrics(env, entry.id, project=480, non_project=0, available=480, recorded=600)
    over = _week_day_html(env.client.get("/entries?week=2026-11-16").text)
    assert "week-day-meter is-over" in over
    assert re.search(r'style="width: 100(?:\.0+)?%"', over)

    _set_entry_metrics(env, entry.id, project=300, non_project=0, available=0, recorded=300)
    zero_available = _week_day_html(env.client.get("/entries?week=2026-11-16").text)
    assert "week-day-meter is-over" in zero_available
    assert re.search(r'style="width: 100(?:\.0+)?%"', zero_available)

    _set_entry_metrics(env, entry.id, project=0, non_project=0, available=0, recorded=0)
    empty = _week_day_html(env.client.get("/entries?week=2026-11-16").text)
    assert "week-day-meter-fill" not in empty
    assert "is-over" not in empty


def test_dashboard_day_instrument_meter_legend_overtime_and_rail_hooks(env: Env) -> None:
    env.login("john")
    entry = _john_entry(env, date(2026, 11, 16))
    today = local_today()
    with env.sessions() as session:
        row = session.get(DailyEntry, entry.id)
        assert row is not None
        row.work_date = today
        row.status = "submitted"
        session.commit()
    _set_entry_metrics(
        env,
        entry.id,
        project=300,
        non_project=90,
        recorded=390,
        available=480,
        productive=390,
        unaccounted=90,
    )

    html = env.client.get("/").text
    assert '<div class="dashboard-day-sheet mb-4 today-briefing">' in html
    assert '<time class="day-sheet-date" datetime="' in html
    assert 'class="day-sheet-day" aria-hidden="true">' in html
    assert 'class="day-sheet-main">' in html
    assert 'class="needs-attention day-sheet-attention h-100"' in html
    assert '<div class="day-instrument h-100">' in html
    assert 'class="col-12 col-xl-7"' in html and 'class="col-12 col-xl-5"' in html
    assert "day-instrument-action" not in html
    assert f'href="/entries/{entry.id}"' in html
    assert '<div class="kpi-value">6.50 h</div>' in html
    assert "recorded of 8.00 h available" in html
    assert "capacity utilization" in html
    assert "81.3%" in html
    assert 'class="day-overtime"' not in html
    assert (
        'role="img" aria-label="Time allocation: 5.00 h project, 1.50 h non-project, '
        '1.50 h unaccounted."' in html
    )
    assert 'class="day-meter-segment day-meter-project" style="width: 62.5%"' in html
    assert html.count('class="day-meter-segment day-meter-nonproject" style="width: 18.75%"') == 1
    assert html.count('class="day-meter-segment day-meter-unaccounted" style="width: 18.75%"') == 1
    assert "Project 5.00 h" in html
    assert "Non-project 1.50 h" in html
    assert "Unaccounted 1.50 h" in html
    assert 'class="day-instrument-summary" data-testid="personal-summary"' in html
    assert 'class="day-meter-legend" role="list"' in html

    # History metrics are split into a primary rail and a collapsed secondary rail.
    assert 'class="metric-rail mb-3"' in html
    assert html.count('class="kpi-card col-6 col-md-4') == 6
    assert html.count('class="kpi-inline-body"') >= 6
    assert html.count('role="group" aria-label="') >= 6
    assert 'id="personal-heading"' in html
    assert 'id="personal-more-metrics"' in html
    assert html.index('id="personal-heading"') < html.index('class="metric-rail mb-3"')

    # Over capacity: overtime gets words as well as colour, and unaccounted disappears.
    _set_entry_metrics(
        env,
        entry.id,
        project=360,
        non_project=120,
        recorded=480,
        available=360,
        productive=480,
        overtime=120,
        unaccounted=0,
    )
    over = env.client.get("/").text
    assert '<span class="day-overtime">Overtime 2.00 h</span>' in over
    assert (
        'aria-label="Time allocation: 6.00 h project, 2.00 h non-project, 0.00 h unaccounted."'
        in over
    )
    assert 'class="day-meter-segment day-meter-project" style="width: 75.0%"' in over or (
        'class="day-meter-segment day-meter-project" style="width: 75%"' in over
    )
    assert 'class="day-meter-segment day-meter-nonproject" style="width: 25.0%"' in over or (
        'class="day-meter-segment day-meter-nonproject" style="width: 25%"' in over
    )
    assert 'class="day-meter-segment day-meter-unaccounted"' not in over
    assert "Unaccounted 0.00 h" in over


def test_dashboard_day_instrument_no_entry_state_for_admin(env: Env) -> None:
    env.login("admin1")
    html = env.client.get("/?personal_period=7").text
    assert 'class="tab-pane fade show active" id="tab-my-overview"' in html
    assert '<div class="day-instrument h-100">' in html
    assert "Not started" in html
    assert '<div class="kpi-value">0 h</div>' in html
    assert "recorded · available —" in html
    assert 'href="/entries/new"' in html
    assert "New daily entry" in html
    assert "day-instrument-action" not in html
    assert 'class="day-meter"' not in html
    assert 'class="day-meter-legend"' not in html
    assert "data-empty-analytics" in html
    assert "data-primary-metrics" not in html
    assert html.index("data-empty-analytics") < html.index('id="team-heading"')


def test_dashboard_tab_activation_prefers_personal_query_and_drops_team_hidden_fields(
    env: Env,
) -> None:
    env.login("admin1")
    root = env.client.get("/").text
    assert 'class="tab-pane fade show active" id="tab-team-portfolio"' in root
    assert 'class="tab-pane fade" id="tab-my-overview"' in root

    personal = env.client.get("/?personal_period=30").text
    assert 'class="tab-pane fade show active" id="tab-my-overview"' in personal
    assert 'class="tab-pane fade" id="tab-team-portfolio"' in personal

    custom = env.client.get(
        "/?personal_period=custom&personal_start_date=2026-11-01&personal_end_date=2026-11-30"
    ).text
    assert 'class="tab-pane fade show active" id="tab-my-overview"' in custom

    team = env.client.get("/?team_period=7&work_date=2026-11-16").text
    assert 'class="tab-pane fade show active" id="tab-team-portfolio"' in team
    my_overview = team.split('id="tab-my-overview"', 1)[1].split('id="tab-team-portfolio"', 1)[0]
    for team_field in (
        'name="team_period"',
        'name="work_date"',
        'name="start_date"',
        'name="end_date"',
        'name="user_id"',
        'name="project_id"',
        'name="health"',
    ):
        assert team_field not in my_overview
    # The personal filter itself is still submitted.
    assert 'name="personal_period"' in my_overview


def _add_matrix_risks(env: Env) -> None:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).order_by(Project.id))
        owner_id = session.scalar(select(User.id).where(User.username == "manager"))
        assert project_id is not None and owner_id is not None
        for (probability, impact), count in {
            (4, 4): 3,
            (1, 1): 2,
            (2, 1): 1,
            (2, 2): 4,
            (3, 2): 1,
            (4, 3): 1,
        }.items():
            score = risk_score(probability, impact)
            for index in range(count):
                session.add(
                    Risk(
                        project_id=project_id,
                        title=f"Matrix risk {probability}x{impact} #{index + 1}",
                        category="technical",
                        probability=probability,
                        impact=impact,
                        risk_score=score,
                        severity=risk_severity(score),
                        status="open",
                        identified_date=date(2026, 11, 1),
                        owner_id=owner_id,
                        created_by_id=owner_id,
                    )
                )
        session.commit()


def test_raid_matrix_renders_counts_classes_legend_and_accessible_text(env: Env) -> None:
    _add_matrix_risks(env)
    env.login("manager")
    html = env.client.get("/raid?tab=risks").text
    matrix = html.split('<table class="table table-bordered risk-matrix', 1)[1].split(
        "</table>", 1
    )[0]

    assert matrix.count("<td") == 25
    assert 'class="risk-matrix-corner">Probability ↓ / Impact →</th>' in matrix
    for number in range(1, 6):
        assert f'class="risk-matrix-axis">{number}</th>' in matrix
    assert '<div class="matrix-total">12</div>' in html

    critical_three = 'class="tone-critical is-count-3" data-count="3" data-severity="critical"'
    assert critical_three in matrix
    assert "Critical, score 16, 3 active risks" in matrix
    assert 'class="tone-gray is-count-4" data-count="4" data-severity="low"' in matrix
    assert "Low, score 4, 4 active risks" in matrix
    assert 'class="tone-gray is-count-2" data-count="2" data-severity="low"' in matrix
    assert 'class="tone-amber is-count-1" data-count="1" data-severity="medium"' in matrix
    assert "Medium, score 6, 1 active risk" in matrix
    assert 'class="tone-red is-count-1" data-count="1" data-severity="high"' in matrix
    assert 'class="tone-gray is-count-1" data-count="1" data-severity="low"' in matrix
    assert "Low, score 2, 1 active risk" in matrix

    empty = re.search(r'<td data-count="0" data-severity="[a-z]+"[^>]*>(.*?)</td>', matrix)
    assert empty is not None
    visible_empty = re.sub(r'<span class="visually-hidden">.*?</span>', "", empty.group(1))
    assert visible_empty.strip() == ""
    assert "0 active risks" in empty.group(1)

    assert 'class="risk-matrix-legend" role="list"' in html
    for label, tone in (
        ("Low", "gray"),
        ("Medium", "amber"),
        ("High", "red"),
        ("Critical", "critical"),
    ):
        assert (
            f'<span class="risk-matrix-swatch tone-{tone}" aria-hidden="true"></span>{label}'
            in html
        )
    assert (
        "Cell colour shows the severity band and printed counts show active risks in scope." in html
    )
    assert "Bands: Low ≤ 4, Medium ≤ 9, High ≤ 14, Critical above." in html
    assert (
        'class="table-responsive risk-matrix-scroll" role="region" '
        'aria-label="Risk matrix" tabindex="0"' in html
    )

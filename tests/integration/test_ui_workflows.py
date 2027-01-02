"""Integration coverage for dashboard, project picker, RAID matrix and Activity Search workflows."""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select

from app.calculations.risk import risk_score, risk_severity
from app.domain.choices import TERMINAL
from app.models import DailyEntry, Project, Risk, User
from tests.conftest import Env
from tests.integration.test_entry_workflow import entry_form


def _csrf(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_bulk_review_redirect_preserves_team_filters_and_form_hidden_fields(env: Env) -> None:
    env.login("manager")
    with env.sessions() as session:
        entry = session.scalar(
            select(DailyEntry).where(DailyEntry.archived_at.is_(None)).order_by(DailyEntry.id)
        )
        assert entry is not None
        entry_id = entry.id
    page = env.client.get("/?team_period=custom&start_date=2026-11-01&end_date=2026-11-30")
    assert 'name="team_period" value="custom"' in page.text
    assert 'name="start_date" value="2026-11-01"' in page.text
    csrf = _csrf(page.text)

    no_selection = env.client.post(
        "/dashboard/team/bulk-review",
        data={"csrf_token": csrf, "team_period": "7", "work_date": "2026-11-16", "evil": "x"},
        follow_redirects=False,
    )
    assert no_selection.status_code == 303
    location = no_selection.headers["location"]
    assert location.startswith("/?team_tab=1")
    assert "team_period=7" in location and "work_date=2026-11-16" in location
    assert "evil" not in location and location.endswith("#team-heading")

    submitted = env.client.post(
        "/dashboard/team/bulk-review",
        data={
            "csrf_token": csrf,
            "entry_ids": str(entry_id),
            "team_period": "custom",
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
        },
        follow_redirects=False,
    )
    assert submitted.status_code == 303
    assert submitted.headers["location"] == (
        "/?team_tab=1&team_period=custom&start_date=2026-11-01&end_date=2026-11-30#team-heading"
    )


def test_dashboard_empty_collapsed_and_period_visibility(env: Env) -> None:
    env.login("john")
    empty = env.client.get(
        "/?personal_period=custom&personal_start_date=2020-01-01&personal_end_date=2020-01-02"
    ).text
    assert "data-empty-analytics" in empty
    assert "No activity recorded for this period" in empty
    assert 'id="personal-effort"' not in empty
    assert "data-primary-metrics" not in empty
    assert "day-instrument-action" not in empty

    preset = env.client.get("/?personal_period=7").text
    assert 'class="col-6 col-md-3 d-none" data-period-dates="personal"' in preset
    assert 'name="personal_start_date"' in preset
    assert 'id="p-start" name="personal_start_date" value="" disabled>' in preset
    assert 'class="metric-rail mb-3"' not in preset

    custom = env.client.get(
        "/?personal_period=custom&personal_start_date=2026-11-01&personal_end_date=2026-11-30"
    ).text
    assert 'class="col-6 col-md-3" data-period-dates="personal"' in custom
    assert 'id="p-start" name="personal_start_date" value="2026-11-01">' in custom
    assert 'id="personal-more-metrics"' in custom
    assert 'id="personal-more-analytics"' in custom
    assert 'id="personal-effort"' in custom and 'id="personal-allocation"' in custom
    assert 'id="personal-effort-data"' in custom
    assert "Needs attention" in custom
    assert "data-action-kind=" in custom or "Nothing needs your attention." in custom
    assert 'data-testid="projects-today"' in custom or "Projects today" not in custom


def test_team_date_fields_visibility_and_actions(env: Env) -> None:
    env.login("admin1")
    default = env.client.get("/?team_period=7").text
    assert 'class="col-6 col-lg-3 d-none" data-period-dates="team"' in default
    assert '<option value="exact"' in default and ">Exact date</option>" in default
    assert 'class="col-6 col-lg-3 d-none" data-period-dates="exact"' in default
    assert 'id="d-work_date" name="work_date" value="" disabled>' in default
    assert 'id="d-start" name="start_date" value="" disabled>' in default
    custom = env.client.get("/?team_period=custom&start_date=2026-11-01&end_date=2026-11-30").text
    assert 'class="col-6 col-lg-3" data-period-dates="team"' in custom
    assert 'id="d-start" name="start_date" value="2026-11-01">' in custom
    assert 'id="team-needs-attention-heading"' in custom or "Needs attention" in custom
    assert 'id="team-more-analytics"' in custom
    assert 'id="chart-allocation"' in custom and 'id="chart-allocation-data"' in custom


def test_effort_combo_accessible_table_and_region_wrappers(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        projects = list(session.scalars(select(Project).order_by(Project.id).limit(2)).all())
        assert len(projects) == 2
        first, second = projects
        first.planned_effort_min = 4800
        second.planned_effort_min = 0
        session.commit()
        first_id, second_id = first.id, second.id
    detail = env.client.get(
        f"/projects/progress?project_id={first_id}&start_date=2026-11-01&end_date=2026-11-30"
    ).text
    for header in (
        "Daily hours (h)",
        "Engineer breakdown",
        "Cumulative actual (h)",
        "Estimated (h)",
        "Amber threshold",
        "Red threshold",
        "Effort status",
    ):
        assert header in detail
    assert 'aria-label="Estimated vs. actual effort &amp; daily burn data table"' in detail
    assert 'tabindex="0" role="region"' in detail
    assert "Within estimate" in detail or "Over +" in detail or "Not evaluated" in detail
    assert 'aria-label="Historical progress table"' in detail
    assert 'aria-label="Recent daily activity table"' in detail
    assert 'id="project-more-quality-charts"' in detail
    assert 'id="project-more-governance-charts"' in detail
    assert 'href="#test-quality"' in detail

    no_estimate = env.client.get(
        f"/projects/progress?project_id={second_id}&start_date=2026-11-01&end_date=2026-11-30"
    ).text
    assert "Not evaluated" in no_estimate
    assert "no effort estimate" in no_estimate.lower()


def test_project_picker_table_search_and_projects_list_signals(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        project = session.scalar(select(Project).order_by(Project.id))
        assert project is not None
        code = project.code
    page = env.client.get(f"/projects/progress?q={code}").text
    assert "data-picker-summary" in page
    assert 'data-picker-project="' in page
    assert ">Open dashboard<" not in page
    assert "No active phase" not in page
    assert "Lead" in page and "Progress" in page
    assert "pp-q" in page
    missing = env.client.get("/projects/progress?q=no-such-project-xyz").text
    assert "No projects match these filters." in missing

    listing = env.client.get("/projects").text
    assert "Progress</th>" in listing and "Lead</th>" in listing
    assert "status-inline" in listing
    chip = env.client.get("/projects?status=active&health=amber").text
    assert 'class="filter-chip"' in chip
    assert "Remove Status filter: Active" in chip
    assert "health=amber" in chip


def test_search_evidence_workspace_selection_scope_and_chips(env: Env) -> None:
    env.login("john")
    created = env.post(
        "/entries", entry_form("2026-11-20", [], leave_hours="8", day_status="on_leave")
    )
    assert created.status_code == 303
    env.login("validation-lead")
    john_id = env.user_id("john")
    page = env.client.get(f"/search/activity?work_date=2026-11-16&user_id={john_id}")
    assert page.status_code == 200
    assert 'data-entry-id="' in page.text
    assert "Select <strong>Inspect</strong> to review an entry" in page.text
    assert "filter-chip" in page.text
    assert "Remove Date filter: 2026-11-16" in page.text
    assert "Remove Engineer filter: John" in page.text
    assert 'aria-label="Inspect ' in page.text
    entry_id = int(page.text.split('data-entry-id="', 1)[1].split('"', 1)[0])
    selected = env.client.get(
        f"/search/activity?work_date=2026-11-16&user_id={john_id}&selected_entry={entry_id}"
    ).text
    assert 'aria-current="true"' in selected
    assert "is-selected" in selected
    assert "Close entry inspection" in selected
    assert "Open complete entry" in selected
    assert "data-work-project=" in selected

    with env.sessions() as session:
        other = session.scalar(
            select(DailyEntry).where(
                DailyEntry.id != entry_id,
                DailyEntry.archived_at.is_(None),
                DailyEntry.work_date == date(2026, 11, 20),
            )
        )
        assert other is not None
        other_id, other_code = other.id, other.entry_code
    out_of_scope = env.client.get(
        f"/search/activity?work_date=2026-11-16&user_id={john_id}&selected_entry={other_id}"
    ).text
    assert "Select <strong>Inspect</strong> to review an entry" in out_of_scope
    assert other_code not in out_of_scope
    invalid = env.client.get("/search/activity?selected_entry=abc").text
    assert invalid
    assert (
        "Select <strong>Inspect</strong> to review an entry" in invalid or "No activity" in invalid
    )


def test_raid_matrix_cell_links_filter_and_chip(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        project = session.scalar(select(Project).order_by(Project.id))
        owner = session.scalar(select(User).where(User.username == "manager"))
        assert project is not None and owner is not None
        score = risk_score(5, 4)
        session.add(
            Risk(
                project_id=project.id,
                title="Unique 5x4 matrix risk",
                category="technical",
                probability=5,
                impact=4,
                risk_score=score,
                severity=risk_severity(score),
                status="open",
                identified_date=date(2026, 11, 1),
                owner_id=owner.id,
                created_by_id=owner.id,
            )
        )
        session.commit()
    base = env.client.get("/raid?tab=risks").text
    assert 'class="raid-matrix-link"' in base
    assert "Filter to probability 5, impact 4:" in base
    filtered = env.client.get("/raid?tab=risks&probability=5&impact=4").text
    assert "Unique 5x4 matrix risk" in filtered
    assert "Remove Probability 5 and Impact 4 filter" in filtered
    assert "is-selected-matrix-cell" in filtered
    assert "probability=5&amp;impact=4" in filtered
    # Matrix remains the full-scope matrix, not collapsed to one cell.
    assert filtered.count('class="raid-matrix-link"') == base.count('class="raid-matrix-link"')
    # A different cell's filtered table shows only that cell's risks; the scope-wide
    # highest-scoring summary may still mention the 5x4 risk.
    other_cell = env.client.get("/raid?tab=risks&probability=1&impact=1").text
    table_parts = other_cell.split('aria-label="RAID items table"', 1)
    table = table_parts[1] if len(table_parts) > 1 else ""
    assert "Unique 5x4 matrix risk" not in table
    assert "Highest-scoring risks" in other_cell
    invalid = env.client.get("/raid?tab=risks&probability=9&impact=abc").text
    assert invalid
    assert "Remove Probability" not in invalid
    # Other quick filters render as removable chips.
    chips = env.client.get("/raid?tab=risks&overdue=yes&open=no&archived=yes").text
    assert "Remove Overdue filter: Only" in chips
    assert "Remove Archived filter: Only" in chips


def _risk(project_id: int, owner_id: int, title: str, probability: int, impact: int) -> Risk:
    score = risk_score(probability, impact)
    return Risk(
        project_id=project_id,
        title=title,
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


def _matrix_total(html: str) -> int:
    match = re.search(r'<div class="matrix-total">(\d+)</div>', html)
    assert match is not None
    return int(match.group(1))


def test_dashboard_period_markup_disables_irrelevant_dates_and_preserves_errors(env: Env) -> None:
    env.login("john")
    preset = env.client.get("/?personal_period=7").text
    assert 'id="p-start" name="personal_start_date" value="" disabled>' in preset
    assert 'id="p-end" name="personal_end_date" value="" disabled>' in preset
    assert 'class="col-6 col-md-3 d-none" data-period-dates="personal"' in preset

    custom = env.client.get(
        "/?personal_period=custom&personal_start_date=2026-11-01&personal_end_date=2026-11-30"
    ).text
    assert 'id="p-start" name="personal_start_date" value="2026-11-01">' in custom
    assert 'id="p-end" name="personal_end_date" value="2026-11-30">' in custom
    assert 'class="col-6 col-md-3" data-period-dates="personal"' in custom

    # Server preserves submitted error values and keeps the fields enabled for correction.
    reverse = env.client.get(
        "/?personal_period=custom&personal_start_date=2026-11-30&personal_end_date=2026-11-01"
    ).text
    assert 'id="p-start" name="personal_start_date" value="2026-11-30">' in reverse
    assert 'id="p-end" name="personal_end_date" value="2026-11-01">' in reverse
    assert "start date must be on or before the end" in reverse.lower()


def test_team_period_markup_exposes_exact_date_and_disables_hidden_fields(env: Env) -> None:
    env.login("admin1")
    default = env.client.get("/?team_period=7").text
    assert '<option value="exact"' in default and ">Exact date</option>" in default
    assert 'class="col-6 col-lg-3 d-none" data-period-dates="exact"' in default
    assert 'id="d-work_date" name="work_date" value="" disabled>' in default
    assert 'class="col-6 col-lg-3 d-none" data-period-dates="team"' in default
    assert 'id="d-start" name="start_date" value="" disabled>' in default

    exact = env.client.get("/?team_period=7&work_date=2026-11-16").text
    assert '<option value="exact" selected>Exact date</option>' in exact
    assert 'class="col-6 col-lg-3" data-period-dates="exact"' in exact
    assert 'id="d-work_date" name="work_date" value="2026-11-16">' in exact
    assert 'class="col-6 col-lg-3 d-none" data-period-dates="team"' in exact

    custom = env.client.get("/?team_period=custom&start_date=2026-11-01&end_date=2026-11-30").text
    assert 'class="col-6 col-lg-3 d-none" data-period-dates="exact"' in custom
    assert 'id="d-start" name="start_date" value="2026-11-01">' in custom
    assert 'id="d-end" name="end_date" value="2026-11-30">' in custom

    missing_end = env.client.get("/?team_period=custom&start_date=2026-11-01").text
    assert 'id="d-start" name="start_date" value="2026-11-01">' in missing_end
    assert 'id="d-end" name="end_date" value=""' in missing_end


def test_project_picker_search_is_not_blocked_by_required_project(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        project = session.scalar(select(Project).order_by(Project.id))
        assert project is not None
        code = project.code
    page = env.client.get("/projects/progress").text
    assert 'id="pp-q"' in page
    select_tag = page.split('id="pp-project"', 1)[1].split(">", 1)[0]
    assert "required" not in select_tag
    filtered = env.client.get(f"/projects/progress?q={code}").text
    assert f'data-picker-project="{project.id}"' in filtered


def test_empty_project_states_explain_admin_onboarding(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        for project in session.scalars(select(Project)).all():
            project.archived_at = date(2026, 11, 1)
        session.commit()
    listing = env.client.get("/projects").text
    assert "No projects are in your scope yet. An admin onboards projects." in listing
    progress = env.client.get("/projects/progress").text
    assert "No projects are in your scope yet. An admin onboards projects." in progress
    filtered = env.client.get("/projects/progress?q=none").text
    assert "No projects match these filters." in filtered


def test_raid_matrix_atomic_filters_and_scope_consistency(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        projects = list(session.scalars(select(Project).order_by(Project.id).limit(2)).all())
        assert len(projects) == 2
        first, second = projects
        admin = session.scalar(select(User).where(User.username == "admin1"))
        manager = session.scalar(select(User).where(User.username == "manager"))
        john = session.scalar(select(User).where(User.username == "john"))
        assert admin is not None and manager is not None and john is not None
        session.add_all(
            [
                _risk(first.id, manager.id, "Scoped P1 high risk", 5, 5),
                _risk(second.id, john.id, "Scoped P2 low risk", 1, 1),
            ]
        )
        session.commit()
        first_id, second_id = first.id, second.id
        first_expected = sum(
            1
            for r in session.scalars(select(Risk).where(Risk.project_id == first_id)).all()
            if r.archived_at is None and r.status not in TERMINAL["risk"]
        )

    scoped_p1 = env.client.get(f"/raid?tab=risks&project_id={first_id}").text
    scoped_p2 = env.client.get(f"/raid?tab=risks&project_id={second_id}").text
    assert _matrix_total(scoped_p1) == first_expected
    assert "Scoped P2 low risk" not in scoped_p1
    assert "Scoped P1 high risk" not in scoped_p2
    assert "Scoped P2 low risk" in scoped_p2

    # Mine scope applies to matrix counts and top risks, not just the item table.
    env.login("manager")
    mine = env.client.get("/raid?tab=risks&mine=yes").text
    assert "Scoped P1 high risk" in mine
    assert "Scoped P2 low risk" not in mine

    # A probability-only or partial invalid pair is ignored when building the table.
    env.login("admin1")
    base = env.client.get("/raid?tab=risks").text
    prob_only = env.client.get("/raid?tab=risks&probability=5").text
    assert "Remove Probability" not in prob_only
    assert "is-selected-matrix-cell" not in prob_only
    assert _matrix_total(prob_only) == _matrix_total(base)
    assert "Scoped P1 high risk" in prob_only and "Scoped P2 low risk" in prob_only

    impact_only = env.client.get("/raid?tab=risks&impact=1").text
    assert "is-selected-matrix-cell" not in impact_only
    assert "Scoped P1 high risk" in impact_only and "Scoped P2 low risk" in impact_only

    partial_invalid = env.client.get("/raid?tab=risks&probability=5&impact=abc").text
    assert "is-selected-matrix-cell" not in partial_invalid
    assert "Scoped P2 low risk" in partial_invalid

    # Highest-scoring summary stays scope-wide and unpaginated even when a cell is selected.
    cell = env.client.get("/raid?tab=risks&probability=1&impact=1").text
    summary = cell.split('<div class="matrix-summary">', 1)[1].split("</div>\n    </div>", 1)[0]
    assert "Scoped P1 high risk" in summary
    assert "is-selected-matrix-cell" in cell


def test_team_dashboard_queues_precede_analytics_and_empty_attention_message(
    env: Env, monkeypatch
) -> None:
    env.login("manager")
    page = env.client.get("/?team_period=7").text
    positions = [
        page.index('id="team-queues-heading"'),
        page.index('id="team-pending"'),
        page.index('id="team-at-risk"'),
        page.index('id="team-blockers"'),
        page.index('id="team-capacity"'),
        page.index("Trends and diagnostics"),
        page.index('id="team-charts"'),
        page.index('id="team-more-analytics"'),
        page.index('id="team-details"'),
        page.index('id="team-submission"'),
    ]
    assert positions == sorted(positions)
    for identifier in (
        "team-pending",
        "team-at-risk",
        "team-blockers",
        "team-capacity",
        "team-submission",
        "team-overdue",
        "team-health-changes",
    ):
        assert f'id="{identifier}"' in page

    from app.routes import dashboard as dashboard_routes

    original = dashboard_routes.dashboard.build_next_actions

    def empty_team(personal, team, scope="personal", **kwargs):
        if scope == "team":
            return []
        return original(personal, team, scope=scope, **kwargs)

    monkeypatch.setattr(dashboard_routes.dashboard, "build_next_actions", empty_team)
    empty = env.client.get("/?team_period=7").text
    assert 'id="team-needs-attention-heading"' in empty
    assert "Nothing needs your attention." in empty


def test_entry_form_live_region_and_inspector_scroll_regions(env: Env) -> None:
    env.login("john")
    form = env.client.get("/entries/new").text
    assert 'id="work-list" class="vstack gap-3"></div>' in form
    assert 'id="work-list-status" class="visually-hidden" role="status" aria-live="polite"' in form

    env.login("validation-lead")
    with env.sessions() as session:
        entry = session.scalar(
            select(DailyEntry).where(DailyEntry.archived_at.is_(None)).order_by(DailyEntry.id)
        )
        assert entry is not None
        entry_id = entry.id
    selected = env.client.get(f"/search/activity?selected_entry={entry_id}").text
    if "Test metrics for " in selected:
        assert (
            'class="table-responsive responsive-table-scroll mt-1" tabindex="0" role="region"'
            in selected
        )
        assert 'aria-label="Test metrics for WT-' in selected


def test_sidebar_labels_getting_started_and_empty_analytics_action(env: Env) -> None:
    env.login("john")
    home = env.client.get("/").text
    assert "Daily entries" in home
    assert "My Daily Activity" not in home
    assert "Risks and Actions" in home
    assert 'id="first-steps"' in home
    assert home.index('id="first-steps"') < home.index('id="personal-analytics-heading"')
    assert "Daily Tracker is where you record your workday and track team capacity." in home
    assert home.count('id="first-steps"') == 1

    empty = env.client.get(
        "/?personal_period=custom&personal_start_date=2020-01-01&personal_end_date=2020-01-02"
    ).text
    assert "Start today" in empty and "entry</a>" in empty
    assert 'href="/entries/new"' in empty or re.search(r'href="/entries/\d+">', empty)

    env.login("admin1")
    admin_home = env.client.get("/").text
    assert "Project progress" in admin_home
    assert "Project Dashboard" not in admin_home
    assert "Requests to approve" in admin_home
    assert "Dashboard" in admin_home
    projects_page = env.client.get("/projects/progress").text
    assert '<h1 class="h2 mb-1">Project progress</h1>' in projects_page
    assert "Project progress" in projects_page

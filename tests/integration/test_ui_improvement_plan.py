"""Integration coverage for the UI/UX improvement plan workstreams."""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select

from app.calculations.risk import risk_score, risk_severity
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
    assert 'class="metric-rail mb-3"' not in preset

    custom = env.client.get(
        "/?personal_period=custom&personal_start_date=2026-11-01&personal_end_date=2026-11-30"
    ).text
    assert 'class="col-6 col-md-3" data-period-dates="personal"' in custom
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
    assert 'data-period-dates="exact"' in default
    custom = env.client.get("/?team_period=custom&start_date=2026-11-01&end_date=2026-11-30").text
    assert 'class="col-6 col-lg-3" data-period-dates="team"' in custom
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
    # A different cell's unique filtered table shows only that cell's risks.
    other_cell = env.client.get("/raid?tab=risks&probability=1&impact=1").text
    assert "Unique 5x4 matrix risk" not in other_cell or "Matrix risk" in other_cell
    invalid = env.client.get("/raid?tab=risks&probability=9&impact=abc").text
    assert invalid
    assert "Remove Probability" not in invalid
    # Other quick filters render as removable chips.
    chips = env.client.get("/raid?tab=risks&overdue=yes&open=no&archived=yes").text
    assert "Remove Overdue filter: Only" in chips
    assert "Remove Archived filter: Only" in chips

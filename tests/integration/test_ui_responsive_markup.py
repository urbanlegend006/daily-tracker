"""Server-rendered markup checks for the responsive data layouts (Priority A)."""

from __future__ import annotations

from sqlalchemy import select

from app.models import DailyEntry, User
from tests.conftest import Env


def test_personal_dashboard_has_kpi_nowrap_hooks_and_keeps_unit_class(env: Env) -> None:
    env.login("john")
    html = env.client.get(
        "/?personal_period=custom&personal_start_date=2026-11-01&personal_end_date=2026-11-30"
    ).text
    assert "kpi-value-nowrap" in html
    assert "kpi-inline-body" in html
    assert 'class="kpi-value kpi-value-unit"' in html
    assert 'class="kpi-value"' in html
    assert "kpi-card" in html
    assert "responsive-table-scroll" in html
    assert "responsive-scroll-hint" in html


def test_team_dashboard_keeps_over_capacity_readable_with_wrap_hook(env: Env) -> None:
    env.login("admin1")
    html = env.client.get("/?team_period=7&work_date=2026-11-16").text
    assert "team-kpi-grid" in html
    assert "Over capacity" in html
    assert "affected" in html
    assert 'id="team-dashboard"' in html
    assert 'id="tab-team-portfolio"' in html
    assert 'id="tab-my-overview"' in html


def test_high_density_tables_keep_headers_and_gain_scroll_hooks(env: Env) -> None:
    env.login("admin1")
    cases = [
        (
            "/projects",
            "responsive-table-projects",
            ["Code", "Name", "Status", "Health", "Start", "Planned end"],
            "Projects table",
        ),
        (
            "/followups",
            "responsive-table-followups",
            [
                "Summary",
                "Project",
                "Engineer · date",
                "Affected",
                "Review owner",
                "Due",
                "Status",
                "Priority",
            ],
            "Failed-test follow-ups table",
        ),
        (
            "/reports",
            "responsive-table-reports",
            ["Dataset", "Contents", "Supported filters", "Export"],
            "Reports and CSV exports table",
        ),
    ]
    for path, table_class, headers, label in cases:
        html = env.client.get(path).text
        assert "responsive-table-scroll" in html, path
        assert table_class in html, path
        assert 'class="table-responsive responsive-table-scroll' in html, path
        assert 'role="region"' in html, path
        assert f'aria-label="{label}"' in html, path
        assert 'tabindex="0"' in html, path
        assert "Swipe horizontally to see all columns" in html, path
        assert "responsive-scroll-hint d-md-none" in html, path
        assert "data-responsive-scroll-hint" in html, path
        assert "table-responsive" in html, path
        header = html.split("</thead>", 1)[0]
        for heading in headers:
            assert heading in header, (path, heading)
        body = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        assert "<tr" in body and "<td" in body, path


def test_entry_form_copy_panel_uses_scoped_compact_class(env: Env) -> None:
    env.login("john")
    html = env.client.get("/entries/new?work_date=2026-11-30").text
    assert "entry-form-copy" in html
    assert 'class="entry-copy-form entry-form-copy card card-body mb-3"' in html
    assert "entry-form-copy-fields" in html
    assert "entry-form-copy-actions" in html
    assert 'aria-label="Copy a previous entry"' in html
    assert 'for="copy-source"' in html
    assert 'for="copy-date"' in html
    assert 'id="copy-source"' in html
    assert 'name="source_id"' in html
    assert 'id="copy-date"' in html
    assert 'name="work_date"' in html
    assert "Copy into new draft" in html
    assert "Repeat same weekday last week" in html
    assert 'action="/entries/copy"' in html

    entry_id = env.session().scalar(
        select(DailyEntry.id)
        .join(User, DailyEntry.user_id == User.id)
        .where(User.username == "john")
        .order_by(DailyEntry.id)
        .limit(1)
    )
    assert entry_id is not None
    detail = env.client.get(f"/entries/{entry_id}").text
    assert "entry-copy-form" in detail
    assert "entry-form-copy" not in detail
    assert 'id="copy-to"' in detail


def test_dashboard_and_entry_layouts_prevent_overflow_and_clipping(env: Env) -> None:
    responsive_css = env.client.get("/static/css/responsive.css").text
    assert ".app-main .dashboard-disclosure" in responsive_css
    assert "overflow-x: hidden;" in responsive_css

    env.login("john")
    dash = env.client.get(
        "/?personal_period=custom&personal_start_date=2026-11-01&personal_end_date=2026-11-30"
    ).text
    assert "col-6 col-md-4" in dash
    assert "btn-sm btn-outline-primary px-3" in dash

    week = env.client.get("/entries?week=today").text
    assert 'aria-label="Week navigation"' in week

    new_entry = env.client.get("/entries/new?work_date=2026-11-30").text
    assert "max-height: calc(100vh - 5rem);" in new_entry
    assert 'id="totals-panel" class="overflow-auto flex-grow-1"' in new_entry

    entry_id = env.session().scalar(
        select(DailyEntry.id)
        .join(User, DailyEntry.user_id == User.id)
        .where(User.username == "john")
        .order_by(DailyEntry.id)
        .limit(1)
    )
    assert entry_id is not None
    detail = env.client.get(f"/entries/{entry_id}").text
    assert 'class="position-sticky" style="top: 4.75rem;"' in detail
    assert "summary-list mb-0 pe-3" in detail

    env.login("admin1")
    team_html = env.client.get("/?team_period=7&work_date=2026-11-16").text
    assert "max-height: 24rem;" in team_html
    assert 'class="num pe-3">Missed workdays' in team_html
    assert "data-select-all-submit" in team_html

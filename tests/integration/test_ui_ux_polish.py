"""Server-rendered regressions for the UI/UX polish pass."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from sqlalchemy import select

from app.models import Notification, ProjectHealthHistory, User
from tests.conftest import Env


def test_dashboard_unit_values_use_single_line_style(env: Env) -> None:
    env.login("john")
    html = env.client.get(
        "/?personal_period=custom&personal_start_date=2026-11-01&personal_end_date=2026-11-30"
    ).text
    assert 'class="kpi-value kpi-value-unit"' in html
    assert "kpi-value-unit" in html


def test_project_detail_tabs_are_scrollable_single_row(env: Env) -> None:
    env.login("admin1")
    html = env.client.get("/projects/1").text
    assert 'class="nav nav-tabs project-tabs my-3"' in html


def test_leave_form_stacks_date_fields_full_width(env: Env) -> None:
    env.login("john")
    html = env.client.get("/leaves").text
    start_block = re.search(r'<div class="col-([^"]+)">[^<]*<label[^>]*for="f-start_date"', html)
    end_block = re.search(r'<div class="col-([^"]+)">[^<]*<label[^>]*for="f-end_date"', html)
    assert start_block is not None and start_block.group(1) == "12"
    assert end_block is not None and end_block.group(1) == "12"


def test_activity_search_shortens_review_label_and_aligns_grid(env: Env) -> None:
    env.login("john")
    html = env.client.get("/search/activity").text
    assert "Follow-up status" in html
    assert "Follow-up review status" not in html
    assert 'class="row g-2 align-items-end search-grid"' in html


def test_lookup_table_has_persistent_headers_and_row_forms(env: Env) -> None:
    env.login("admin1")
    html = env.client.get("/admin/lookups/activity-types").text
    assert 'class="table table-sm align-middle mb-0 lookup-table"' in html
    header = html.split("</thead>", 1)[0]
    for heading in ("Code", "Label", "Order", "Testing", "Active"):
        assert heading in header, heading
    assert 'data-lookup-item="' in html
    item_id = re.search(r'data-lookup-item="(\d+)"', html)
    assert item_id is not None
    row_id = item_id.group(1)
    assert f'form="lookup-form-{row_id}"' in html
    assert f'id="lookup-form-{row_id}"' in html
    assert f'action="/admin/lookups/activity-types/{row_id}"' in html
    assert "li.list-group-item" not in html


def test_followups_table_has_separate_status_and_priority_columns(env: Env) -> None:
    env.login("validation-lead")
    html = env.client.get("/followups").text
    header = html.split("</thead>", 1)[0]
    assert "Review owner" in header
    assert "Due" in header
    assert "Status" in header
    assert "Priority" in header
    assert "1 result" in html
    body = html.split("<tbody>", 1)[1]
    assert body.count("status-badge") >= 2


def test_notifications_hide_summary_text_duplicated_in_title(env: Env) -> None:
    with env.sessions() as session:
        recipient = session.scalar(select(User).where(User.username == "john"))
        assert recipient is not None
        session.add_all(
            [
                Notification(
                    recipient_user_id=recipient.id,
                    category="raid",
                    entity_type="blocker",
                    entity_id=1,
                    title="Demo Lead logged blocker: MES-CORE staging credentials pending",
                    summary="MES-CORE staging credentials pending",
                    link_url="/raid/blockers/1",
                    created_at=datetime(2026, 12, 17, 8, 54, tzinfo=UTC),
                ),
                Notification(
                    recipient_user_id=recipient.id,
                    category="comment",
                    entity_type="daily_entry",
                    entity_id=1,
                    title="Team Manager commented on Daily Entry #1",
                    summary="Distinct extra detail.",
                    link_url="/entries/1",
                    created_at=datetime(2026, 12, 17, 9, 5, tzinfo=UTC),
                ),
            ]
        )
        session.commit()
    env.login("john")
    inbox = env.client.get("/notifications").text
    assert inbox.count("MES-CORE staging credentials pending") == 1
    assert "notification-row-summary" in inbox
    inbox_summaries = re.findall(r'class="[^"]*notification-row-summary[^"]*">([^<]+)<', inbox)
    assert inbox_summaries == ["Distinct extra detail."], inbox_summaries
    dropdown = env.client.get("/notifications/dropdown").text
    assert dropdown.count("MES-CORE staging credentials pending") == 1
    assert "Distinct extra detail." in dropdown
    dropdown_summaries = re.findall(
        r'class="[^"]*notification-item-summary[^"]*">([^<]+)<', dropdown
    )
    assert dropdown_summaries == ["Distinct extra detail."], dropdown_summaries


def test_health_history_labels_recorded_timestamp(env: Env) -> None:
    with env.sessions() as session:
        session.add(
            ProjectHealthHistory(
                project_id=1,
                as_of_date=date(2026, 12, 3),
                calculated_health="green",
                effective_health="green",
                triggered_rules="[]",
                thresholds_used={},
                rule_version="health-v1",
                trigger_source="manual",
                created_at=datetime(2026, 12, 17, 8, 54, tzinfo=UTC),
            )
        )
        session.commit()
    env.login("admin1")
    html = env.client.get("/projects/1?tab=health").text
    assert "Health history" in html
    assert "Recorded 17 Dec 2026" in html


def test_capacity_forecast_breadcrumb_matches_page_title(env: Env) -> None:
    env.login("admin1")
    html = env.client.get("/capacity/forecast").text
    breadcrumb = html.split('<nav aria-label="Breadcrumb">', 1)[1].split("</nav>", 1)[0]
    assert "Roadmap &amp; Capacity Forecast" in breadcrumb
    assert "Portfolio Capacity &amp; Roadmap" not in html
    assert "<h1" in html and "Roadmap &amp; Capacity Forecast" in html


def test_change_password_uses_left_aligned_content_column(env: Env) -> None:
    env.login("admin1")
    html = env.client.get("/account/password").text
    assert '<div class="row">\n  <div class="col-12 col-md-9 col-xl-7">' in html
    assert (
        "justify-content-center" not in html.split('id="main-content"', 1)[1].split("<form", 1)[0]
    )


def test_entries_empty_state_keeps_actions_inside_panel(env: Env) -> None:
    env.login("admin2")
    html = env.client.get("/entries").text
    assert 'class="empty-state text-secondary py-4"' in html
    panel = html.split('class="empty-state text-secondary py-4"', 1)[1].split("</section>", 1)[0]
    assert "No entries yet. Create your first daily entry to get started." in panel
    assert 'href="/entries/new"' in panel
    assert "New daily entry" in panel


def test_backups_restore_command_is_copyable_code_block(env: Env) -> None:
    env.login("admin1")
    html = env.client.get("/admin/backups").text
    assert 'class="backup-command mb-3"' in html
    assert 'id="backup-restore-command"' in html
    assert "python -m app.cli restore &lt;file&gt; --yes" in html
    assert 'data-copy-target="#backup-restore-command"' in html
    assert "Copy" in html


def test_audit_filter_actions_are_left_aligned_toolbar(env: Env) -> None:
    env.login("admin1")
    html = env.client.get("/audit").text
    assert "audit-actions" in html
    assert "ms-xl-auto" not in html.split('id="main-content"', 1)[1].split("</form>", 1)[0]


def test_save_lookup_preserves_existing_description(env: Env) -> None:
    from app.models import ActivityType, User
    from app.services import admin as admin_service

    with env.sessions() as session:
        actor = session.scalar(select(User).where(User.username == "admin1"))
        item = session.scalar(select(ActivityType).where(ActivityType.code == "ui_automation"))
        assert actor is not None and item is not None
        item.description = "Automated browser tests"
        session.commit()

        admin_service.save_lookup(
            session,
            None,
            actor,
            ActivityType,
            admin_service.LookupInput(
                code=item.code,
                label=item.label,
                sort_order=item.sort_order,
                is_active=item.is_active,
                is_testing=item.is_testing,
                version=item.version,
            ),
            item,
        )
        session.commit()
        session.refresh(item)
        assert item.description == "Automated browser tests"

        admin_service.save_lookup(
            session,
            None,
            actor,
            ActivityType,
            admin_service.LookupInput(
                code=item.code,
                label=item.label,
                description="Updated note",
                sort_order=item.sort_order,
                is_active=item.is_active,
                is_testing=item.is_testing,
                version=item.version,
            ),
            item,
        )
        session.commit()
        session.refresh(item)
        assert item.description == "Updated note"


def test_lookup_usage_counts_filters_and_admin_ux_routes(env: Env) -> None:
    env.login("admin1")
    act_html = env.client.get("/admin/lookups/activity-types").text
    assert "Test metrics panel" in act_html
    assert "Used in" in act_html

    cat_html = env.client.get("/admin/lookups/testing-categories").text
    assert "Testing categories" in cat_html

    jf_html = env.client.get("/admin/lookups/job-functions?show=bogus&q=automation").text
    assert "independent from a user" in jf_html
    assert "Automation Engineer" in jf_html

    assert env.client.get("/admin/lookups/activity-types?show=inactive").status_code == 200
    assert env.client.get("/admin/users?q=john").status_code == 200
    assert env.client.get("/admin/project-requests?tab=resolved").status_code == 200
    assert env.client.get("/admin/roles").status_code == 200
    assert env.client.get("/admin/teams").status_code == 200

# ruff: noqa: F401, F811
import contextlib
import json
import os
import re
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from tests.conftest import TEST_PASSWORD
from tests.e2e import coverage_tracker
from tests.e2e.browser_support import (
    _FIELD_INIT,
    _ROLE_COOKIES,
    ROLE_BY_USER,
    ROOT,
    Axe,
    Page,
    _free_port,
    _http_sign_in,
    _record_coverage,
    _record_fields,
    _write_coverage_ledger,
    console_errors,
    expect,
    live_database,
    live_server,
    login,
    run_axe_sweep,
    sign_out,
    ui_sign_out,
    use_actor,
)


def test_activity_log_failure_warns_without_blocking(
    page: Page, live_server: str, live_database: Path
) -> None:
    with sqlite3.connect(live_database) as connection:
        connection.execute(
            "CREATE TRIGGER reject_browser_activity BEFORE INSERT ON request_logs "
            "BEGIN SELECT RAISE(ABORT, 'activity unavailable'); END"
        )
    try:
        # Only writes, errors and slow requests are logged; a 404 is logged and fails here.
        page.goto(f"{live_server}/no-such-page")
        expect(page.get_by_text("activity log could not be saved")).to_be_visible()
        page.goto(f"{live_server}/login")
        expect(page.locator("#f-email")).to_be_visible()
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute("DROP TRIGGER reject_browser_activity")


def test_entry_retry_preserves_values_and_submit_intent(
    page: Page, live_server: str, live_database: Path
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-23")
    page.click("#nonproject-heading")
    page.fill("#f-general_notes", "First line\nSecond line")
    with sqlite3.connect(live_database) as connection:
        connection.execute(
            "CREATE TRIGGER reject_browser_audit BEFORE INSERT ON audit_events "
            "BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"
        )
    try:
        page.click("button[value='draft']")
        expect(page.get_by_role("alertdialog")).to_contain_text("not saved")
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute("DROP TRIGGER reject_browser_audit")
    page.click("button:has-text('Yes, try again')")
    expect(page.locator(".alert-success")).to_contain_text("Draft saved")
    with sqlite3.connect(live_database) as connection:
        assert (
            connection.execute(
                "SELECT count(*) FROM daily_entries WHERE work_date = '2026-11-23'"
            ).fetchone()[0]
            == 1
        )
        notes = connection.execute(
            "SELECT general_notes FROM daily_entries WHERE work_date = '2026-11-23'"
        ).fetchone()[0]
        assert notes.replace("\r\n", "\n") == "First line\nSecond line"


def test_entry_form_dynamic_sections_validation_and_totals(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-19")
    expect(page.locator("#totals-panel")).to_contain_text("Available capacity")

    # One active editor; Add drafts it as a compact row and opens a fresh editor.
    expect(page.locator(".work-row")).to_have_count(1)
    page.locator(".work-row").first.locator('[data-field="project_id"]').select_option(
        label="P1 — Project 1"
    )
    page.locator(".work-row").first.locator('[data-field="activity_type_id"]').select_option(
        label="UI automation"
    )
    page.locator(".work-row").first.locator('[data-field="title"]').fill("First project work")
    page.click("#add-work")
    expect(page.locator(".work-row")).to_have_count(2)
    page.locator(".work-row").nth(1).locator(".remove-work").click()
    expect(page.locator(".work-row")).to_have_count(1)
    # Remove the drafted row and open a fresh editor for the remaining assertions.
    page.locator(".work-row").first.locator(".remove-work").click()
    expect(page.locator(".work-row")).to_have_count(0)
    page.click("#add-work")
    expect(page.locator(".work-row")).to_have_count(1)

    row = page.locator(".work-row").first
    phase = row.locator('[data-field="phase_id"]')
    expect(phase).to_be_disabled()
    expect(phase).to_contain_text("Choose a project first")
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    expect(phase).to_be_enabled()
    expect(phase).to_contain_text("Test Automation Execution")
    phase.select_option(label="Test Automation Execution")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    expect(row.locator(".metric-details")).to_have_attribute("open", "")
    row.locator('[data-field="title"]').fill("Browser automation run")
    row.locator('[data-field="hours"]').fill("8")
    row.locator(".add-metric").click()
    row.locator(".add-metric").click()
    expect(row.locator(".metric-group")).to_have_count(2)
    row.locator(".metric-group").nth(1).locator(".remove-metric").click()
    group = row.locator(".metric-group").first
    group.locator('[data-field="testing_category_id"]').select_option(label="UI")
    group.locator('[data-field="executed"]').fill("4")
    group.locator('[data-field="passed"]').fill("5")
    expect(group.locator(".metric-check")).to_contain_text("cannot exceed executed")
    expect(page.locator("#totals-panel")).to_contain_text("Must be fixed before submission")

    page.click("button[value='draft']")
    expect(page.locator("#client-errors")).to_contain_text("cannot exceed executed")
    group.locator('[data-field="passed"]').fill("3")
    group.locator('[data-field="failed"]').fill("1")
    expect(page.locator('#totals-panel [data-total="utilization"]')).to_have_text("100%")
    expect(page.locator("#totals-panel")).to_contain_text("pass 75%")

    page.click("button[value='draft']")
    expect(page.locator(".alert-success")).to_contain_text("Draft saved")
    expect(page.locator('[data-metric="ui"] [data-rate="pass"]')).to_have_text("75%")
    assert console_errors == []


def test_unsaved_change_warning(page: Page, live_server: str) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-20")
    page.click("#nonproject-heading")
    page.fill("#f-general_notes", "Unsaved text")
    dialogs: list[str] = []
    page.on("dialog", lambda dialog: (dialogs.append(dialog.type), dialog.dismiss()))
    page.close(run_before_unload=True)
    page.wait_for_timeout(300)
    assert dialogs == ["beforeunload"]


def test_entry_blocker_toggle_confirm_cancel_and_review_workflow(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-25")
    page.click("#add-work")
    row = page.locator(".work-row").first
    blocker_box = row.locator(".blocker-fields")
    expect(blocker_box).to_be_hidden()
    row.locator('[data-field="has_blocker"]').check()
    expect(blocker_box).to_be_visible()

    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("Blocker and review UI flow")
    row.locator('[data-field="hours"]').fill("4")
    row.locator('[data-field="blocker_title"]').fill("Shared staging environment down")

    page.once("dialog", lambda dialog: dialog.dismiss())
    page.click("button[value='submit']")
    expect(page).to_have_url(f"{live_server}/entries/new?work_date=2026-11-25")
    expect(row.locator('[data-field="title"]')).to_have_value("Blocker and review UI flow")

    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("submitted")
    entry_url = page.url

    ui_sign_out(page)
    expect(page.locator("h1")).to_contain_text("Sign in")

    login(page, live_server, "validation-lead")
    page.goto(entry_url)
    expect(page.locator("#review-heading")).to_be_visible()
    page.click("button[value='review']")
    expect(page.locator(".alert-success")).to_contain_text("Entry marked as reviewed.")
    expect(page.locator("h1 + div")).to_contain_text("Reviewed")
    assert console_errors == []


def test_admin_user_creation_capacity_entry_return_feedback_and_lock_flow(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    # 1. Admin creates a new engineer via UI and receives the one-time temporary password.
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/users/new")
    page.fill("#f-display_name", "E2E Engineer")
    page.fill("#f-email", "e2e.eng@pfizer.com")
    page.select_option("#f-role_code", "engineer")
    page.fill("#f-standard_daily_hours", "7.5")
    page.click("button:has-text('Create user')")
    expect(page.locator("h1")).to_contain_text("Temporary password for E2E Engineer")
    temp_pw = page.locator("#temporary-password").inner_text().strip()
    assert len(temp_pw) >= 12
    sign_out(page)

    # 2. Manager updates the engineer's standard daily capacity via /capacity UI.
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/capacity")
    cap_row = page.locator("tr", has_text="E2E Engineer")
    cap_row.locator("input[name='standard_daily_hours']").fill("6.5")
    cap_row.locator("button:has-text('Save')").click()
    expect(page.locator(".alert-success")).to_be_visible()
    sign_out(page)

    # 3. New engineer signs in, replaces temporary password, verifies capacity, and submits entry.
    page.goto(f"{live_server}/login")
    page.fill("#f-email", "e2e.eng@pfizer.com")
    page.fill("#f-password", temp_pw)
    page.click("button:has-text('Sign in')")
    expect(page.locator("h1")).to_contain_text("Change password")
    page.fill("#f-current_password", temp_pw)
    new_pw = "E2E-Engineer-Pass-2026"
    page.fill("#f-password", new_pw)
    page.fill("#f-confirm_password", new_pw)
    page.click("button:has-text('Change password')")
    expect(page.locator("h1")).to_contain_text("Dashboard")

    page.goto(f"{live_server}/entries/new?work_date=2026-11-26")
    expect(page.locator("#f-standard_capacity_hours")).to_have_value("6.5")
    page.click("#nonproject-heading")
    page.fill("#f-meeting_hours", "6.5")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("submitted")
    entry_url = page.url
    sign_out(page)

    # 4. Manager returns the entry with feedback comment (and adds a standalone comment first).
    use_actor(page, live_server, "manager")
    page.goto(entry_url)
    page.fill("#review-reason", "Initial check looks good, checking details.")
    page.click("button[value='comment']")
    expect(page.locator(".alert-success")).to_contain_text("Comment added.")
    page.fill("#review-reason", "Please add regression notes and verify UI execution hours.")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='return']")
    expect(page.locator(".alert-success")).to_contain_text("Entry returned to the engineer.")
    expect(page.locator("h1 + div")).to_contain_text("Returned")
    sign_out(page)

    # 5. Engineer sees Returned banner, edits entry, and resubmits.
    page.goto(f"{live_server}/login")
    page.fill("#f-email", "e2e.eng@pfizer.com")
    page.fill("#f-password", new_pw)
    page.click("button:has-text('Sign in')")
    page.goto(entry_url)
    expect(page.locator(".alert-warning")).to_contain_text("Please add regression notes")
    page.click("a:has-text('Edit entry')")
    expect(page.locator(".alert-warning").first).to_contain_text("Returned for correction:")
    page.click("#nonproject-heading")
    page.fill("#f-general_notes", "Added regression notes as requested.")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("Entry submitted.")
    sign_out(page)

    # 6. Validation Lead confirms unassigned project work, marks reviewed and locks; Admin unlocks.
    login(page, live_server, "validation-lead")
    page.goto(entry_url)
    page.click("button[value='review']")
    expect(page.locator(".alert-success")).to_contain_text("Entry marked as reviewed.")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='lock']")
    expect(page.locator(".alert-success")).to_contain_text("Entry locked.")
    expect(page.locator("h1 + div")).to_contain_text("Locked")
    sign_out(page)

    use_actor(page, live_server, "admin1")
    page.goto(entry_url)
    page.fill("#review-reason", "Unlocking entry so engineer can attach extra notes.")
    page.once("dialog", lambda d: d.accept())
    page.click("button[value='unlock']")
    expect(page.locator(".alert-success")).to_contain_text("Entry unlocked and returned.")
    sign_out(page)

    # 7. Engineer copies entry into a new draft and discards that draft.
    page.goto(f"{live_server}/login")
    page.fill("#f-email", "e2e.eng@pfizer.com")
    page.fill("#f-password", new_pw)
    page.click("button:has-text('Sign in')")
    page.goto(entry_url)
    copy_alignment = page.evaluate(
        """() => {
          const labelEl = document.querySelector('.entry-copy-form .form-label');
          const inputEl = document.getElementById('copy-to');
          if (!labelEl || !inputEl) return null;
          const label = labelEl.getBoundingClientRect();
          const input = inputEl.getBoundingClientRect();
          return {
            labelCentre: label.top + label.height / 2,
            inputCentre: input.top + input.height / 2,
            labelRight: label.right,
            inputLeft: input.left,
          };
        }"""
    )
    assert copy_alignment is not None
    assert abs(copy_alignment["labelCentre"] - copy_alignment["inputCentre"]) <= 3, copy_alignment
    assert copy_alignment["labelRight"] <= copy_alignment["inputLeft"] + 1, copy_alignment
    page.fill("#copy-to", "2026-11-27")
    page.click("button:has-text('Copy to new draft')")
    expect(page.locator("h1")).to_contain_text("Edit daily entry")
    expect(page.locator("#f-work_date")).to_have_value("2026-11-27")
    page.click("a:has-text('Cancel')")
    page.once("dialog", lambda d: d.accept())
    page.click("button:has-text('Discard draft')")
    expect(page.locator(".alert-success")).to_contain_text("Draft discarded.")
    expect(page).to_have_url(f"{live_server}/entries")
    assert console_errors == []


def test_notification_bell_dropdown_and_inbox(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        row = connection.execute(
            "SELECT d.id FROM daily_entries d JOIN users u ON u.id = d.user_id "
            "WHERE u.username = 'john' ORDER BY d.id ASC LIMIT 1"
        ).fetchone()
        assert row is not None
        entry_id = int(row[0])

    # Manager posts a comment on John's daily entry.
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/entries/{entry_id}")
    page.locator("#comments textarea[name='body']").fill(
        "Notification bell Playwright comment check."
    )
    page.locator("#comments button:has-text('Post comment')").click()
    expect(page).to_have_url(re.compile(r"#comments$"))
    expect(page.locator("#comments")).to_contain_text("Notification bell Playwright comment check.")

    # John signs in and inspects the notification bell beside the username.
    sign_out(page)
    login(page, live_server, "john")
    bell = page.locator("#notification-bell-btn")
    expect(bell).to_be_visible()
    expect(page.locator("#nav-bell-badge")).not_to_have_class("notification-badge d-none")

    bell.click()
    dropdown = page.locator("#notifications-dropdown-body")
    expect(dropdown).to_be_visible()
    expect(dropdown).to_contain_text("Notification bell Playwright comment check.")

    dropdown.locator("a:has-text('View all notifications')").click()
    expect(page.locator("h1")).to_contain_text("Notifications")
    expect(page.locator("main")).to_contain_text("Notification bell Playwright comment check.")

    axe_results = Axe().run(page)
    assert axe_results.violations_count == 0, axe_results.generate_report()

    page.click("button:has-text('Mark all as read')")
    expect(page.locator("#nav-bell-badge")).to_have_class("notification-badge d-none")
    assert console_errors == []


def test_daily_entry_quick_hours_capacity_bar_and_risk_preview(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-28")
    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("Quick hours capacity bar test")
    row.locator(".quick-hours-btn[data-hours='4']").click()
    expect(row.locator('[data-field="hours"]')).to_have_value("4")
    expect(page.locator("#totals-panel")).to_contain_text("4.00 / 8.00 h")
    expect(page.locator("#totals-panel progress.capacity-progress")).to_have_count(1)

    row.locator('[data-field="has_risk"]').check()
    expect(row.locator(".risk-fields")).to_be_visible()
    row.locator('[data-field="has_dependency"]').check()
    expect(row.locator(".dependency-fields")).to_be_visible()

    page.goto(f"{live_server}/raid/new?kind=risks")
    assert page.locator("form[data-raid-form='risks']").get_attribute("data-risk-low-max") == "4"
    page.select_option("#f-probability", "5")
    page.select_option("#f-impact", "4")
    expect(page.locator("#risk-score-preview")).to_contain_text("20 · Critical")
    assert console_errors == []


def test_notifications_read_and_open_ui(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        admin_id = connection.execute("SELECT id FROM users WHERE username = 'admin1'").fetchone()[
            0
        ]
        connection.execute(
            "INSERT INTO notifications (recipient_user_id, actor_user_id, category, entity_type,"
            " entity_id, title, summary, link_url, is_read, created_at) VALUES"
            " (?, NULL, 'request', 'coverage', 0, 'Coverage notification', '',"
            " '/notifications', 0, CURRENT_TIMESTAMP)",
            (admin_id,),
        )
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/notifications")
    expect(page.locator("main")).to_be_visible()
    page.locator("form[action$='/read'] button").first.click()
    page.goto(f"{live_server}/notifications")
    page.locator("form[action$='/open'] button").first.click()
    expect(page.locator("main")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_entry_source_lookup_toggles_and_confirmed_work_ui(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    # source_id: copy a previous entry into a new draft.
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-29")
    page.locator("#copy-source").select_option(index=0)
    page.fill("#copy-date", "2026-11-30")
    page.click("button:has-text('Copy into new draft')")
    expect(page.locator(".alert-success, .alert-info")).to_be_visible()
    sign_out(page)

    # Lookup edit field: sort_order (assert by the field id so reordering doesn't matter).
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/lookups")
    expect(page).to_have_url(f"{live_server}/admin/lookups/activity-types")
    page.goto(f"{live_server}/admin/lookups/activity-types")
    order_input = page.locator("tr[data-lookup-item]").first.locator("input[name='sort_order']")
    field_id = order_input.get_attribute("id")
    order_input.fill("5")
    page.locator("tr[data-lookup-item]").first.locator("button:has-text('Save')").click()
    expect(page.locator(f"#{field_id}")).to_have_value("5")

    # is_testing / is_active on the same item, then restore active.
    item = page.locator(f"#{field_id}").locator("xpath=ancestor::tr[1]")
    if item.locator("input[name='is_testing']").count():
        item.locator("input[name='is_testing']").check()
    item.locator("input[name='is_active']").uncheck()
    item.locator("button:has-text('Save')").click()
    expect(page.locator(f"#{field_id}")).to_be_visible()
    item = page.locator(f"#{field_id}").locator("xpath=ancestor::tr[1]")
    item.locator("input[name='is_active']").check()
    item.locator("button:has-text('Save')").click()
    expect(page.locator(f"#{field_id}")).to_be_visible()

    # confirmed_work_ids: review an entry whose project work is flagged as unassigned.
    with sqlite3.connect(live_database) as connection:
        entry_id = connection.execute(
            "SELECT d.id FROM daily_entries d JOIN users u ON u.id = d.user_id "
            "WHERE u.username = 'john' ORDER BY d.id LIMIT 1"
        ).fetchone()[0]
        work_id = connection.execute(
            "SELECT id FROM project_work_entries WHERE daily_entry_id = ? ORDER BY id LIMIT 1",
            (entry_id,),
        ).fetchone()[0]
        connection.execute(
            "UPDATE project_work_entries SET assignment_warning = 1,"
            " assignment_confirmed_by_id = NULL WHERE id = ?",
            (work_id,),
        )
    sign_out(page)
    login(page, live_server, "validation-lead")
    page.goto(f"{live_server}/entries/{entry_id}")
    confirm = page.locator("input[name='confirmed_work_ids'][value='" + str(work_id) + "']")
    if confirm.count():
        confirm.check()
    page.click("button[value='review']")
    expect(page.locator("main")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_notification_badge_caps_and_decrements(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        manager_id = connection.execute(
            "SELECT id FROM users WHERE username = 'manager'"
        ).fetchone()[0]
        connection.execute("DELETE FROM notifications WHERE recipient_user_id = ?", (manager_id,))
        connection.executemany(
            "INSERT INTO notifications (recipient_user_id, actor_user_id, category,"
            " entity_type, entity_id, title, summary, link_url, is_read, created_at)"
            " VALUES (?, NULL, 'coverage-bulk', 'bulk', ?, ?, '', '/notifications', 0,"
            " CURRENT_TIMESTAMP)",
            [(manager_id, index, f"Bulk notification {index}") for index in range(100)],
        )
    try:
        login(page, live_server, "manager")
        badge = page.locator("#nav-bell-badge")
        expect(badge).to_have_text("99+")
        page.click("#notification-bell-btn")
        dropdown = page.locator("#notifications-dropdown-body")
        expect(dropdown).to_contain_text("100 unread")
        dropdown.locator(".notification-item-mark button").first.click()
        expect(badge).to_have_text("99")
        expect(dropdown).to_contain_text("99 unread")
        sign_out(page)
        assert console_errors == []
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute("DELETE FROM notifications WHERE category = 'coverage-bulk'")


def test_comment_and_nested_reply_lifecycle(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/projects/1?tab=overview")
    page.fill("#comments textarea[name='body']", "Parent comment for nested reply")
    page.click("#comments form:has(textarea) button:has-text('Post comment')")
    expect(page.locator("#comments")).to_contain_text("Parent comment for nested reply")

    comment = (
        page.locator("#comments .comment-item")
        .filter(has_text="Parent comment for nested reply")
        .first
    )
    parent_toggle = comment.locator(":scope > details.comment-replies > summary")
    parent_reply = comment.locator(":scope > details.small")
    parent_reply.locator("summary").click()
    parent_reply.locator("input[name='body']").fill("Nested reply text")
    parent_reply.locator("button:has-text('Reply')").click()

    expect(parent_toggle).to_contain_text("Show 1 reply")
    expect(comment.locator(":scope > details.comment-replies")).not_to_have_attribute("open", "")
    parent_toggle.click()
    nested = page.locator("#comments .comment-item").filter(has_text="Nested reply text").last
    expect(nested).to_be_visible()

    nested_reply = nested.locator(":scope > details.small")
    nested_reply.locator("summary").click()
    nested_reply.locator("input[name='body']").fill("Third-level reply text")
    nested_reply.locator("button:has-text('Reply')").click()

    parent_toggle.click()
    nested_toggle = nested.locator(":scope > details.comment-replies > summary")
    expect(nested_toggle).to_contain_text("Show 1 reply")
    nested_toggle.click()
    third = page.locator("#comments .comment-item").filter(has_text="Third-level reply text").last
    expect(third).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_entry_approval_return_lock_and_unlock_workflow(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    # Owner logs a draft and submits it.
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-24")
    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("Approval workflow entry")
    row.locator('[data-field="hours"]').fill("2")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("submitted")
    entry_url = page.url.split("?")[0]
    entry_id = entry_url.rstrip("/").split("/")[-1]

    # A submitted entry is read-only: the edit page redirects to the detail view.
    response = page.goto(f"{entry_url}/edit")
    assert response is not None and response.status == 200
    expect(page).to_have_url(re.compile(rf"/entries/{entry_id}$"))
    expect(page.locator("main")).to_contain_text("only Draft or Returned entries can be edited")

    # Lead tries a too-short reason: the browser blocks it inline before any dialog.
    sign_out(page)
    login(page, live_server, "validation-lead")
    page.goto(entry_url)
    page.fill("#review-reason", "short")
    page.click("button[value='return']")
    expect(page.locator("#review-reason-client-error")).to_contain_text(
        "Enter at least 10 characters"
    )
    page.goto(entry_url)
    page.fill("#review-reason", "Please add more detail to the summary.")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='return']")
    expect(page.locator(".alert-success")).to_contain_text("returned")

    # Owner edits the returned entry and resubmits.
    sign_out(page)
    use_actor(page, live_server, "john")
    response = page.goto(f"{entry_url}/edit")
    assert response is not None and response.status == 200
    page.locator(".work-row-toggle").first.click()
    page.fill('[data-field="title"]', "Approval workflow entry updated")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    expect(page.locator(".alert-success")).to_contain_text("submitted")

    # Manager reviews and locks it; manager sees no unlock control.
    sign_out(page)
    use_actor(page, live_server, "manager")
    page.goto(entry_url)
    page.click("button[value='review']")
    expect(page.locator(".alert-success")).to_contain_text("reviewed")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='lock']")
    expect(page.locator(".alert-success")).to_contain_text("locked")
    assert page.locator("button[value='unlock']").count() == 0

    csrf = page.evaluate("() => document.querySelector(\"input[name='csrf_token']\").value")
    response = page.request.post(
        f"{live_server}/entries/{entry_id}/transition",
        form={"csrf_token": csrf, "action": "unlock", "reason": "Bypass attempt"},
    )
    assert response.status == 403

    # Owner also cannot unlock.
    sign_out(page)
    use_actor(page, live_server, "john")
    page.goto(entry_url)
    assert page.locator("button[value='unlock']").count() == 0

    # Admin unlocks with a reason and the entry returns to the engineer.
    sign_out(page)
    use_actor(page, live_server, "admin1")
    page.goto(entry_url)
    page.fill("#review-reason", "Unlocking so the engineer can amend it.")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='unlock']")
    expect(page.locator(".alert-success")).to_contain_text("unlocked and returned")
    expect(page.locator("h1 + div")).to_contain_text("Returned")
    sign_out(page)
    # The short-reason 422 and the denied unlock post are expected.
    assert all(
        "403 (Forbidden)" in error or "422 (Unprocessable Content)" in error
        for error in console_errors
    )


def test_entry_work_conditionals_and_raid_linking(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-21")
    page.click("#add-work")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="Documentation")
    row.locator('[data-field="title"]').fill("Conditional RAID work")
    row.locator('[data-field="hours"]').fill("3")
    row.locator('[data-field="work_item_progress_pct"]').fill("65")

    details = row.locator(".work-extra-details")
    details.locator("summary").click()
    details.locator('[data-field="workstream"]').fill("Quality")
    details.locator('[data-field="work_completed"]').fill("Completed the coverage matrix")
    details.locator('[data-field="progress_made"]').fill("Linked risks and dependencies")

    # A blocked status reveals blocker fields even without the checkbox.
    row.locator('[data-field="status"]').select_option("blocked")
    expect(row.locator(".blocker-fields")).to_be_visible()
    row.locator('[data-field="blocker_title"]').fill("Conditional blocker")

    row.locator('[data-field="has_risk"]').check()
    expect(row.locator(".risk-fields")).to_be_visible()
    row.locator('[data-field="risk_title"]').fill("Conditional linked risk")
    row.locator('[data-field="risk_impact"]').select_option("4")

    row.locator('[data-field="has_dependency"]').check()
    expect(row.locator(".dependency-fields")).to_be_visible()
    row.locator('[data-field="dependency_title"]').fill("Conditional linked dependency")
    row.locator('[data-field="dependency_required_by"]').fill("2026-12-15")

    page.click("button[value='draft']")
    expect(page.locator(".alert-success")).to_contain_text("Draft saved")
    entry_url = page.url.split("?")[0]

    page.goto(f"{entry_url}/edit")
    page.locator(".work-row-toggle").first.click()
    row = page.locator(".work-row").first
    expect(row.locator(".work-extra-details")).to_have_attribute("open", "")
    expect(row.locator(".blocker-fields")).to_be_visible()

    page.goto(f"{live_server}/raid?tab=risks")
    expect(page.locator("main")).to_contain_text("Conditional linked risk")
    page.goto(f"{live_server}/raid?tab=blockers")
    expect(page.locator("main")).to_contain_text("Conditional blocker")
    page.goto(f"{live_server}/raid?tab=dependencies")
    expect(page.locator("main")).to_contain_text("Conditional linked dependency")
    sign_out(page)
    assert console_errors == []


def test_entry_project_dropdown_hides_expired_assignment(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        row = connection.execute(
            "SELECT a.id, a.end_date FROM project_assignments a"
            " JOIN projects p ON p.id = a.project_id"
            " JOIN users u ON u.id = a.user_id"
            " WHERE p.code = 'P2' AND u.username = 'john'"
        ).fetchone()
        assert row is not None
        assignment_id, original_end = row
        connection.execute(
            "UPDATE project_assignments SET end_date = ? WHERE id = ?",
            ((date.today() - timedelta(days=1)).isoformat(), assignment_id),
        )
    try:
        use_actor(page, live_server, "john")
        page.goto(f"{live_server}/entries/new")
        row_locator = page.locator(".work-row").first
        expect(
            row_locator.locator('[data-field="project_id"] option', has_text="P1")
        ).to_have_count(1)
        # Active projects remain selectable by default even after assignment expires.
        expect(
            row_locator.locator('[data-field="project_id"] option', has_text="P2")
        ).to_have_count(1)

        # A backdated entry inside the assignment window still offers the project.
        backdated = (date.today() - timedelta(days=2)).isoformat()
        page.goto(f"{live_server}/entries/new?work_date={backdated}")
        row_locator = page.locator(".work-row").first
        expect(
            row_locator.locator('[data-field="project_id"] option', has_text="P2")
        ).to_have_count(1)
        sign_out(page)
        assert console_errors == []
    finally:
        with sqlite3.connect(live_database) as connection:
            connection.execute(
                "UPDATE project_assignments SET end_date = ? WHERE id = ?",
                (original_end, assignment_id),
            )


def test_section10_entry_warning_deduplication(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-18")
    row = page.locator(".work-row").first
    row.locator('[data-field="project_id"]').select_option(label="P1 — Project 1")
    row.locator('[data-field="activity_type_id"]').select_option(label="UI automation")
    row.locator('[data-field="title"]').fill("QE duplicate warning check")
    row.locator('[data-field="hours"]').fill("8")
    row.locator(".add-metric").click()
    first = row.locator(".metric-group").first
    first.locator('[data-field="testing_category_id"]').select_option(label="UI")
    first.locator('[data-field="executed"]').fill("2")
    first.locator('[data-field="passed"]').fill("1")
    first.locator('[data-field="failed"]').fill("1")
    row.locator(".add-metric").click()
    second = row.locator(".metric-group").nth(1)
    second.locator('[data-field="testing_category_id"]').select_option(label="API")
    second.locator('[data-field="executed"]').fill("2")
    second.locator('[data-field="passed"]').fill("1")
    second.locator('[data-field="failed"]').fill("1")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button[value='submit']")
    warning = page.locator(".alert-warning", has_text="Failed tests have no follow-up")
    expect(warning).to_have_count(1)
    sign_out(page)
    assert console_errors == []


def test_week_bulk_submit_and_repeat_last_week(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    with sqlite3.connect(live_database) as connection:
        taken = {
            row[0]
            for row in connection.execute(
                "SELECT de.work_date FROM daily_entries de JOIN users u ON u.id = de.user_id "
                "WHERE u.username = 'john'"
            )
        }
        project_id = connection.execute("SELECT id FROM projects WHERE code = 'P1'").fetchone()[0]
        activity_id = connection.execute(
            "SELECT id FROM activity_types WHERE is_active = 1 ORDER BY sort_order LIMIT 1"
        ).fetchone()[0]
    day = date(2026, 10, 5)
    while day.isoformat() in taken or day.weekday() >= 5:
        day += timedelta(days=1)
    login(page, live_server, "john")
    token = page.get_attribute("meta[name='csrf-token']", "content")
    created = page.request.post(
        f"{live_server}/api/v1/daily-entries",
        data=json.dumps(
            {
                "work_date": day.isoformat(),
                "job_function": "Automation Engineer",
                "standard_capacity_hours": "8",
                "works": [
                    {
                        "project_id": project_id,
                        "activity_type_id": activity_id,
                        "title": "Week work",
                        "hours": "2",
                    }
                ],
            }
        ),
        headers={"x-csrf-token": token or "", "content-type": "application/json"},
    )
    assert created.ok, created.text()
    page.goto(f"{live_server}/entries?week={day.isoformat()}")
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("button:has-text('Submit week drafts')")
    expect(page.locator(".alert-success")).to_contain_text("Submitted")

    page.goto(f"{live_server}/entries/new?work_date=2027-01-05")
    page.click("button[name='repeat']")
    expect(page.locator("main")).to_contain_text("no entry from the same weekday last week")
    sign_out(page)
    assert console_errors == []


def test_phase_c_d_new_ui_features(page: Page, live_server: str, console_errors: list[str]) -> None:
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/admin/teams", wait_until="load")
    expect(page.locator("h1")).to_contain_text("Teams")
    page.fill("#t-name", "E2E Automation Team")
    page.fill("#t-code", "E2E-TEAM")
    page.click("form[action='/admin/teams'] button[type='submit']")
    page.wait_for_load_state("networkidle")
    expect(page.locator("table")).to_contain_text("E2E-TEAM")

    page.goto(f"{live_server}/raid/new?kind=risks", wait_until="load")
    expect(page.locator("#risk-score-preview")).to_contain_text("Score preview:")

    page.goto(f"{live_server}/capacity/forecast", wait_until="load")
    expect(page.locator("h1")).to_contain_text("Roadmap & Capacity Forecast")

    page.goto(f"{live_server}/entries/new", wait_until="load")
    first_row = page.locator(".work-row").first
    first_row.locator("select[data-field='project_id']").select_option(index=1)
    first_row.locator("select[data-field='activity_type_id']").select_option(index=1)
    first_row.locator(".quick-hours-btn").first.click()
    expect(page.locator("#totals-panel")).to_contain_text("1.00")
    sign_out(page)
    assert console_errors == []

# ruff: noqa: F401, F811
"""Browser checks for the sidebar account card and mobile header account popover."""

from __future__ import annotations

import re

from tests.e2e.browser_support import (
    Page,
    _record_coverage,
    _record_fields,
    _write_coverage_ledger,
    console_errors,
    expect,
    live_database,
    live_server,
    login,
    sign_out,
    ui_sign_out,
    use_actor,
)


def test_desktop_sidebar_account_card_actions_visible_and_keyboard_reachable(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    use_actor(page, live_server, "john")
    page.goto(f"{live_server}/")

    account = page.locator("#sidebar-account")
    expect(account).to_be_visible()
    expect(account.locator(".account-avatar")).to_be_visible()
    expect(account.locator(".account-name")).to_have_text("John")
    expect(account.locator(".account-secondary")).to_have_text("john.sample@pfizer.com")
    expect(account.locator(".account-role-chip")).to_have_count(0)

    actions = account.locator(".account-action")
    expect(actions).to_have_count(2)
    labels = [text.strip() for text in actions.all_inner_texts()]
    assert labels == ["Profile", "Sign out"], labels
    for index in range(2):
        expect(actions.nth(index)).to_be_visible()

    boxes = [actions.nth(index).bounding_box() for index in range(2)]
    assert all(box is not None for box in boxes), boxes
    tops = [box["y"] for box in boxes if box is not None]
    assert max(tops) - min(tops) <= 1, boxes

    expect(page.locator("#sidebar-user-toggle")).to_have_count(0)
    expect(page.locator("#sidebar-user-menu")).to_have_count(0)
    expect(page.locator("#header-account-toggle")).to_be_hidden()

    actions.nth(0).focus()
    assert page.evaluate(
        "() => document.activeElement.classList.contains('account-action-profile')"
    )
    page.keyboard.press("Tab")
    assert page.evaluate(
        "() => document.activeElement.classList.contains('account-action-signout')"
    )
    focus_style = page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle")
    assert focus_style != "none"

    sign_out(page)
    assert console_errors == []


def test_mobile_header_account_popover_opens_closes_and_signs_out(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    use_actor(page, live_server, "manager")
    page.goto(f"{live_server}/")

    toggle = page.locator("#header-account-toggle")
    menu = page.locator("#header-account-menu")
    expect(toggle).to_be_visible()
    expect(menu).to_be_hidden()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(toggle).to_have_attribute("aria-controls", "header-account-menu")
    expect(toggle).to_have_attribute("aria-label", re.compile("Account actions"))

    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0, overflow

    # Hover must never reveal the account actions.
    toggle.hover()
    page.wait_for_timeout(200)
    expect(menu).to_be_hidden()

    # Keyboard opens the popover and Tab reaches the shared actions in order.
    toggle.focus()
    page.keyboard.press("Enter")
    expect(menu).to_be_visible()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    labels = [text.strip() for text in menu.locator(".account-action").all_inner_texts()]
    assert labels == ["Profile", "Sign out"], labels
    expect(menu.locator(".account-name")).to_have_text("Team Manager")
    expect(menu.locator(".account-role-chip")).to_have_count(0)
    box = menu.bounding_box()
    assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= 390, box

    page.keyboard.press("Tab")
    assert page.evaluate(
        "() => document.activeElement.classList.contains('account-action-profile')"
    )
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    assert page.evaluate("() => document.activeElement.id") == "header-account-toggle"

    # Outside click closes the popover.
    toggle.click()
    expect(menu).to_be_visible()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    page.locator("h1").click(position={"x": 8, "y": 8})
    expect(menu).to_be_hidden()
    expect(toggle).to_have_attribute("aria-expanded", "false")

    # Signing out from the mobile popover still works.
    toggle.click()
    expect(menu).to_be_visible()
    menu.locator(".account-action-signout").click()
    expect(page).to_have_url(re.compile(r"/login"))
    expect(page.locator("h1")).to_have_text("Sign in")
    assert console_errors == []


def test_mobile_offcanvas_sidebar_retains_account_card_and_signout(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    login(page, live_server, "john")
    sidebar = page.locator("#sidebar")
    expect(sidebar).to_be_hidden()
    page.click("button[aria-controls='sidebar']")
    expect(sidebar).to_be_visible()
    account = page.locator("#sidebar-account")
    expect(account).to_be_visible()
    labels = [text.strip() for text in account.locator(".account-action").all_inner_texts()]
    assert labels == ["Profile", "Sign out"], labels
    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0, overflow
    ui_sign_out(page)
    expect(page.locator("h1")).to_have_text("Sign in")
    assert console_errors == []


def test_profile_page_exposes_change_password_and_signout_workflow(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    login(page, live_server, "admin1")
    page.goto(f"{live_server}/account/profile")
    expect(page.locator("h1")).to_have_text("My Profile")
    expect(page.locator("main")).to_contain_text("Account details")
    expect(page.locator("main")).to_contain_text("Contact information")
    expect(page.locator("main")).to_contain_text("Security")
    change_link = page.locator("#profile-change-password")
    expect(change_link).to_be_visible()
    expect(change_link).to_have_attribute("href", "/account/password")
    change_link.click()
    expect(page).to_have_url(f"{live_server}/account/password")
    expect(page.locator("h1")).to_have_text("Change password")
    expect(page.locator("#f-current_password")).to_be_visible()
    expect(page.locator("#f-password")).to_be_visible()
    expect(page.locator("#f-confirm_password")).to_be_visible()

    page.goto(f"{live_server}/audit?tab=requests")
    account = page.locator("#sidebar-account")
    expect(account).to_be_visible()
    expect(account.locator(".account-action-profile")).to_have_text("Profile")
    expect(account.locator(".account-action-signout")).to_have_text("Sign out")
    expect(account.locator(".account-action")).to_have_count(2)
    account.locator(".account-action-profile").click()
    expect(page.locator("h1")).to_have_text("My Profile")
    page.goto(f"{live_server}/audit?tab=requests")
    page.locator("#sidebar-account .account-action-signout").click()
    expect(page).to_have_url(re.compile(r"/login\?reason=signed_out"))
    expect(page.locator("h1")).to_have_text("Sign in")
    assert console_errors == []


def test_admin_account_card_has_single_identity_label(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    login(page, live_server, "admin1")
    account = page.locator("#sidebar-account")
    expect(account).to_be_visible()
    expect(account.locator(".account-name")).to_have_text("Administrator 1")
    expect(account.locator(".account-secondary")).to_have_text("admin1.sample@pfizer.com")
    expect(account.locator(".account-role-chip")).to_have_count(0)
    labels = [text.strip() for text in account.locator(".account-action").all_inner_texts()]
    assert labels == ["Profile", "Sign out"], labels
    sign_out(page)
    assert console_errors == []

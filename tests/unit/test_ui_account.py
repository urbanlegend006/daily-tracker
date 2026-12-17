"""Static regression checks for the shared account card and mobile account popover."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = (ROOT / "app/templates/base.html").read_text(encoding="utf-8")
PARTIAL = (ROOT / "app/templates/partials/account_actions.html").read_text(encoding="utf-8")
ACCOUNT_CSS = (ROOT / "app/static/css/account.css").read_text(encoding="utf-8")
APP_JS = (ROOT / "app/static/js/app.js").read_text(encoding="utf-8")


def test_base_links_component_styles_in_order() -> None:
    app_css = BASE.index("/static/css/app.css?v={{ asset_version }}")
    account_css = BASE.index("/static/css/account.css?v={{ asset_version }}")
    responsive_css = BASE.index("/static/css/responsive.css?v={{ asset_version }}")
    assert app_css < account_css < responsive_css


def test_shared_account_actions_partial_is_used_and_has_no_ids() -> None:
    assert BASE.count('{% include "partials/account_actions.html" %}') == 2
    assert re.search(r'\bid="', PARTIAL) is None
    assert 'class="account-card"' in PARTIAL
    assert "account-identity" in PARTIAL
    assert "account-avatar" in PARTIAL
    assert "bi-person-fill" in PARTIAL
    assert "account-secondary" in PARTIAL
    assert "account-role-chip" not in PARTIAL

    sidebar_account = BASE.split('id="sidebar-account"', 1)[1].split("</nav>", 1)[0]
    assert '{% include "partials/account_actions.html" %}' in sidebar_account
    header_account = BASE.split('id="header-account-menu"', 1)[1].split("</header>", 1)[0]
    assert '{% include "partials/account_actions.html" %}' in header_account


def test_shared_actions_have_expected_order_and_signout_form() -> None:
    profile = PARTIAL.index(">Profile<")
    signout = PARTIAL.index(">Sign out<")
    assert profile < signout
    assert 'href="/account/profile"' in PARTIAL
    assert 'href="/account/password"' not in PARTIAL
    assert 'method="post" action="/logout"' in PARTIAL
    assert 'name="csrf_token" value="{{ csrf_token }}"' in PARTIAL
    assert PARTIAL.count("account-action-signout") == 1
    profile_template = (ROOT / "app/templates/profile.html").read_text(encoding="utf-8")
    assert 'id="profile-change-password"' in profile_template
    assert 'href="/account/password"' in profile_template


def test_account_display_fields_are_derived_from_actor() -> None:
    assert "actor.display_name or actor.username" in BASE
    assert "actor.email or" in BASE
    assert "actor.username|lower != account_display_name|lower" in BASE
    assert "account_initials" in BASE
    assert "account_initials" in PARTIAL


def test_account_ids_are_unique_and_old_desktop_menu_is_removed() -> None:
    ids = re.findall(r'\bid="([^"]+)"', BASE)
    assert len(ids) == len(set(ids)), ids
    for expected_id in ("sidebar-account", "header-account-toggle", "header-account-menu"):
        assert ids.count(expected_id) == 1
    for old in (
        "sidebar-user-toggle",
        "sidebar-user-menu",
        "sidebar-user-chevron",
        "sidebar-user-action",
        "sidebar-user-name",
        "sidebar-user",
    ):
        assert old not in BASE


def test_mobile_header_trigger_and_popover_markup() -> None:
    assert 'class="header-account-wrap d-lg-none"' in BASE
    trigger = BASE.split('id="header-account-toggle"', 1)[1].split(">", 1)[0]
    assert 'aria-expanded="false"' in trigger
    assert 'aria-controls="header-account-menu"' in trigger
    assert "aria-label=" in trigger
    assert 'id="header-account-menu" hidden' in BASE


def test_account_css_styles_card_actions_popover_and_compact_sidebar() -> None:
    assert ".sidebar-account" in ACCOUNT_CSS
    assert ".account-card" in ACCOUNT_CSS
    assert ".account-avatar" in ACCOUNT_CSS
    assert ".account-role-chip" not in ACCOUNT_CSS
    assert ".account-actions" in ACCOUNT_CSS
    assert ".account-action-signout" in ACCOUNT_CSS
    assert "var(--dt-red-bg)" in ACCOUNT_CSS
    assert "var(--dt-text-secondary)" in ACCOUNT_CSS
    assert ".header-account-menu" in ACCOUNT_CSS
    assert ".header-account-menu[hidden]" in ACCOUNT_CSS
    assert ".header-account-wrap:hover" not in ACCOUNT_CSS
    assert ".header-account-menu:hover" not in ACCOUNT_CSS
    assert "@media (min-width: 992px)" in ACCOUNT_CSS
    assert "@media (min-width: 992px) and (max-height: 880px)" in ACCOUNT_CSS


def test_app_js_handles_only_mobile_header_account_popover() -> None:
    assert "header-account-toggle" in APP_JS
    assert "header-account-menu" in APP_JS
    assert "headerAccountMenu.hidden" in APP_JS
    assert 'event.key === "Escape"' in APP_JS
    assert "headerAccountWrap.contains(event.target)" in APP_JS
    assert "sidebar-user" not in APP_JS
    assert "sidebarUser" not in APP_JS

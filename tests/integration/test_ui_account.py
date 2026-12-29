"""Rendered shell checks for the account card shared between sidebar and mobile header."""

from __future__ import annotations

import re

from tests.conftest import Env


def _assert_account_shell(html: str) -> None:
    assert html.count('id="sidebar-account"') == 1
    assert html.count('id="header-account-toggle"') == 1
    assert html.count('id="header-account-menu"') == 1
    assert 'id="header-account-menu" hidden' in html
    assert 'aria-controls="header-account-menu"' in html
    assert 'aria-expanded="false"' in html
    for old in ("sidebar-user-toggle", "sidebar-user-menu", "sidebar-user-chevron"):
        assert old not in html

    sidebar = html.split('id="sidebar-account"', 1)[1].split("</nav>", 1)[0]
    popover = html.split('id="header-account-menu"', 1)[1].split("</header>", 1)[0]
    for block in (sidebar, popover):
        labels = re.findall(r'data-account-action="[^"]+"[^>]*>([^<]+)<', block)
        assert [label.strip() for label in labels] == ["Profile", "Sign out"], labels
        assert 'class="account-card"' in block
        assert 'class="account-avatar"' in block
        assert 'class="account-name"' in block
        assert 'class="account-role-chip"' not in block
        assert 'href="/account/profile"' in block
        assert 'href="/account/password"' not in block
        assert 'method="post" action="/logout"' in block
        assert 'name="csrf_token"' in block

    assert html.count('class="account-action account-action-profile"') == 2
    assert html.count('class="account-action account-action-password"') == 0
    assert html.count('class="account-action account-action-signout"') == 2


def test_account_card_renders_for_engineer_and_admin(env: Env) -> None:
    env.login("john")
    home = env.client.get("/")
    assert home.status_code == 200
    _assert_account_shell(home.text)
    assert ">John<" in home.text
    assert "john.sample@pfizer.com" in home.text
    sidebar = home.text.split('id="sidebar-account"', 1)[1].split("</nav>", 1)[0]
    assert ">J<" in sidebar
    assert "account-role-chip" not in sidebar

    profile = env.client.get("/account/profile")
    assert profile.status_code == 200
    assert 'id="profile-change-password"' in profile.text
    assert 'href="/account/password"' in profile.text

    for path in ("/projects", "/account/password", "/notifications"):
        page = env.client.get(path)
        assert page.status_code == 200, path
        _assert_account_shell(page.text)

    env.login("admin1")
    admin_home = env.client.get("/")
    assert admin_home.status_code == 200
    _assert_account_shell(admin_home.text)
    assert "Administrator 1" in admin_home.text
    assert "admin1.sample@pfizer.com" in admin_home.text


def test_admin_account_card_avoids_repeated_admin_labels(env: Env) -> None:
    from sqlalchemy import select

    from app.auth import service as accounts
    from app.models import User

    with env.sessions() as session:
        accounts.ensure_admin(session, initial_password="admin")
        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None and admin.credential is not None
        admin.credential.must_change_password = False
        session.commit()
    assert env.sign_in("admin", "admin").status_code == 303
    page = env.client.get("/")
    assert page.status_code == 200
    sidebar_block = page.text.split('id="sidebar-account"', 1)[1].split("</nav>", 1)[0]
    assert sidebar_block.count("Admin") == 1
    assert "@admin" in sidebar_block
    assert "account-role-chip" not in sidebar_block
    assert "account-action-signout" in sidebar_block


def test_account_static_assets_are_linked(env: Env) -> None:
    env.login("john")
    home = env.client.get("/")
    assert "/static/css/account.css?v=" in home.text
    assert "/static/css/responsive.css?v=" in home.text
    css = env.client.get("/static/css/account.css")
    assert css.status_code == 200
    assert ".account-card" in css.text


def test_sidebar_signout_form_posts_with_page_csrf_token(env: Env) -> None:
    env.login("john")
    home = env.client.get("/")
    match = re.search(
        r'<form class="account-signout-form" method="post" action="/logout">\s*'
        r'<input type="hidden" name="csrf_token" value="([^"]+)">',
        home.text,
    )
    assert match is not None
    response = env.client.post(
        "/logout",
        data={"csrf_token": match.group(1)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")
    assert env.client.get("/", follow_redirects=False).status_code == 303


def test_forced_password_change_page_hides_account_shell(env: Env) -> None:
    from sqlalchemy import select

    from app.auth import service as accounts
    from app.models import User

    with env.sessions() as session:
        accounts.ensure_admin(session, initial_password="admin")
        session.commit()
    assert env.sign_in("admin", "admin").status_code == 303
    page = env.client.get("/account/password")
    assert page.status_code == 200
    assert 'id="sidebar-account"' not in page.text
    assert 'id="header-account-toggle"' not in page.text
    assert 'action="/logout"' in page.text
    assert "Sign out" in page.text
    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None


def test_profile_save_unchanged_flashes_info(env: Env) -> None:
    env.login("john")
    page = env.client.get("/account/profile")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
    assert token is not None
    response = env.client.post(
        "/account/profile",
        data={"csrf_token": token.group(1), "mobile": ""},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "No changes to save." in response.text

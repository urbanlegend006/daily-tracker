"""Server-rendered checks for the visual theme foundation and Focused Access login."""

from __future__ import annotations

from tests.conftest import Env


def test_login_uses_focused_access_and_serves_local_theme_css(env: Env) -> None:
    response = env.client.get("/login", headers={"accept": "text/html"})
    assert response.status_code == 200
    html = response.text
    assert 'class="auth-shell auth-shell-login"' in html
    assert "auth-backdrop" not in html
    assert "auth-hero" not in html
    assert "Workspace access" in html
    assert "Request a reset" in html
    assert 'href="/static/css/app.css?v=' in html
    assert "http://" not in html
    assert "https://" not in html

    csp = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "img-src 'self' data:" in csp

    asset = env.client.get("/static/css/app.css")
    assert asset.status_code == 200
    css = asset.text
    for marker in (
        "--dt-glass-surface:",
        "--dt-glass-border:",
        "--dt-glass-blur:",
        "--dt-glass-saturate:",
        "--dt-glass-shadow:",
        "--dt-motion-fast: 120ms;",
        "--dt-motion-base: 180ms;",
        "--dt-motion-slow: 240ms;",
        ".auth-shell-login",
        "prefers-reduced-motion: reduce",
        "backdrop-filter: none !important;",
        'url("/static/vendor/fonts/inter-latin.woff2")',
    ):
        assert marker in css, marker
    assert "--dt-auth-mesh:" not in css and "--dt-auth-pattern:" not in css
    assert "url(http" not in css
    assert "@import" not in css


def test_font_preload_matches_css_url_and_no_glass_overlays(env: Env) -> None:
    response = env.client.get("/login", headers={"accept": "text/html"})
    assert response.status_code == 200
    assert 'href="/static/vendor/fonts/inter-latin.woff2"' in response.text
    assert 'href="/static/vendor/fonts/inter-latin.woff2?v=' not in response.text
    assert 'id="dt-confirm-modal"' in response.text
    assert 'id="dt-confirm-accept"' in response.text

    app_css = env.client.get("/static/css/app.css").text
    account_css = env.client.get("/static/css/account.css").text
    app_js = env.client.get("/static/js/app.js").text
    assert "max-width: 1440px;" in app_css
    assert "border-radius: var(--dt-radius-lg);" in app_css
    assert "@supports ((backdrop-filter: blur(1px))" not in app_css
    assert "@supports (backdrop-filter: blur(1px))" not in account_css
    assert '[data-theme="dark"] .btn-outline-primary' in app_css
    assert ".form-select:disabled" in app_css
    assert "window.confirm" not in app_js
    assert "dt-confirm-modal" in app_js


def test_focused_access_styles_are_scoped_to_login_only(env: Env) -> None:
    for path in ("/register", "/forgot-password"):
        response = env.client.get(path, headers={"accept": "text/html"})
        assert response.status_code == 200, path
        assert 'class="auth-shell"' in response.text, path
        assert "auth-shell-login" not in response.text, path
        assert "auth-hero" in response.text, path

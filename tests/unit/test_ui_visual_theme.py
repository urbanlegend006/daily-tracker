"""Static checks for the visual theme foundation (tokens, glass, motion, Focused Access)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_CSS = ROOT / "app" / "static" / "css" / "app.css"
LOGIN_TEMPLATE = ROOT / "app" / "templates" / "login.html"
SUPPORTS_MARKER = "@supports ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px)))"


def _css() -> str:
    return APP_CSS.read_text(encoding="utf-8")


def _block_at(text: str, start: int) -> str:
    """Return the contents of the first brace-delimited block at or after start."""
    opening = text.index("{", start)
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[opening + 1 : index]
    raise AssertionError("Unbalanced braces in CSS")


def _rule_body(text: str, selector: str) -> str:
    match = re.search(rf"{re.escape(selector)}\s*\{{", text)
    assert match is not None, f"Missing CSS rule for {selector}"
    return _block_at(text, match.start())


def _media_block(text: str, header: str) -> str:
    match = re.search(rf"{re.escape(header)}\s*\{{", text)
    assert match is not None, f"Missing media block {header}"
    return _block_at(text, match.start())


def test_light_and_dark_theme_tokens_are_defined() -> None:
    css = _css()
    light = _rule_body(css, ':root,\n[data-theme="light"]')
    dark = _rule_body(css, '[data-theme="dark"]')

    for token in (
        "--dt-glass-surface",
        "--dt-glass-surface-strong",
        "--dt-glass-fallback",
        "--dt-glass-border",
        "--dt-glass-border-subtle",
        "--dt-glass-blur",
        "--dt-glass-saturate",
        "--dt-glass-shadow",
    ):
        assert token in light, token
        assert token in dark, token

    for token, value in (
        ("--dt-motion-fast", "120ms"),
        ("--dt-motion-base", "180ms"),
        ("--dt-motion-slow", "240ms"),
        ("--dt-motion-ease", "cubic-bezier(0.22, 1, 0.36, 1)"),
    ):
        assert f"{token}: {value};" in light, token
    assert "--dt-transition: var(--dt-motion-fast) var(--dt-motion-ease);" in light

    for token in (
        "--dt-accent-gradient",
        "--dt-accent-glow",
        "--dt-auth-hero-gradient",
        "--dt-auth-hero-glass",
    ):
        assert token in light, token
        assert token in dark, token

    for removed in (
        "--dt-auth-mesh",
        "--dt-auth-pattern",
        "--dt-auth-pattern-size",
        "--dt-auth-glow",
        ".auth-backdrop",
    ):
        assert removed not in css, removed

    # Existing brand palette stays intact (primary #2E29FF).
    assert "--dt-accent: #2e29ff;" in light
    assert "--dt-primary-fill: #2e29ff;" in light
    assert "--dt-primary-fill: #2e29ff;" in dark
    # Dark theme overrides glass surfaces rather than reusing light values.
    light_glass = re.search(r"--dt-glass-surface:\s*([^;]+);", light)
    dark_glass = re.search(r"--dt-glass-surface:\s*([^;]+);", dark)
    assert light_glass is not None and dark_glass is not None
    assert light_glass.group(1) != dark_glass.group(1)


def test_glass_uses_supports_with_opaque_fallback_and_limited_scope() -> None:
    css = _css()
    assert SUPPORTS_MARKER not in css

    for selector, token in (
        (".app-header", "--dt-bg-header"),
        (".app-sidebar", "--dt-bg-sidebar"),
        (".kpi-card", "--dt-bg-card"),
        (".auth-panel", "--dt-bg-card"),
        (".auth-hero", "--dt-auth-hero-gradient"),
        (".loading-indicator", "--dt-bg-card"),
        (".dropdown-menu", "--dt-bg-card"),
        (".sidebar-user-menu", "--dt-bg-card"),
    ):
        body = _rule_body(css, selector)
        assert token in body, selector

    assert "backdrop-filter: blur(" not in css


def test_motion_tokens_and_reduced_motion_disable_new_motion() -> None:
    css = _css()
    for keyframe in ("dtFadeIn", "dtCardFadeUp", "dtPopIn"):
        assert f"@keyframes {keyframe}" in css
    assert "@keyframes dtAuthDrift" not in css

    reduced = _media_block(css, "@media (prefers-reduced-motion: reduce)")
    assert "animation-duration: 0.01ms !important;" in reduced
    assert "animation-iteration-count: 1 !important;" in reduced
    assert "transition-duration: 0.01ms !important;" in reduced
    assert "animation: none !important;" in reduced
    assert "transform: none !important;" in reduced
    for selector in (
        ".app-main",
        ".kpi-card",
        ".sidebar-user.open .sidebar-user-menu",
        ".btn:hover",
        ".app-sidebar .nav-link:hover",
    ):
        assert selector in reduced, selector

    assert "animation: dtCardFadeUp var(--dt-motion-slow) var(--dt-motion-ease);" in css
    assert "animation: dtPopIn var(--dt-motion-fast) var(--dt-motion-ease);" in css
    assert ".auth-backdrop::after" not in reduced


def test_login_uses_focused_access_panel_without_backdrop_or_hero() -> None:
    css = _css()
    shell = _rule_body(css, ".auth-shell-login")
    assert "max-width: 460px;" in shell
    assert "clamp(1.5rem, 6vh, 4.5rem)" in shell
    card = _rule_body(css, ".auth-shell-login .auth-card")
    assert "border-radius: var(--dt-radius-lg);" in card
    assert "box-shadow: var(--dt-shadow-sm);" in card
    assert "animation: none;" in card
    panel = _rule_body(css, ".auth-shell-login .auth-panel")
    assert "padding: 2rem;" in panel
    footer = _rule_body(css, ".auth-login-footer")
    assert "border-top: 1px solid var(--dt-border-default);" in footer
    assert "dtAuthDrift" not in css
    assert ".auth-backdrop" not in css


def test_login_template_uses_centered_credential_panel() -> None:
    template = LOGIN_TEMPLATE.read_text(encoding="utf-8")
    assert 'class="auth-shell auth-shell-login"' in template
    assert "auth-backdrop" not in template
    assert "auth-hero" not in template
    assert "Workspace access" in template
    assert "Use your organization account to open your workspace." in template
    assert ">Daily Tracker<" not in template
    assert 'href="/forgot-password"' in template
    assert 'href="/register"' in template
    assert 'autocapitalize="none"' in template
    assert 'spellcheck="false"' in template
    assert "http://" not in template
    assert "https://" not in template
    assert 'action="/login"' in template
    assert 'id="f-email"' in template and 'id="f-password"' in template
    assert 'name="csrf_token"' in template and 'name="next"' in template
    assert "data-password-toggle" in template


def test_no_external_assets_imports_or_urls() -> None:
    css = _css()
    template = LOGIN_TEMPLATE.read_text(encoding="utf-8")
    assert "@import" not in css
    assert "url(http" not in css
    assert "url(//" not in css
    for target in re.findall(r"url\(\s*[\"']?([^\"')]+)", css):
        target = target.strip()
        if target.startswith("data:"):
            assert target.startswith("data:image/svg+xml")
            continue
        assert target.startswith("/static/"), target
    assert "http://" not in template
    assert "https://" not in template


def test_forced_colors_and_print_disable_glass_and_backdrop() -> None:
    css = _css()
    forced = _media_block(css, "@media (forced-colors: active)")
    assert "backdrop-filter: none !important;" in forced
    assert "background-image: none !important;" in forced
    assert "Canvas" in forced
    assert ".auth-backdrop" not in forced

    printed = _media_block(css, "@media print")
    assert "background-image: none !important;" in printed
    assert "backdrop-filter: none !important;" in printed
    assert ".auth-backdrop" not in printed


def test_existing_tested_geometry_rules_are_preserved() -> None:
    css = _css()
    primary = _rule_body(css, ".btn-primary")
    assert "border-radius: var(--dt-radius-md);" in primary
    assert "border-width: 1px;" in primary
    assert "border-radius: var(--dt-radius-lg);" in _rule_body(css, ".card")

    entry_actions = css.split(".entry-actions .btn,", 1)[1].split("}", 1)[0]
    assert "min-height: 2.5rem;" in entry_actions
    assert "height: 2.5rem;" in _rule_body(css, ".entry-actions .form-control-sm")

    project_tabs = _rule_body(css, ".project-tabs")
    assert "flex-wrap: nowrap;" in project_tabs
    assert "overflow-x: auto;" in project_tabs


def test_health_reason_classes_use_semantic_status_tokens() -> None:
    css = _css()
    light = _rule_body(css, ':root,\n[data-theme="light"]')
    dark = _rule_body(css, '[data-theme="dark"]')

    for theme_name, block in (("light", light), ("dark", dark)):
        resolved: dict[str, str] = {}
        for status in ("red", "amber", "green"):
            match = re.search(rf"--dt-{status}-text:\s*([^;]+);", block)
            assert match is not None, f"Missing --dt-{status}-text in {theme_name} theme"
            resolved[status] = match.group(1).strip().lower()
        assert len(set(resolved.values())) == 3, (theme_name, resolved)

    for status in ("red", "amber", "green"):
        rule = _rule_body(css, f".health-reason-{status}")
        assert f"color: var(--dt-{status}-text);" in rule

    template = (ROOT / "app" / "templates" / "project_progress.html").read_text(encoding="utf-8")
    assert (
        "health_tone = 'health-reason-' ~ project.current_health "
        "if project.current_health in ['red', 'amber', 'green'] else ''"
    ) in template
    assert (
        '<span class="{{ health_tone }}">'
        '<i class="bi bi-info-circle me-1" aria-hidden="true"></i>'
        "<strong>Why {{ label('health', project.current_health) }}:</strong></span>"
    ) in template
    assert (
        '<span class="{{ health_tone }}">'
        '<i class="bi bi-info-circle me-1" aria-hidden="true"></i>'
        "<strong>{{ label('health', project.current_health) }}:</strong></span>"
    ) in template
    assert "style=" not in template.split("active_health_rules", 1)[1].split("{% endif %}", 1)[0]

"""Static checks for the visual theme foundation (tokens, glass, motion, login backdrop)."""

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
        "--dt-auth-mesh",
        "--dt-auth-pattern",
        "--dt-auth-glow",
    ):
        assert token in light, token
        assert token in dark, token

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
    assert SUPPORTS_MARKER in css
    supports_start = css.index(SUPPORTS_MARKER)
    base = css[:supports_start]
    supports = _block_at(css, supports_start)

    # Solid opaque base rules before @supports act as the fallback.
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
        body = _rule_body(base, selector)
        assert token in body, selector

    for selector in (
        ".app-header",
        ".app-sidebar",
        ".kpi-card",
        ".auth-card",
        ".auth-panel",
        ".auth-hero",
        ".dropdown-menu",
        ".notification-dropdown",
        ".sidebar-user-menu",
        ".loading-indicator",
        ".flash-area .alert",
    ):
        assert selector in supports, selector

    assert "backdrop-filter: blur(var(--dt-glass-blur))" in supports
    assert "-webkit-backdrop-filter: blur(var(--dt-glass-blur))" in supports
    assert "saturate(var(--dt-glass-saturate))" in supports
    assert "var(--dt-glass-fallback)" in base

    # Dense data surfaces and large scroll containers stay solid.
    for solid in (".table", ".form-control", ".form-select", ".table-responsive", "pre", "code"):
        assert solid not in supports, solid
    assert ".sidebar-nav" not in supports


def test_motion_tokens_and_reduced_motion_disable_new_motion() -> None:
    css = _css()
    for keyframe in ("dtFadeIn", "dtCardFadeUp", "dtPopIn", "dtAuthDrift"):
        assert f"@keyframes {keyframe}" in css

    reduced = _media_block(css, "@media (prefers-reduced-motion: reduce)")
    assert "animation-duration: 0.01ms !important;" in reduced
    assert "animation-iteration-count: 1 !important;" in reduced
    assert "transition-duration: 0.01ms !important;" in reduced
    assert "animation: none !important;" in reduced
    assert "transform: none !important;" in reduced
    for selector in (
        ".app-main",
        ".kpi-card",
        ".auth-backdrop::after",
        ".sidebar-user.open .sidebar-user-menu",
        ".btn:hover",
        ".app-sidebar .nav-link:hover",
    ):
        assert selector in reduced, selector

    assert "animation: dtCardFadeUp var(--dt-motion-slow) var(--dt-motion-ease);" in css
    assert "animation: dtPopIn var(--dt-motion-fast) var(--dt-motion-ease);" in css


def test_login_backdrop_is_pure_css_gradient_mesh_and_pattern() -> None:
    css = _css()
    backdrop = _rule_body(css, ".auth-backdrop")
    assert "background-color: var(--dt-bg-app);" in backdrop
    assert "background-image: var(--dt-auth-mesh);" in backdrop
    assert "position: fixed;" in backdrop
    assert "pointer-events: none;" in backdrop
    assert "z-index: -1;" in backdrop
    assert "url(" not in backdrop

    pattern = _rule_body(css, ".auth-backdrop::before")
    assert "background-image: var(--dt-auth-pattern);" in pattern
    assert "background-size: var(--dt-auth-pattern-size);" in pattern
    assert "url(" not in pattern

    drift = _rule_body(css, ".auth-backdrop::after")
    assert "background: var(--dt-auth-glow);" in drift
    assert "animation: dtAuthDrift 26s ease-in-out infinite alternate;" in drift
    assert "url(" not in drift

    # Both themes define low-opacity indigo/cyan mesh layers.
    light = _rule_body(css, ':root,\n[data-theme="light"]')
    dark = _rule_body(css, '[data-theme="dark"]')
    for block in (light, dark):
        mesh = re.search(r"--dt-auth-mesh:\s*([^;]+);", block, re.S)
        assert mesh is not None
        assert mesh.group(1).count("radial-gradient") >= 3
        assert "rgba(" in mesh.group(1)
    assert "rgba(46, 41, 255" in light or "rgba(46, 41, 255" in css


def test_login_template_exposes_backdrop_hooks_locally() -> None:
    template = LOGIN_TEMPLATE.read_text(encoding="utf-8")
    assert 'class="auth-shell auth-shell-login" data-auth-backdrop="mesh"' in template
    assert '<div class="auth-backdrop" aria-hidden="true"></div>' in template
    assert template.index("auth-backdrop") < template.index("card auth-card")
    assert "http://" not in template
    assert "https://" not in template
    assert 'action="/login"' in template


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
    assert "display: none !important;" in forced
    assert ".auth-backdrop" in forced
    assert "Canvas" in forced

    printed = _media_block(css, "@media print")
    assert ".auth-backdrop" in printed
    assert "background-image: none !important;" in printed
    assert "backdrop-filter: none !important;" in printed


def test_existing_tested_geometry_rules_are_preserved() -> None:
    css = _css()
    primary = _rule_body(css, ".btn-primary")
    assert "border-radius: var(--dt-radius-full);" in primary
    assert "border-width: 2px;" in primary
    assert "border-radius: 16px;" in _rule_body(css, ".card")

    entry_actions = css.split(".entry-actions .btn,", 1)[1].split("}", 1)[0]
    assert "min-height: 2.5rem;" in entry_actions
    assert "height: 2.5rem;" in _rule_body(css, ".entry-actions .form-control-sm")

    project_tabs = _rule_body(css, ".project-tabs")
    assert "flex-wrap: nowrap;" in project_tabs
    assert "overflow-x: auto;" in project_tabs

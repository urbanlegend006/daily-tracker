"""Static checks for the responsive data-layout stylesheet (Section 5d, Priority A)."""

from __future__ import annotations

import re
from pathlib import Path

RESPONSIVE_CSS = Path(__file__).resolve().parents[2] / "app" / "static" / "css" / "responsive.css"


def _css() -> str:
    return RESPONSIVE_CSS.read_text(encoding="utf-8")


def _without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def test_personal_kpi_nowrap_rules_and_team_wrap_rules() -> None:
    css = _without_comments(_css())
    assert ".kpi-value-nowrap .kpi-value" in css
    assert ".kpi-value.kpi-value-wrap" in css
    nowrap_block = css.split(".kpi-value-nowrap .kpi-value", 1)[1].split("}", 1)[0]
    assert "white-space: nowrap;" in nowrap_block
    wrap_block = css.split(".kpi-value.kpi-value-wrap", 1)[1].split("}", 1)[0]
    assert "white-space: normal;" in wrap_block
    assert ".team-kpi-grid" in css


def test_table_scroll_wrapper_hint_and_column_widths() -> None:
    css = _without_comments(_css())
    assert ".responsive-table-scroll" in css
    assert "overflow-x: auto;" in css
    assert "scrollbar-width: thin;" in css
    assert "::-webkit-scrollbar" in css
    assert ".responsive-scroll-hint" in css
    for table_class, width in (
        (".responsive-table-projects table", "48rem"),
        (".responsive-table-followups table", "62rem"),
        (".responsive-table-reports table", "48rem"),
    ):
        block = css.split(table_class, 1)[1].split("}", 1)[0]
        assert f"min-width: {width};" in block


def test_entry_form_copy_panel_is_scoped_without_global_override() -> None:
    css = _without_comments(_css())
    assert ".entry-copy-form.entry-form-copy" in css
    assert ".entry-form-copy .entry-form-copy-fields" in css
    assert ".entry-form-copy .entry-form-copy-actions" in css
    assert "grid-template-columns: minmax(0, 1fr) auto;" in css
    # The inherited entry-detail pill styling must not be redefined globally here.
    assert not re.search(r"\.entry-copy-form(?!\.entry-form-copy)", css)
    blocks = [
        match.group(1)
        for match in re.finditer(r"\.entry-copy-form\.entry-form-copy\s*\{([^}]*)\}", css)
    ]
    assert any(
        "border-radius: var(--dt-radius-lg);" in body and "background: var(--dt-bg-muted);" in body
        for body in blocks
    )
    assert any("grid-template-columns: minmax(0, 1fr);" in body for body in blocks)


def test_responsive_css_uses_theme_tokens_not_hardcoded_colors() -> None:
    css = _without_comments(_css())
    assert "var(--dt-" in css
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)

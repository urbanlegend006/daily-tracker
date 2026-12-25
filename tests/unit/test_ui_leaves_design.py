"""Static checks for the leave tracker horizon, ledger and calendar design."""

from __future__ import annotations

import re
from pathlib import Path

APP_CSS = Path(__file__).resolve().parents[2] / "app" / "static" / "css" / "app.css"


def _css() -> str:
    return APP_CSS.read_text(encoding="utf-8")


def _block_at(text: str, start: int) -> str:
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


def _all_rule_bodies(text: str, selector: str) -> list[str]:
    return [
        _block_at(text, match.start())
        for match in re.finditer(rf"{re.escape(selector)}\s*\{{", text)
    ]


def test_leave_tokens_are_defined_in_both_themes() -> None:
    css = _css()
    light = _rule_body(css, ':root,\n[data-theme="light"]')
    dark = _rule_body(css, '[data-theme="dark"]')
    for token in (
        "--dt-leave-holiday-bg: var(--dt-amber-border);",
        "--dt-leave-holiday-text: var(--dt-amber-text);",
        "--dt-leave-weekend-bg: var(--dt-bg-card-hover);",
        "--dt-leave-today: var(--dt-blue-text);",
    ):
        assert token in light, token
        assert token in dark, token


def test_shared_leave_alphabet_uses_theme_tokens() -> None:
    css = _css()
    expected = {
        ".lv-type.lv-pl": ("--dt-blue-bg", "--dt-blue-text", "--dt-blue-border"),
        ".lv-type.lv-pt": ("--dt-accent-subtle", "--dt-text-link", "--dt-accent"),
        ".lv-type.lv-sk": ("--dt-amber-bg", "--dt-amber-text", "--dt-amber-border"),
        ".lv-type.lv-oh": ("--dt-green-bg", "--dt-green-text", "--dt-green-border"),
        ".lv-type.lv-ot": ("--dt-gray-bg", "--dt-gray-text", "--dt-gray-border"),
    }
    for selector, tokens in expected.items():
        body = _rule_body(css, selector)
        for token in tokens:
            assert token in body, (selector, token)

    code = _rule_body(css, ".lv-code")
    assert "min-width: 1.5rem;" in code
    assert "border-radius: var(--dt-radius-sm);" in code
    assert "font-size: 0.68rem;" in code
    assert "font-weight: 700;" in code
    assert "border-left: 3px solid currentColor;" in _rule_body(css, ".lv-half-am")
    assert "border-right: 3px solid currentColor;" in _rule_body(css, ".lv-half-pm")

    legend = _rule_body(css, ".lv-legend")
    assert "display: flex;" in legend
    assert "flex-wrap: wrap;" in legend
    assert "list-style: none;" in legend
    assert "min-width: 1.25rem;" in _rule_body(css, ".lv-legend-chip")
    assert "height: 1.25rem;" in _rule_body(css, ".lv-legend-chip")
    assert "border: 1px solid var(--lv-text, var(--dt-border-default));" in _rule_body(
        css, ".lv-legend-chip"
    )
    half_legend = _rule_body(css, ".lv-legend-half")
    assert "background: var(--dt-bg-muted);" in half_legend
    assert "border-color: var(--dt-border-control);" in half_legend
    assert "color: var(--dt-text-primary);" in half_legend
    weekend_legend = _rule_body(css, ".lv-legend-weekend")
    assert "border-color: var(--dt-border-strong);" in weekend_legend


def test_horizon_grid_tracks_states_half_days_and_sticky_scroll() -> None:
    css = _css()
    horizon = _rule_body(css, ".lv-horizon")
    assert "grid-template-columns: repeat(42, minmax(1.15rem, 1fr));" in horizon
    assert "column-gap: 2px;" in horizon
    assert "min-width: 55.525rem;" in horizon
    assert "overflow-x: auto;" in _rule_body(css, ".lv-horizon-scroll")

    day = _rule_body(css, ".lv-horizon-day")
    assert "grid-template-rows: 0.95rem 1rem 1.75rem;" in day
    assert "background: var(--dt-leave-weekend-bg);" in _rule_body(
        css, ".lv-horizon-day.is-weekend"
    )
    holiday = _rule_body(css, ".lv-horizon-day.is-holiday")
    assert "background: var(--dt-leave-holiday-bg);" in holiday
    assert "inset 0 3px 0 var(--dt-leave-holiday-text)" in holiday
    assert "inset 0 0 0 1px var(--dt-leave-holiday-text)" in holiday
    assert "box-shadow: inset 0 -2px 0 var(--dt-leave-today);" in _rule_body(
        css, ".lv-horizon-day.is-today"
    )
    combined = _rule_body(css, ".lv-horizon-day.is-holiday.is-today")
    assert "inset 0 3px 0 var(--dt-leave-holiday-text)" in combined
    assert "inset 0 0 0 1px var(--dt-leave-holiday-text)" in combined
    assert "inset 0 -2px 0 var(--dt-leave-today)" in combined
    assert ".lv-horizon-day.is-holiday .lv-horizon-date" in css
    assert "font-size: 0.74rem;" in _rule_body(css, ".lv-horizon-date")

    span = _rule_body(css, ".lv-horizon-span")
    assert "height: 1.5rem;" in span
    assert "padding: 0 0.2rem;" in span
    assert "justify-content: center;" in span
    assert "border: 1px solid var(--lv-text);" in span
    assert "border-radius: var(--dt-radius-sm);" in span
    assert "font-size: 0.68rem;" in span
    assert "font-weight: 700;" in span
    half = _rule_body(css, ".lv-horizon-span.lv-half")
    assert "border: 1px solid var(--lv-text);" in half
    assert "background: var(--lv-fill);" in half
    compact = _rule_body(css, ".lv-horizon-span.is-compact-half")
    assert "padding: 0;" in compact
    assert "font-size: 0.6rem;" in compact
    assert "letter-spacing: -0.02em;" in compact
    mark = _rule_body(css, ".lv-half-mark")
    assert "font-size: 0.82em;" in mark
    assert ".lv-horizon-span.lv-half::before" not in css
    assert "outline: 2px solid var(--dt-focus);" in _rule_body(
        css, ".lv-horizon-span:focus-visible"
    )


def test_ledger_toolbar_and_filters_rules() -> None:
    css = _css()
    toolbar = _rule_body(css, ".lv-toolbar")
    assert "position: sticky;" in toolbar
    assert "top: 3.75rem;" in toolbar
    assert "z-index: 4;" in toolbar
    assert "background: var(--dt-bg-card);" in toolbar
    assert "border: 1px solid var(--dt-border-default);" in toolbar
    assert "border-radius: var(--dt-radius-lg);" in toolbar
    assert "padding: 0.6rem 0.75rem;" in toolbar
    assert "margin-bottom: 0.75rem;" in toolbar

    period = _rule_body(css, ".lv-toolbar-period")
    assert "font-size: 1rem;" in period
    assert "font-weight: 600;" in period
    assert "font-size: 1.05rem;" in _rule_body(css, ".lv-person-days-value")
    assert "font-weight: 600;" in _rule_body(css, ".lv-person-days-value")
    assert "font-size: 0.75rem;" in _rule_body(css, ".lv-person-days-unit")
    assert "flex-basis: 100%;" in _rule_body(css, ".lv-filters[open]")

    dates = _rule_body(css, ".lv-ledger-dates")
    assert "font-size: 0.92rem;" in dates
    assert "font-weight: 600;" in dates
    assert "color: var(--dt-text-tertiary);" in _rule_body(
        css, ".lv-ledger.is-past .lv-ledger-dates"
    )
    assert "color: var(--dt-text-tertiary);" not in dates
    assert "background-color: var(--dt-accent-subtle);" in _rule_body(
        css, ".lv-ledger tr:target,\n.lv-ledger tr:target > td,\n.lv-ledger tr:target > th"
    )
    overlap = _rule_body(css, ".lv-overlap")
    assert "color: var(--dt-leave-holiday-text);" in overlap
    assert "font-size: 0.75rem;" in overlap


def test_week_table_and_month_calendar_rules() -> None:
    css = _css()
    sticky = _rule_body(css, ".lv-week-table th:first-child,\n.lv-week-table td:first-child")
    assert "position: sticky;" in sticky
    assert "max-width: 11rem;" in sticky
    assert "border-right: 1px solid var(--dt-border-strong);" in sticky
    assert "background: var(--dt-bg-card);" in sticky

    cell = _rule_body(css, ".lv-week-table tbody td.lv-week-cell")
    assert "height: 2.25rem;" in cell
    assert "background: var(--dt-leave-weekend-bg);" in _rule_body(
        css, ".lv-week-table tbody td.lv-week-cell.is-weekend"
    )
    assert "background: var(--dt-leave-holiday-bg);" in _rule_body(
        css, ".lv-week-table tbody td.lv-week-cell.is-holiday"
    )
    leave_cell = _rule_body(css, ".lv-week-table tbody td.lv-week-cell.lv-week-leave")
    assert "background: var(--lv-fill);" in leave_cell
    assert "border-color: var(--lv-text);" not in leave_cell
    today_cells = _rule_body(
        css,
        ".lv-week-table thead th.is-today,\n.lv-week-table tbody td.lv-week-cell.is-today,\n"
        ".lv-week-table tfoot td.is-today",
    )
    assert "border-right: 2px solid var(--dt-leave-today);" in today_cells
    assert "border-left: 2px solid var(--dt-leave-today);" in today_cells
    assert "box-shadow: none;" in today_cells
    assert "border-top: 2px solid var(--dt-leave-today);" in _rule_body(
        css, ".lv-week-table thead th.is-today"
    )
    assert any(
        "border-bottom: 2px solid var(--dt-leave-today);" in body
        for body in _all_rule_bodies(css, ".lv-week-table tfoot td.is-today")
    )
    footer_cells = _rule_body(css, ".lv-week-table tfoot th,\n.lv-week-table tfoot td")
    assert "background: var(--dt-accent-subtle);" in footer_cells
    assert "border-top: 2px solid var(--dt-blue-text);" in footer_cells
    footer_label = _rule_body(css, ".lv-week-table tfoot th:first-child")
    assert "color: var(--dt-text-link);" in footer_label
    assert "font-weight: 700;" in footer_label
    total_align = _rule_body(
        css,
        ".lv-week-table thead th.num,\n.lv-week-table tbody td.num,\n.lv-week-table tfoot td.num",
    )
    assert "text-align: right;" in total_align
    heavy = _rule_body(css, ".lv-week-table tfoot td.is-heavy")
    assert "color: var(--dt-amber-text);" in heavy
    assert "font-weight: 700;" in heavy

    month = _rule_body(css, ".lv-month")
    assert "display: grid;" in month
    assert "grid-template-columns: repeat(7, minmax(0, 1fr));" in month
    assert "gap: 2px;" in month
    month_day = _rule_body(css, ".lv-month-day")
    assert "min-height: 5.5rem;" in month_day
    assert "padding: 0.35rem;" in month_day
    assert "border: 1px solid var(--dt-border-default);" in month_day
    assert "border-radius: var(--dt-radius-sm);" in month_day
    assert "box-shadow: inset 0 0 0 2px var(--dt-leave-today);" in _rule_body(
        css, ".lv-month-day.is-today"
    )
    assert "display: -webkit-box;" in _rule_body(css, ".lv-month-holiday")
    assert "-webkit-line-clamp: 2;" in _rule_body(css, ".lv-month-holiday")
    chip = _rule_body(css, ".lv-month-chip")
    assert "background: var(--lv-fill);" in chip
    assert "color: var(--lv-text);" in chip
    assert "border: 1px solid var(--lv-text);" in chip
    assert "font-size: 0.68rem;" in _rule_body(css, ".lv-month-count")
    portion = _rule_body(css, ".lv-month-portion")
    assert 'font-family: "JetBrains Mono"' in portion
    assert "font-size: 0.62rem;" in portion
    assert "font-weight: 700;" in portion
    assert ".lv-month-code" not in css

    mobile = css.split("@media (max-width: 719.98px)", 1)[1]
    assert ".lv-month-weekdays {\n    display: none;" in mobile
    assert "display: flex;" in mobile
    assert ".lv-month-pad {\n    display: none;" in mobile
    assert ".lv-month-weekday {\n    display: inline;" in mobile

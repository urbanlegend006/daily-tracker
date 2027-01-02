"""Static CSS checks for the week ledger, day instrument and severity field redesign."""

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


def test_meter_track_token_is_defined_in_both_themes() -> None:
    css = _css()
    light = _rule_body(css, ':root,\n[data-theme="light"]')
    dark = _rule_body(css, '[data-theme="dark"]')
    assert "--dt-meter-track: var(--dt-bg-muted);" in light
    assert "--dt-meter-track: var(--dt-bg-muted);" in dark


def test_week_ledger_css_encodes_layout_states_and_responsive_scroll() -> None:
    css = _css()
    scroller = _rule_body(css, ".week-ledger-scroll")
    assert "overflow-x: auto;" in scroller
    assert "scroll-snap-type: x mandatory;" in scroller

    day = _rule_body(css, ".week-day")
    assert "flex: 0 0 9.5rem;" in day
    assert "width: 9.5rem;" in day
    assert "min-width: 9.5rem;" in day
    assert "scroll-snap-align: start;" in day

    assert "background: var(--dt-bg-muted);" in _rule_body(css, ".week-day.is-weekend")
    today = _rule_body(css, ".week-day.is-today")
    assert "background: var(--dt-accent-subtle);" in today
    assert "box-shadow: inset 0 2px 0 var(--dt-accent);" in today
    assert "box-shadow: inset 0 2px 0 var(--dt-amber);" in _rule_body(css, ".week-day.is-missing")

    track = _rule_body(css, ".week-day-meter-track")
    assert "height: 6px;" in track
    assert "background: var(--dt-meter-track);" in track
    assert "border: 1px solid var(--dt-border-default);" in track
    over = _rule_body(css, ".week-day-meter.is-over .week-day-meter-track")
    assert "border-color: var(--dt-amber-border);" in over
    fill = _rule_body(css, ".week-day-meter-fill")
    assert "background: var(--dt-brand);" in fill
    dark_fill = _rule_body(css, '[data-theme="dark"] .week-day-meter-fill')
    assert "background: var(--dt-accent);" in dark_fill

    hover = _rule_body(css, ".week-day-link[href]:hover")
    assert "background: var(--dt-bg-card-hover);" in hover
    assert "transform" not in hover

    # From 992px the strip is a 7-column grid, but tracks keep a safe minimum
    # width and the scroller stays available so narrow desktops do not clip.
    assert "repeat(7, minmax(8rem, 1fr));" in css
    assert "flex: initial;\n    width: auto;\n    min-width: 0;" in css
    assert "scroll-snap-type: none;" in css


def test_day_instrument_and_metric_rail_css_contracts() -> None:
    css = _css()
    instrument = _rule_body(css, ".day-instrument")
    assert "border: 1px solid var(--dt-border-default);" in instrument
    assert "border-radius: var(--dt-radius-lg);" in instrument
    assert "background: var(--dt-bg-card);" in instrument

    figure = _rule_body(css, ".day-figure-value,\n.day-figure .kpi-value")
    assert "font-size: 1.5rem;" in figure
    assert "font-weight: 600;" in figure
    assert "font-variant-numeric: tabular-nums;" in figure

    summary = _rule_body(css, ".day-instrument-summary")
    assert "margin: 0.85rem 0 0;" in summary
    assert "color: var(--dt-text-secondary);" in summary
    assert "font-size: 0.9375rem;" in summary

    meter = _rule_body(css, ".day-meter")
    assert "gap: 2px;" in meter
    assert "height: 8px;" in meter
    assert "background: var(--dt-meter-track);" in meter
    assert "background: var(--dt-brand);" in _rule_body(css, ".day-meter-project")
    assert "background: var(--dt-accent);" in _rule_body(
        css, '[data-theme="dark"] .day-meter-project'
    )
    assert "background: var(--dt-accent-cyan);" in _rule_body(css, ".day-meter-nonproject")
    assert "background: var(--dt-gray);" in _rule_body(css, ".day-meter-unaccounted")
    assert "color: var(--dt-amber-text);" in _rule_body(css, ".day-overtime")

    rail = _rule_body(css, ".metric-rail")
    assert "grid-template-columns: repeat(3, minmax(0, 1fr));" in rail
    assert "border: 1px solid var(--dt-border-default);" in rail
    assert "overflow: visible;" in rail

    cell = _rule_body(css, ".metric-rail .kpi-card")
    assert "padding: 0.85rem 1rem;" in cell
    assert "overflow: visible;" in cell
    assert "border: 0;" in cell
    assert "border-radius: 0;" in cell
    assert "background-color: var(--dt-bg-card);" in cell
    assert "box-shadow: none;" in cell

    hover = _rule_body(css, ".metric-rail .kpi-card:hover,\n.metric-rail .kpi-card:focus-within")
    assert "z-index: 1090;" in hover
    assert "transform: none;" in hover
    assert "box-shadow: none;" in hover

    assert ".metric-rail .kpi-card::before" not in css
    assert "font-size: 1.25rem;" in _rule_body(css, ".metric-rail .kpi-value")
    assert "min-width: 25px;" in _rule_body(css, ".metric-rail .metric-help")
    assert "min-height: 25px;" in _rule_body(css, ".metric-rail .metric-help")

    # The global help icon keeps its original size; only cells inside the rail get the
    # 1px safety margin that prevents fractional sub-24px measurements mid-animation.
    base_help = _rule_body(css, ".metric-help")
    assert "min-width: 24px;" in base_help
    assert "min-height: 24px;" in base_help

    rail_bodies = re.findall(r"\.metric-rail\s*\{([^}]*)\}", css)
    assert any("grid-template-columns: repeat(2, minmax(0, 1fr));" in body for body in rail_bodies)


def test_dashboard_shift_docket_css_contracts() -> None:
    css = _css()
    sheet = _rule_body(css, ".dashboard-day-sheet")
    assert "display: grid;" in sheet
    assert "border: 1px solid var(--dt-border-default);" in sheet
    assert "border-radius: var(--dt-radius-lg);" in sheet
    assert "background: var(--dt-bg-card);" in sheet
    assert "box-shadow: var(--dt-shadow-sm);" in sheet
    assert "grid-template-columns: 7rem minmax(0, 1fr) minmax(18rem, 21rem);" in css

    date = _rule_body(css, ".day-sheet-date")
    assert "box-shadow: inset 0 3px 0 var(--dt-accent);" in date
    assert "border-bottom: 1px solid var(--dt-border-default);" in date
    day = _rule_body(css, ".day-sheet-day")
    assert "font-size: 2rem;" in day
    assert "font-weight: 700;" in day
    assert "line-height: 1;" in day
    assert "font-size: 0.7rem;" in _rule_body(css, ".day-sheet-month,\n.day-sheet-weekday")

    main = _rule_body(css, ".day-sheet-main")
    assert "padding: 1.1rem 1.25rem;" in main
    embedded = _rule_body(css, ".dashboard-day-sheet .day-instrument")
    assert "padding: 0;" in embedded
    assert "border: 0;" in embedded
    assert "box-shadow: none;" in embedded
    attention = _rule_body(css, ".dashboard-day-sheet .needs-attention")
    assert "background: var(--dt-bg-muted);" in attention
    assert "box-shadow: none;" in attention
    row = _rule_body(css, ".dashboard-day-sheet .needs-attention-item")
    assert "padding: 0.7rem 0.45rem;" in row
    hover = _rule_body(
        css,
        ".dashboard-day-sheet .needs-attention-item:hover,\n"
        ".dashboard-day-sheet .needs-attention-item:focus-within",
    )
    assert "background: var(--dt-bg-card-hover);" in hover
    assert "box-shadow: inset 3px 0 0 var(--dt-accent);" in hover
    assert "transform" not in row and "transform" not in hover


def test_risk_matrix_css_contracts() -> None:
    css = _css()
    table = _rule_body(css, ".risk-matrix")
    assert "border-collapse: collapse;" in table

    cell = next(body for body in _all_rule_bodies(css, ".risk-matrix td") if "width:" in body)
    assert "width: 2.5rem;" in cell
    assert "height: 2.5rem;" in cell
    assert "font-size: 0.95rem;" in cell
    assert "font-weight: 700;" in cell
    assert 'font-family: "JetBrains Mono"' in cell

    assert "color: #ffffff;" in _rule_body(css, ".risk-matrix td.tone-critical")
    dark = _rule_body(css, '[data-theme="dark"] .risk-matrix td.tone-critical')
    assert "background-color: #c3384a;" in dark
    assert "color: #ffffff;" in dark
    assert "color: var(--dt-red-text);" not in _rule_body(css, ".risk-matrix td.tone-critical")

    for count, thickness in ((1, 1), (2, 2), (3, 3), (4, 4)):
        rule = _rule_body(css, f".risk-matrix td.is-count-{count}")
        assert f"box-shadow: inset 0 -{thickness}px 0 currentColor;" in rule

    hover = _rule_body(css, ".risk-matrix td:hover,\n.risk-matrix td:focus-visible")
    assert "outline: 3px solid var(--dt-focus);" in hover
    assert "outline-offset: -3px;" in hover
    assert "transform" not in hover and "scale" not in hover

    corner = _rule_body(css, ".risk-matrix thead th.risk-matrix-corner")
    assert "font-size: 0.68rem;" in corner
    assert "white-space: nowrap;" in corner
    assert "white-space: normal;" in css
    assert "font-size: 1.75rem;" in _rule_body(css, ".matrix-total")
    assert "display: flex;" in _rule_body(css, ".risk-matrix-legend")
    assert "flex-wrap: wrap;" in _rule_body(css, ".risk-matrix-legend")


def test_nav_active_and_empty_state_drop_decorative_gradients() -> None:
    css = _css()
    active = _rule_body(css, ".app-sidebar .nav-link.active")
    assert "background: var(--dt-accent-subtle);" in active
    assert "border-left-color: var(--dt-accent);" in active
    assert "border-radius: var(--dt-radius-sm);" in active
    assert "background-image" not in active
    assert "box-shadow" not in active
    assert "radius-full" not in active

    empty = _rule_body(css, ".empty-state")
    assert "border: 1px dashed var(--dt-border-strong);" in empty
    assert "background-image" not in empty

    # Tokens stay declared even though these components no longer consume them.
    for token in ("--dt-glass-surface:", "--dt-glass-shadow:", "--dt-accent-gradient:"):
        assert token in css
        assert css.count(token) >= 2

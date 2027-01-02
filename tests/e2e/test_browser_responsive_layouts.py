# ruff: noqa: F401, F811
"""Browser checks for responsive data layouts (Section 5d, Priority A)."""

import sqlite3
from pathlib import Path

from tests.e2e.browser_support import (
    Page,
    console_errors,
    expect,
    live_database,
    live_server,
    login,
    sign_out,
    use_actor,
)

MOBILE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}


def _no_document_overflow(page: Page, label: str) -> None:
    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0, (
        label,
        overflow,
        page.evaluate(
            """() => [...document.querySelectorAll('body *')]
              .map((el) => ({
                tag: el.tagName,
                cls: String(el.className || '').slice(0, 80),
                right: el.getBoundingClientRect().right,
              }))
              .filter((item) => item.right > window.innerWidth + 1)
              .slice(0, 12)"""
        ),
    )


def _personal_kpi_metrics(page: Page) -> list[dict[str, object]]:
    return page.evaluate(
        """() => {
          const root = document.querySelector('#tab-my-overview') || document;
          return [...root.querySelectorAll('[data-primary-metrics] .kpi-card')].map((card) => {
            const value = card.querySelector('.kpi-value');
            if (!value) return null;
            const valueRect = value.getBoundingClientRect();
            const cardRect = card.getBoundingClientRect();
            const style = getComputedStyle(value);
            const lineHeight = parseFloat(style.lineHeight) || parseFloat(style.fontSize) * 1.2;
            const range = document.createRange();
            range.selectNodeContents(value);
            const rects = [...range.getClientRects()].filter(
              (rect) => rect.width > 0 && rect.height > 0
            );
            return {
              text: value.textContent.trim(),
              valueHeight: valueRect.height,
              lineHeight,
              lines: new Set(rects.map((rect) => Math.round(rect.top))).size,
              scrollWidth: value.scrollWidth,
              clientWidth: value.clientWidth,
              valueLeft: valueRect.left,
              valueRight: valueRect.right,
              cardLeft: cardRect.left,
              cardRight: cardRect.right,
              whiteSpace: style.whiteSpace,
              viewport: window.innerWidth,
            };
          }).filter(Boolean);
        }"""
    )


def _team_over_capacity_metrics(page: Page) -> dict[str, object]:
    metrics = page.evaluate(
        """() => {
          const card = [...document.querySelectorAll('#team-dashboard .kpi-card')].find(
            (node) => node.textContent.includes('Over capacity')
          );
          if (!card) return null;
          const value = card.querySelector('.kpi-value');
          const style = getComputedStyle(value);
          const valueRect = value.getBoundingClientRect();
          const cardRect = card.getBoundingClientRect();
          const range = document.createRange();
          range.selectNodeContents(value);
          const rects = [...range.getClientRects()].filter(
            (rect) => rect.width > 0 && rect.height > 0
          );
          return {
            text: card.textContent.trim(),
            whiteSpace: style.whiteSpace,
            fontSize: parseFloat(style.fontSize),
            lineHeight: parseFloat(style.lineHeight) || parseFloat(style.fontSize) * 1.2,
            height: valueRect.height,
            lines: new Set(rects.map((rect) => Math.round(rect.top))).size,
            scrollWidth: value.scrollWidth,
            clientWidth: value.clientWidth,
            valueRight: valueRect.right,
            cardRight: cardRect.right,
            viewport: window.innerWidth,
          };
        }"""
    )
    assert metrics is not None
    return metrics


def test_kpi_values_stay_intact_and_team_over_capacity_wraps_readably(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    for label, viewport in (("desktop", DESKTOP), ("mobile", MOBILE)):
        page.set_viewport_size(viewport)
        if label == "desktop":
            login(page, live_server, "john")
        else:
            page.goto(f"{live_server}/", wait_until="load")
        if page.locator("#tab-my-overview-btn").count():
            page.click("#tab-my-overview-btn")
            expect(page.locator("#tab-my-overview")).to_be_visible()
        page.goto(
            f"{live_server}/?personal_period=custom&personal_start_date=2026-11-01"
            "&personal_end_date=2026-11-30",
            wait_until="load",
        )
        _no_document_overflow(page, f"personal dashboard {label}")
        metrics = _personal_kpi_metrics(page)
        assert metrics, label
        assert any(" h" in str(item["text"]) or "%" in str(item["text"]) for item in metrics)
        for item in metrics:
            assert item["text"], item
            assert item["whiteSpace"] == "nowrap", (label, item)
            assert item["lines"] == 1, (label, item)
            assert float(item["valueHeight"]) <= float(item["lineHeight"]) * 1.4, (label, item)
            assert float(item["scrollWidth"]) <= float(item["clientWidth"]) + 1, (label, item)
            assert float(item["valueLeft"]) >= float(item["cardLeft"]) - 1, (label, item)
            assert float(item["valueRight"]) <= float(item["cardRight"]) + 1, (label, item)
            assert float(item["valueRight"]) <= float(item["viewport"]) + 1, (label, item)
    sign_out(page)

    use_actor(page, live_server, "admin1")
    for label, viewport in (("desktop", DESKTOP), ("mobile", MOBILE)):
        page.set_viewport_size(viewport)
        page.goto(f"{live_server}/?team_period=7&work_date=2026-11-16", wait_until="load")
        _no_document_overflow(page, f"team dashboard {label}")
        metrics = _team_over_capacity_metrics(page)
        assert "affected" in str(metrics["text"]), metrics
        assert "engineers" in str(metrics["text"]), metrics
        assert metrics["whiteSpace"] == "normal", metrics
        assert 1 <= int(metrics["lines"]) <= 4, metrics
        assert float(metrics["fontSize"]) >= 14, metrics
        assert (
            float(metrics["height"]) <= int(metrics["lines"]) * float(metrics["lineHeight"]) * 1.6
        )
        assert float(metrics["scrollWidth"]) <= float(metrics["clientWidth"]) + 1, metrics
        assert float(metrics["valueRight"]) <= float(metrics["cardRight"]) + 1, metrics
        assert float(metrics["cardRight"]) <= float(metrics["viewport"]) + 1, metrics
    sign_out(page)
    assert console_errors == []


def test_high_density_tables_scroll_inside_wrapper_with_mobile_hint(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    cases = [
        ("/projects", "responsive-table-projects", "Code"),
        ("/followups", "responsive-table-followups", "Summary"),
        ("/reports", "responsive-table-reports", "Dataset"),
    ]
    use_actor(page, live_server, "admin1")
    page.set_viewport_size(MOBILE)
    for path, table_class, first_header in cases:
        page.goto(f"{live_server}{path}", wait_until="load")
        _no_document_overflow(page, f"{path} mobile")
        hint = page.locator("[data-responsive-scroll-hint]")
        expect(hint).to_have_count(1)
        expect(hint).to_be_visible()
        expect(hint).to_contain_text("Swipe horizontally")
        wrapper = page.locator(f".responsive-table-scroll.{table_class}")
        expect(wrapper).to_have_count(1)
        expect(wrapper).to_be_visible()
        expect(wrapper.locator("thead th").first).to_contain_text(first_header)
        expect(wrapper.locator("tbody tr").first).to_be_visible()
        metrics = wrapper.evaluate(
            """(el) => ({
              clientWidth: el.clientWidth,
              scrollWidth: el.scrollWidth,
              overflowX: getComputedStyle(el).overflowX,
              right: el.getBoundingClientRect().right,
              viewport: window.innerWidth,
            })"""
        )
        assert metrics["overflowX"] == "auto", (path, metrics)
        assert metrics["scrollWidth"] > metrics["clientWidth"], (path, metrics)
        assert float(metrics["right"]) <= float(metrics["viewport"]) + 1, (path, metrics)
        wrapper.evaluate("(el) => { el.scrollLeft = 120; }")
        assert wrapper.evaluate("(el) => el.scrollLeft") > 0, path

    page.set_viewport_size(DESKTOP)
    for path, table_class, _first_header in cases:
        page.goto(f"{live_server}{path}", wait_until="load")
        _no_document_overflow(page, f"{path} desktop")
        expect(page.locator("[data-responsive-scroll-hint]")).to_be_hidden()
        expect(page.locator(f".responsive-table-scroll.{table_class}")).to_be_visible()
    sign_out(page)
    assert console_errors == []


def test_entry_form_copy_panel_is_compact_and_entry_detail_is_untouched(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    page.set_viewport_size(MOBILE)
    login(page, live_server, "john")
    page.goto(f"{live_server}/entries/new?work_date=2026-11-30", wait_until="load")
    _no_document_overflow(page, "entry form mobile")
    panel = page.locator("form.entry-form-copy")
    expect(panel).to_be_visible()
    expect(panel).to_have_attribute("aria-label", "Copy a previous entry")
    expect(panel.locator("#copy-source")).to_be_visible()
    expect(panel.locator("#copy-date")).to_be_visible()
    expect(panel.locator("label[for='copy-source']")).to_have_text("Copy previous entry")
    expect(panel.locator("label[for='copy-date']")).to_have_text("Into date")
    expect(panel.locator("button[type='submit']")).to_have_count(2)

    def panel_metrics() -> dict[str, object]:
        return panel.evaluate(
            """(el) => {
              const style = getComputedStyle(el);
              const rect = el.getBoundingClientRect();
              const controls = [...el.querySelectorAll(
                'select, input:not([type="hidden"]), button'
              )]
                .map((control) => {
                  const box = control.getBoundingClientRect();
                  return {left: box.left, right: box.right, width: box.width, height: box.height};
                });
              return {
                borderRadius: parseFloat(style.borderRadius),
                display: style.display,
                left: rect.left,
                right: rect.right,
                width: rect.width,
                height: rect.height,
                viewport: window.innerWidth,
                controls,
              };
            }"""
        )

    mobile = panel_metrics()
    assert mobile["display"] == "grid", mobile
    assert float(mobile["borderRadius"]) <= 20, mobile
    assert float(mobile["left"]) >= 0, mobile
    assert float(mobile["right"]) <= float(mobile["viewport"]) + 1, mobile
    assert float(mobile["height"]) <= 360, mobile
    controls = mobile["controls"]
    assert controls and all(float(c["height"]) >= 24 for c in controls), controls
    assert all(
        float(c["left"]) >= float(mobile["left"]) - 1
        and float(c["right"]) <= float(mobile["right"]) + 1
        for c in controls
    ), controls
    buttons = panel.locator("button")
    for index in range(buttons.count()):
        box = buttons.nth(index).bounding_box()
        assert box is not None
        assert box["width"] >= float(mobile["width"]) * 0.65, (index, box, mobile["width"])

    page.set_viewport_size(DESKTOP)
    page.goto(f"{live_server}/entries/new?work_date=2026-11-30", wait_until="load")
    _no_document_overflow(page, "entry form desktop")
    desktop = panel_metrics()
    assert desktop["display"] == "grid", desktop
    assert float(desktop["borderRadius"]) <= 20, desktop
    assert float(desktop["height"]) <= 130, desktop
    assert float(desktop["height"]) > 40, desktop
    assert float(desktop["right"]) <= float(desktop["viewport"]) + 1, desktop

    with sqlite3.connect(live_database) as connection:
        row = connection.execute(
            "SELECT d.id FROM daily_entries d JOIN users u ON u.id = d.user_id "
            "WHERE u.username = 'john' ORDER BY d.id LIMIT 1"
        ).fetchone()
    assert row is not None
    entry_id = int(row[0])
    for label, viewport in (("mobile", MOBILE), ("desktop", DESKTOP)):
        page.set_viewport_size(viewport)
        page.goto(f"{live_server}/entries/{entry_id}", wait_until="load")
        copy_form = page.locator(".entry-actions .entry-copy-form")
        expect(copy_form).to_be_visible()
        assert copy_form.evaluate("(el) => el.classList.contains('entry-form-copy')") is False
        radius = copy_form.evaluate("(el) => parseFloat(getComputedStyle(el).borderRadius)")
        assert radius >= 100, (label, radius)
        expect(page.locator("#copy-to")).to_be_visible()
        expect(copy_form.locator("button[type='submit']")).to_contain_text("Copy to new draft")
    sign_out(page)
    assert console_errors == []


def test_responsive_layouts_light_and_dark_sanity(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    use_actor(page, live_server, "admin1")
    page.set_viewport_size(MOBILE)
    panel_backgrounds: dict[str, str] = {}
    hint_colors: dict[str, str] = {}
    for theme in ("light", "dark"):
        page.goto(f"{live_server}/", wait_until="load")
        page.evaluate("(value) => localStorage.setItem('dt-theme', value)", theme)
        page.goto(f"{live_server}/?team_period=7&work_date=2026-11-16", wait_until="load")
        assert page.evaluate("() => document.documentElement.dataset.theme") == theme
        _no_document_overflow(page, f"team dashboard {theme}")
        expect(page.locator(".kpi-card .kpi-value").first).to_be_visible()
        metrics = _team_over_capacity_metrics(page)
        assert metrics["whiteSpace"] == "normal", (theme, metrics)

        page.goto(f"{live_server}/reports", wait_until="load")
        _no_document_overflow(page, f"reports {theme}")
        hint = page.locator(".responsive-scroll-hint").first
        expect(hint).to_be_visible()
        hint_colors[theme] = hint.evaluate("(el) => getComputedStyle(el).color")
        assert hint_colors[theme] not in {"rgba(0, 0, 0, 0)", "transparent"}
        wrapper = page.locator(".responsive-table-scroll.responsive-table-reports")
        assert wrapper.evaluate("(el) => getComputedStyle(el).overflowX") == "auto"
        assert wrapper.evaluate("(el) => el.scrollWidth > el.clientWidth")
    sign_out(page)

    use_actor(page, live_server, "john")
    for theme in ("light", "dark"):
        page.goto(f"{live_server}/", wait_until="load")
        page.evaluate("(value) => localStorage.setItem('dt-theme', value)", theme)
        page.goto(f"{live_server}/entries/new?work_date=2026-11-30", wait_until="load")
        assert page.evaluate("() => document.documentElement.dataset.theme") == theme
        _no_document_overflow(page, f"entry form {theme}")
        panel = page.locator("form.entry-form-copy")
        expect(panel).to_be_visible()
        assert panel.evaluate("(el) => parseFloat(getComputedStyle(el).borderRadius)") <= 20
        panel_backgrounds[theme] = panel.evaluate("(el) => getComputedStyle(el).backgroundColor")
        assert panel_backgrounds[theme] not in {"rgba(0, 0, 0, 0)", "transparent"}

    assert panel_backgrounds["light"] != panel_backgrounds["dark"], panel_backgrounds
    assert hint_colors["light"] != hint_colors["dark"], hint_colors
    sign_out(page)
    assert console_errors == []

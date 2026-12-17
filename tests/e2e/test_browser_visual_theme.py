# ruff: noqa: F401, F811
"""Browser checks for the visual theme foundation: glass, motion, and login backdrop."""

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
    playwright_api,
    sign_out,
    use_actor,
)


def _alpha(color: str) -> float:
    match = re.fullmatch(r"rgba?\(([^)]+)\)", color.strip())
    assert match is not None, color
    parts = [part.strip() for part in match.group(1).split(",")]
    return float(parts[3]) if len(parts) == 4 else 1.0


def _backdrop_state(page: Page) -> dict[str, object]:
    return page.evaluate(
        """() => {
          const el = document.querySelector('.auth-backdrop');
          if (!el) return {exists: false};
          const style = getComputedStyle(el);
          const before = getComputedStyle(el, '::before');
          const after = getComputedStyle(el, '::after');
          const rect = el.getBoundingClientRect();
          return {
            exists: true,
            display: style.display,
            visibility: style.visibility,
            opacity: style.opacity,
            zIndex: style.zIndex,
            image: style.backgroundImage,
            backgroundColor: style.backgroundColor,
            patternImage: before.backgroundImage,
            patternSize: before.backgroundSize,
            animation: after.animationName,
            rect: {width: rect.width, height: rect.height},
            viewport: {width: window.innerWidth, height: window.innerHeight},
            overflow: document.documentElement.scrollWidth - window.innerWidth,
          };
        }"""
    )


def test_glass_chrome_and_solid_data_surfaces(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.goto(f"{live_server}/login", wait_until="load")
    supports_glass = page.evaluate(
        "() => CSS.supports('backdrop-filter', 'blur(1px)') ||"
        " CSS.supports('-webkit-backdrop-filter', 'blur(1px)')"
    )
    auth = page.evaluate(
        """() => {
          const read = (selector) => {
            const el = document.querySelector(selector);
            if (!el) return null;
            const style = getComputedStyle(el);
            return {
              backdrop: style.backdropFilter || style.webkitBackdropFilter || 'none',
              backgroundColor: style.backgroundColor,
            };
          };
          return {
            panel: read('.auth-panel'),
            hero: read('.auth-hero'),
            card: read('.auth-card'),
          };
        }"""
    )
    assert auth["panel"] is not None and auth["hero"] is not None and auth["card"] is not None
    if supports_glass:
        assert "blur(" in auth["panel"]["backdrop"], auth
        assert "blur(" in auth["hero"]["backdrop"], auth
        assert _alpha(auth["panel"]["backgroundColor"]) < 1, auth
    else:
        assert _alpha(auth["panel"]["backgroundColor"]) == 1, auth

    rules = page.evaluate(
        """() => {
          const result = {header: null, sidebar: null, panel: null, supports: null};
          for (const sheet of document.styleSheets) {
            let rules;
            try { rules = sheet.cssRules; } catch (error) { continue; }
            for (const rule of rules) {
              if (rule.type === CSSRule.STYLE_RULE) {
                if (rule.selectorText === '.app-header' && result.header === null) {
                  result.header = rule.style.background || rule.style.backgroundColor;
                }
                if (rule.selectorText === '.app-sidebar' && result.sidebar === null) {
                  result.sidebar = rule.style.background || rule.style.backgroundColor;
                }
                if (rule.selectorText === '.auth-panel' && result.panel === null) {
                  result.panel = rule.style.background || rule.style.backgroundColor;
                }
              } else if (
                rule.type === CSSRule.SUPPORTS_RULE &&
                (rule.conditionText || '').includes('backdrop-filter') &&
                result.supports === null
              ) {
                result.supports = rule.cssText;
              }
            }
          }
          return result;
        }"""
    )
    assert "--dt-bg-header" in (rules["header"] or ""), rules
    assert "--dt-bg-sidebar" in (rules["sidebar"] or ""), rules
    assert "--dt-bg-card" in (rules["panel"] or ""), rules
    assert rules["supports"] is not None and "backdrop-filter" in rules["supports"]

    login(page, live_server, "manager")
    page.goto(f"{live_server}/", wait_until="load")
    shell = page.evaluate(
        """() => {
          const read = (selector) => {
            const el = document.querySelector(selector);
            if (!el) return null;
            const style = getComputedStyle(el);
            return {
              backdrop: style.backdropFilter || style.webkitBackdropFilter || 'none',
              backgroundColor: style.backgroundColor,
            };
          };
          return {
            header: read('.app-header'),
            sidebar: read('#sidebar'),
            kpi: read('.kpi-card'),
            toolbar: read('.dashboard-toolbar'),
          };
        }"""
    )
    assert shell["header"] is not None and shell["sidebar"] is not None
    assert shell["kpi"] is not None and shell["toolbar"] is not None
    for name in ("header", "sidebar", "kpi"):
        if supports_glass:
            assert "blur(" in shell[name]["backdrop"], (name, shell[name])
            assert _alpha(shell[name]["backgroundColor"]) < 1, (name, shell[name])
        else:
            assert _alpha(shell[name]["backgroundColor"]) == 1, (name, shell[name])
    assert shell["toolbar"]["backdrop"] == "none", shell["toolbar"]
    assert _alpha(shell["toolbar"]["backgroundColor"]) == 1, shell["toolbar"]

    page.goto(f"{live_server}/entries/new?work_date=2026-11-30", wait_until="load")
    solid = page.evaluate(
        """() => ({
          input: getComputedStyle(document.querySelector('.form-control')).backdropFilter,
          workRow: getComputedStyle(document.querySelector('.work-row')).backdropFilter,
        })"""
    )
    assert solid == {"input": "none", "workRow": "none"}, solid

    page.goto(f"{live_server}/projects", wait_until="load")
    table_backdrop = page.evaluate(
        "() => getComputedStyle(document.querySelector('.table')).backdropFilter"
    )
    assert table_backdrop == "none", table_backdrop
    sign_out(page)
    assert console_errors == []


def test_login_backdrop_is_visible_in_light_dark_and_mobile(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))
    page.set_viewport_size({"width": 1440, "height": 900})

    page.goto(f"{live_server}/login", wait_until="networkidle")
    page.evaluate("() => localStorage.setItem('dt-theme', 'light')")
    page.reload(wait_until="networkidle")
    expect(page.locator(".auth-backdrop")).to_be_visible()
    light = _backdrop_state(page)
    assert light["exists"] is True
    assert light["display"] != "none" and light["visibility"] == "visible", light
    assert light["zIndex"] == "-1", light
    assert "radial-gradient" in str(light["image"]), light
    assert "linear-gradient" in str(light["patternImage"]), light
    assert "radial-gradient" in str(light["patternImage"]), light
    assert light["animation"] == "dtAuthDrift", light
    assert light["rect"]["width"] >= light["viewport"]["width"] - 1, light
    assert light["rect"]["height"] >= light["viewport"]["height"] - 1, light
    assert light["overflow"] <= 0, light

    page.evaluate("() => localStorage.setItem('dt-theme', 'dark')")
    page.reload(wait_until="networkidle")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    dark = _backdrop_state(page)
    assert dark["exists"] is True
    assert dark["display"] != "none" and dark["visibility"] == "visible", dark
    assert "radial-gradient" in str(dark["image"]), dark
    assert "linear-gradient" in str(dark["patternImage"]), dark
    assert dark["image"] != light["image"], (light, dark)
    assert dark["patternImage"] != light["patternImage"], (light, dark)
    assert dark["overflow"] <= 0, dark

    page.set_viewport_size({"width": 390, "height": 844})
    page.reload(wait_until="networkidle")
    expect(page.locator(".auth-hero")).to_be_hidden()
    expect(page.locator(".auth-backdrop")).to_be_visible()
    mobile = _backdrop_state(page)
    assert mobile["display"] != "none" and mobile["visibility"] == "visible", mobile
    assert mobile["rect"]["width"] >= 390, mobile
    assert mobile["rect"]["height"] >= 844, mobile
    assert mobile["overflow"] <= 0, mobile
    card = page.locator(".auth-card").bounding_box()
    assert card is not None and card["x"] >= -1 and card["x"] + card["width"] <= 391, card
    assert requests and all(url.startswith(live_server) for url in requests), requests
    assert console_errors == []


def test_reduced_motion_clamps_visual_theme_motion(
    browser: playwright_api.Browser, live_server: str
) -> None:
    context = browser.new_context(reduced_motion="reduce")
    try:
        page = context.new_page()
        page.goto(f"{live_server}/login", wait_until="load")
        login_state = page.evaluate(
            """() => {
              const button = getComputedStyle(document.querySelector('.btn-primary'));
              const backdrop = document.querySelector('.auth-backdrop');
              const after = getComputedStyle(backdrop, '::after');
              const card = getComputedStyle(document.querySelector('.auth-card'));
              return {
                transition: button.transitionDuration,
                afterAnimation: after.animationName,
                afterTransform: after.transform,
                cardAnimation: card.animationName,
              };
            }"""
        )
        assert login_state["transition"] in {"0.01ms", "1e-05s", "0s"}, login_state
        assert login_state["afterAnimation"] == "none", login_state
        assert login_state["afterTransform"] in {"none", "matrix(1, 0, 0, 1, 0, 0)"}, login_state
        assert login_state["cardAnimation"] == "none", login_state

        use_actor(page, live_server, "manager")
        page.goto(f"{live_server}/", wait_until="load")
        page.locator(".kpi-card").first.hover()
        page.wait_for_timeout(100)
        dash_state = page.evaluate(
            """() => {
              const button = getComputedStyle(document.querySelector('.btn'));
              const card = getComputedStyle(document.querySelector('.kpi-card'));
              const main = getComputedStyle(document.querySelector('.app-main'));
              return {
                transition: button.transitionDuration,
                cardAnimation: card.animationName,
                cardTransform: card.transform,
                mainAnimation: main.animationName,
              };
            }"""
        )
        assert dash_state["transition"] in {"0.01ms", "1e-05s", "0s"}, dash_state
        assert dash_state["cardAnimation"] == "none", dash_state
        assert dash_state["cardTransform"] in {"none", "matrix(1, 0, 0, 1, 0, 0)"}, dash_state
        assert dash_state["mainAnimation"] == "none", dash_state
    finally:
        context.close()


def test_visual_theme_shell_geometry_and_motion_defaults(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{live_server}/login", wait_until="load")
    expect(page.locator(".auth-hero")).to_be_visible()
    login_overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert login_overflow <= 0, login_overflow

    login(page, live_server, "manager")
    page.goto(f"{live_server}/", wait_until="load")
    desktop = page.evaluate(
        """() => {
          const header = document.querySelector('.app-header');
          const sidebar = document.querySelector('#sidebar');
          const main = document.querySelector('.app-main');
          const headerRect = header.getBoundingClientRect();
          const sidebarRect = sidebar.getBoundingClientRect();
          const mainRect = main.getBoundingClientRect();
          const kpi = getComputedStyle(document.querySelector('.kpi-card'));
          const button = getComputedStyle(document.querySelector('.btn'));
          return {
            headerPosition: getComputedStyle(header).position,
            headerTop: headerRect.top,
            headerHeight: headerRect.height,
            sidebarPosition: getComputedStyle(sidebar).position,
            sidebarTop: sidebarRect.top,
            sidebarLeft: sidebarRect.left,
            sidebarWidth: sidebarRect.width,
            mainLeft: mainRect.left,
            mainRight: mainRect.right,
            overflow: document.documentElement.scrollWidth - window.innerWidth,
            kpiAnimation: kpi.animationName,
            buttonTransition: button.transitionDuration,
          };
        }"""
    )
    assert desktop["headerPosition"] == "fixed", desktop
    assert abs(desktop["headerTop"]) <= 1 and abs(desktop["headerHeight"] - 60) <= 1, desktop
    assert desktop["sidebarPosition"] == "fixed", desktop
    assert abs(desktop["sidebarTop"] - 60) <= 1, desktop
    assert abs(desktop["sidebarLeft"]) <= 1 and abs(desktop["sidebarWidth"] - 240) <= 1, desktop
    assert desktop["mainLeft"] >= desktop["sidebarWidth"] - 1, desktop
    assert desktop["mainRight"] <= 1440, desktop
    assert desktop["overflow"] <= 0, desktop
    assert desktop["kpiAnimation"] == "dtCardFadeUp", desktop
    durations = [
        float(part.strip().removesuffix("s"))
        for part in str(desktop["buttonTransition"]).split(",")
        if part.strip()
    ]
    assert durations and any(duration > 0 for duration in durations), desktop

    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server}/", wait_until="load")
    expect(page.locator("#sidebar")).to_be_hidden()
    mobile = page.evaluate(
        """() => {
          const header = document.querySelector('.app-header').getBoundingClientRect();
          const main = document.querySelector('.app-main').getBoundingClientRect();
          return {
            headerTop: header.top,
            headerHeight: header.height,
            mainLeft: main.left,
            mainRight: main.right,
            overflow: document.documentElement.scrollWidth - window.innerWidth,
          };
        }"""
    )
    assert abs(mobile["headerTop"]) <= 1 and abs(mobile["headerHeight"] - 60) <= 1, mobile
    assert mobile["mainLeft"] >= -1 and mobile["mainRight"] <= 391, mobile
    assert mobile["overflow"] <= 0, mobile
    sign_out(page)
    assert console_errors == []


def test_admin_sidebar_still_fits_at_laptop_height(
    page: Page, live_server: str, console_errors: list[str]
) -> None:
    page.set_viewport_size({"width": 1249, "height": 715})
    use_actor(page, live_server, "admin1")
    page.goto(f"{live_server}/", wait_until="load")
    metrics = page.evaluate(
        """() => {
          const nav = document.querySelector('.sidebar-nav');
          const navRect = nav.getBoundingClientRect();
          return {
            navTop: navRect.top,
            navBottom: navRect.bottom,
            clientHeight: nav.clientHeight,
            scrollHeight: nav.scrollHeight,
            links: [...nav.querySelectorAll('a')].map((link) => {
              const rect = link.getBoundingClientRect();
              return {href: link.getAttribute('href'), top: rect.top, bottom: rect.bottom};
            }),
          };
        }"""
    )
    assert metrics["scrollHeight"] <= metrics["clientHeight"] + 1, metrics
    hidden = [
        link["href"]
        for link in metrics["links"]
        if link["top"] < metrics["navTop"] - 1 or link["bottom"] > metrics["navBottom"] + 1
    ]
    assert hidden == [], metrics
    sign_out(page)
    assert console_errors == []

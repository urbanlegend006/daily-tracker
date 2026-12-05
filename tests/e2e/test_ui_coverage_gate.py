"""Phase B coverage gate (execution-based axes).

Runs after the browser suite. Fails when an app UI route, a navigation target, a
project-detail tab, a template, a form field, a static JS module, or an actor role
level was not exercised during the browser run and is not in the shrinking
allowlist, or when an allowlisted item is now covered (stale entry).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.main import app
from app.routes.common import NAVIGATION
from app.routes.projects import TABS
from tests.e2e import coverage_tracker

ALLOWLIST = Path(__file__).resolve().parent / "coverage_allowlist.json"
TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "app" / "templates"
SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "app" / "static" / "js"
EXCLUDED = {"/health"}
ACTOR_LEVELS = {"anon", "engineer", "lead", "manager", "admin"}


def _allowlist() -> dict:
    if not ALLOWLIST.exists():
        return {}
    return json.loads(ALLOWLIST.read_text(encoding="utf-8"))


def _route_regex(template: str) -> re.Pattern[str]:
    parts = re.split(r"\{[^/]+\}", template)
    return re.compile("^" + r"[^/]+".join(re.escape(part) for part in parts) + "$")


def _ui_routes() -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/"):
            continue
        if path.startswith("/api/") or path.startswith("/static") or path in EXCLUDED:
            continue
        if path.startswith("/__coverage"):
            continue
        for method in getattr(route, "methods", None) or []:
            if method in {"HEAD", "OPTIONS"}:
                continue
            keys.add((method, path))
    return keys


def _covered(ui_routes: set[tuple[str, str]], paths: set[str]) -> set[tuple[str, str]]:
    return {
        (method, template)
        for (method, template) in ui_routes
        if any(_route_regex(template).match(path) for path in paths)
    }


@pytest.fixture(scope="module")
def recorded() -> set[tuple[str, str, str]]:
    rows = coverage_tracker.read_ledger()
    if rows is None:
        pytest.skip("route ledger not found; run the browser suite first")
    return rows


def test_browser_run_covers_every_ui_route(recorded: set[tuple[str, str, str]]) -> None:
    paths = coverage_tracker.recorded_paths(recorded)
    ui_routes = _ui_routes()
    covered = _covered(ui_routes, paths)
    missing = ui_routes - covered
    allowed = {tuple(item) for item in _allowlist().get("allowed_missing", [])}
    assert not sorted(missing - allowed), f"Uncovered UI routes: {sorted(missing - allowed)}"
    assert not sorted(allowed & covered), (
        f"Allowlisted but now covered: {sorted(allowed & covered)}"
    )


def test_every_navigation_target_is_visited(recorded: set[tuple[str, str, str]]) -> None:
    paths = coverage_tracker.recorded_paths(recorded)
    hrefs = {href for _title, href, _icon, _perm in NAVIGATION}
    visited = {href for href in hrefs if href in paths}
    missing = hrefs - visited
    allowed = set(_allowlist().get("allowed_nav_missing", []))
    assert not sorted(missing - allowed), (
        f"Unvisited navigation targets: {sorted(missing - allowed)}"
    )
    assert not sorted(allowed & visited), (
        f"Allowlisted nav but now visited: {sorted(allowed & visited)}"
    )


def _overview_seen(recorded: set[tuple[str, str, str]]) -> bool:
    for method, path, query in recorded:
        if (
            method == "GET"
            and re.match(r"^/projects/\d+$", path)
            and coverage_tracker.parse_qs_default(query) == "overview"
        ):
            return True
    return False


def test_every_project_tab_is_visited(recorded: set[tuple[str, str, str]]) -> None:
    missing = {
        tab
        for tab in TABS
        if not coverage_tracker.query_has(recorded, "GET", r"^/projects/\d+$", "tab", tab)
        and tab != "overview"
    }
    if not _overview_seen(recorded):
        missing.add("overview")
    allowed = set(_allowlist().get("allowed_tabs_missing", []))
    covered = set(TABS) - missing
    assert not sorted(missing - allowed), f"Unvisited project tabs: {sorted(missing - allowed)}"
    assert not sorted(allowed & covered), (
        f"Allowlisted tab but now visited: {sorted(allowed & covered)}"
    )


def _all_templates() -> set[str]:
    return {
        str(path.relative_to(TEMPLATES_DIR)).replace(chr(92), "/")
        for path in TEMPLATES_DIR.rglob("*.html")
    }


def test_every_template_rendered() -> None:
    rendered = coverage_tracker.read_templates()
    if rendered is None:
        pytest.skip("template ledger not found; run the browser suite first")
    missing = _all_templates() - rendered
    allowed = set(_allowlist().get("allowed_templates_missing", []))
    assert not sorted(missing - allowed), f"Unrendered templates: {sorted(missing - allowed)}"
    assert not sorted(allowed & rendered), (
        f"Allowlisted template but now rendered: {sorted(allowed & rendered)}"
    )


FIELD_TAG_RE = re.compile(r"<(input|select|textarea)\b[^>]*>", re.IGNORECASE)
FIELD_NAME_RE = re.compile(r'\bname="([A-Za-z0-9_]+)"')
FIELD_SKIP = {"csrf_token", "form_token"}


def _all_fields() -> set[str]:
    names: set[str] = set()
    for path in TEMPLATES_DIR.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        for tag in FIELD_TAG_RE.finditer(text):
            markup = tag.group(0)
            match = FIELD_NAME_RE.search(markup)
            if not match:
                continue
            if tag.group(1).lower() == "input" and re.search(
                r'type="hidden"', markup, re.IGNORECASE
            ):
                continue
            names.add(match.group(1))
    return names - FIELD_SKIP


def test_every_form_field_exercised() -> None:
    fields = coverage_tracker.read_fields()
    if fields is None:
        pytest.skip("field ledger not found; run the browser suite first")
    missing = _all_fields() - fields
    allowed = set(_allowlist().get("allowed_fields_missing", []))
    assert not sorted(missing - allowed), f"Unexercised form fields: {sorted(missing - allowed)}"
    assert not sorted(allowed & fields), (
        f"Allowlisted field but now exercised: {sorted(allowed & fields)}"
    )


def test_every_script_module_loaded() -> None:
    loaded = coverage_tracker.read_scripts()
    if loaded is None:
        pytest.skip("script ledger not found; run the browser suite first")
    expected = {path.name for path in SCRIPTS_DIR.glob("*.js")}
    missing = expected - loaded
    assert not missing, f"JS modules never loaded by the shell: {sorted(missing)}"


def test_every_actor_level_exercised() -> None:
    actors = coverage_tracker.read_actors()
    if actors is None:
        pytest.skip("actor ledger not found; run the browser suite first")
    missing = ACTOR_LEVELS - actors
    assert not missing, f"Actor levels never exercised: {sorted(missing)}"

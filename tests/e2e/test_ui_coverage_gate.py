"""Phase B coverage gate (execution-based and inventory axes).

Runs after the browser suite. Fails when an app UI route, a navigation target, a
project-detail tab, a template, a form field, a static JS module, or an actor role
level was not exercised during the browser run and is not in the shrinking
allowlist, or when an allowlisted item is now covered (stale entry). A static
inventory also fails when a form or htmx control targets no app route, and the
server-error ledger fails on any unexpected 5xx response.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from jinja2 import Environment

from app.main import app
from app.routes.common import NAVIGATION
from app.routes.projects import TABS
from tests.e2e import coverage_tracker

ALLOWLIST = Path(__file__).resolve().parent / "coverage_allowlist.json"
TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "app" / "templates"
SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "app" / "static" / "js"
EXCLUDED = {"/health", "/favicon.ico"}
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


def test_no_unexpected_server_errors() -> None:
    errors = coverage_tracker.read_server_errors()
    if errors is None:
        pytest.skip("server-error ledger not found; run the browser suite first")
    expected = {tuple(item) for item in _allowlist().get("expected_server_errors", [])}
    assert errors == expected, (
        f"Unexpected 5xx: {sorted(errors - expected)};"
        f" expected but missing: {sorted(expected - errors)}"
    )


class _Stub:
    """Minimal object exposing the ``id`` attribute used by Jinja action templates."""

    def __init__(self, id_value: int) -> None:
        self.id = id_value


_CONTROL_CONTEXT = {
    "project": _Stub(5),
    "item": _Stub(7),
    "table": "activity-types",
    "user": _Stub(3),
    "entry": _Stub(9),
    "followup": _Stub(11),
    "kind": "risks",
    "day": _Stub(2),
    "retry_action": "/account/password",
    "entity_type": "project",
    "entity_id": 1,
    "n": _Stub(4),
    "req": _Stub(6),
    "r": _Stub(8),
    "role": _Stub(12),
    "u": _Stub(13),
    "team": _Stub(14),
    "ph": _Stub(15),
}
_CONTROL_CONTEXT_ABSENT = {
    **_CONTROL_CONTEXT,
    "item": None,
    "user": None,
    "entry": None,
    "followup": None,
}

FORM_TAG_RE = re.compile(r"<form\b[^>]*>", re.IGNORECASE)
FORM_ACTION_RE = re.compile(r'action="([^"]*)"')
FORM_METHOD_RE = re.compile(r'method="([^"]*)"', re.IGNORECASE)
HTMX_RE = re.compile(r'\b(hx-(?:get|post|put|patch|delete))="([^"]*)"')


def _route_patterns() -> dict[str, list[re.Pattern[str]]]:
    patterns: dict[str, list[re.Pattern[str]]] = {}
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/") or path.startswith(("/api/", "/static", "/__coverage")):
            continue
        regex = _route_regex(path)
        for method in getattr(route, "methods", None) or []:
            if method in {"HEAD", "OPTIONS"}:
                continue
            patterns.setdefault(method, []).append(regex)
    return patterns


def _control_targets() -> list[tuple[str, str, str]]:
    targets: list[tuple[str, str, str]] = []
    for path in TEMPLATES_DIR.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        rel = str(path.relative_to(TEMPLATES_DIR)).replace(chr(92), "/")
        for tag in FORM_TAG_RE.finditer(text):
            markup = tag.group(0)
            action = FORM_ACTION_RE.search(markup)
            if not action:
                continue
            method_match = FORM_METHOD_RE.search(markup)
            method = method_match.group(1).upper() if method_match else "GET"
            targets.append((rel, method, action.group(1)))
        for match in HTMX_RE.finditer(text):
            method = match.group(1).split("-")[1].upper()
            targets.append((rel, method, match.group(2)))
    return targets


def _resolves(method: str, action: str, patterns: dict[str, list[re.Pattern[str]]]) -> bool:
    env = Environment()
    for context in (_CONTROL_CONTEXT, _CONTROL_CONTEXT_ABSENT):
        try:
            rendered = env.from_string(action).render(**context)
        except Exception:  # a branch that references a variable we do not stub
            continue
        if "//" in rendered:  # branch with an empty id is not a real target
            continue
        if any(regex.match(rendered) for regex in patterns.get(method, [])):
            return True
    return False


def test_every_form_and_htmx_control_resolves_to_a_route() -> None:
    patterns = _route_patterns()
    unresolved = [
        (rel, method, action)
        for rel, method, action in _control_targets()
        if not _resolves(method, action, patterns)
    ]
    assert not unresolved, f"Controls that do not target an app route: {sorted(unresolved)}"

"""Phase B route-coverage gate (execution-based).

Runs after the browser suite. Fails when an app UI route was not requested during the
browser run and is not in the shrinking allowlist, or when an allowlisted route is now
covered (stale entry). Re-generate the allowlist with scripts\\coverage_allowlist.ps1.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.main import app
from tests.e2e import coverage_tracker

ALLOWLIST = Path(__file__).resolve().parent / "coverage_allowlist.json"
EXCLUDED = {"/health"}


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
        for method in getattr(route, "methods", None) or []:
            if method in {"HEAD", "OPTIONS"}:
                continue
            keys.add((method, path))
    return keys


def _covered(
    ui_routes: set[tuple[str, str]], recorded: set[tuple[str, str]]
) -> set[tuple[str, str]]:
    paths = {path for _method, path in recorded}
    return {
        (method, template)
        for (method, template) in ui_routes
        if any(_route_regex(template).match(path) for path in paths)
    }


def test_browser_run_covers_every_ui_route() -> None:
    recorded = coverage_tracker.read_ledger()
    if recorded is None:
        pytest.skip("route ledger not found; run the browser suite first")
    ui_routes = _ui_routes()
    covered = _covered(ui_routes, recorded)
    missing = ui_routes - covered
    allowed = set()
    if ALLOWLIST.exists():
        data = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
        allowed = {tuple(item) for item in data.get("allowed_missing", [])}
    unexpected = sorted(missing - allowed)
    stale = sorted(allowed & covered)
    assert not unexpected, f"Uncovered UI routes: {unexpected}"
    assert not stale, f"Allowlisted but now covered (remove from allowlist): {stale}"

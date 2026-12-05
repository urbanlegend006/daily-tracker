"""Execution-based UI coverage recorder (Phase B, axis 1: routes).

Browser tests call :func:`note_request` for every page request; the session finalizer
writes the collected (method, path) pairs to a JSON ledger. The gate test reads that
ledger and fails when any app UI route was never requested during the browser run.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

LEDGER_DIR = Path(__file__).resolve().parent / ".coverage_data"
ROUTE_LEDGER = LEDGER_DIR / "routes.json"

RECORDED_ROUTES: set[tuple[str, str]] = set()


def note_request(request: object) -> None:
    """Record a Playwright request, ignoring static assets and the JSON API."""
    try:
        url = getattr(request, "url", "")
        method = getattr(request, "method", "GET")
        path = urlparse(str(url)).path
    except Exception:  # pragma: no cover - defensive for non-request objects
        return
    if not path.startswith("/") or path.startswith("/static") or path.startswith("/api"):
        return
    RECORDED_ROUTES.add((str(method).upper(), path))


def write_ledger() -> None:
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    ROUTE_LEDGER.write_text(
        json.dumps(sorted([list(item) for item in RECORDED_ROUTES])), encoding="utf-8"
    )


def read_ledger() -> set[tuple[str, str]] | None:
    if not ROUTE_LEDGER.exists():
        return None
    data = json.loads(ROUTE_LEDGER.read_text(encoding="utf-8"))
    return {(row[0], row[1]) for row in data}

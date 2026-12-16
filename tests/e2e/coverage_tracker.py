"""Execution-based UI coverage recorder (Phase B).

Browser tests call :func:`note_request` for every page request; the session finalizer
writes (method, path, query) rows to a JSON ledger. Ledgers are written per xdist worker
and merged on read, so the browser suite can run in parallel. The gate tests read the
merged ledgers and fail when an app UI route was never requested.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

LEDGER_DIR = Path(__file__).resolve().parent / ".coverage_data"
WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")

# Pages reachable without signing in.
ANONYMOUS_PATHS = {"/login", "/register", "/forgot-password"}

# (method, path, raw_query)
RECORDED: set[tuple[str, str, str]] = set()
# field `name` identifiers that were interacted with in the browser
RECORDED_FIELDS: set[str] = set()
# static JS module filenames loaded by the shell
RECORDED_SCRIPTS: set[str] = set()
# actor role levels that performed browser actions (`anon`, `engineer`, `lead`, `manager`, `admin`)
RECORDED_ACTORS: set[str] = set()
# (method, status, path) responses with a 5xx status
RECORDED_SERVER_ERRORS: set[tuple[str, int, str]] = set()
# templates rendered by this worker's server(s)
RECORDED_TEMPLATES: set[str] = set()


def start_new_run() -> None:
    """Clear ledgers from earlier runs (called once by the controller at session start)."""
    if LEDGER_DIR.exists():
        for path in LEDGER_DIR.glob("*.json"):
            path.unlink(missing_ok=True)


def _ledger_paths(name: str) -> list[Path]:
    return sorted(LEDGER_DIR.glob(f"{name}.*.json"))


def _write(name: str, payload: object) -> None:
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    (LEDGER_DIR / f"{name}.{WORKER}.json").write_text(json.dumps(payload), encoding="utf-8")


def _read_all(name: str) -> list[object]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in _ledger_paths(name)]


def note_request(request: object) -> None:
    """Record a Playwright request, ignoring static assets and the JSON API."""
    try:
        url = getattr(request, "url", "")
        method = getattr(request, "method", "GET")
        parsed = urlparse(str(url))
    except Exception:  # defensive for non-request objects
        return
    if not parsed.path.startswith("/"):
        return
    if parsed.path.startswith("/static/js/"):
        RECORDED_SCRIPTS.add(parsed.path.rsplit("/", 1)[-1])
        return
    if parsed.path.startswith("/static") or parsed.path.startswith("/api"):
        return
    if parsed.path in ANONYMOUS_PATHS:
        RECORDED_ACTORS.add("anon")
    RECORDED.add((str(method).upper(), parsed.path, parsed.query))


def note_response(response: object) -> None:
    """Record any server-side error response (5xx)."""
    try:
        url = getattr(response, "url", "")
        status = int(getattr(response, "status", 0))
        method = getattr(response, "request", None)
        method_name = str(getattr(method, "method", "GET")).upper()
        parsed = urlparse(str(url))
    except Exception:  # defensive for non-response objects
        return
    if status >= 500 and parsed.path.startswith("/") and not parsed.path.startswith("/static"):
        RECORDED_SERVER_ERRORS.add((method_name, status, parsed.path))


def write_ledger() -> None:
    _write("routes", sorted([list(item) for item in RECORDED]))


def read_ledger() -> set[tuple[str, str, str]] | None:
    files = _ledger_paths("routes")
    if not files:
        return None
    rows: set[tuple[str, str, str]] = set()
    for data in _read_all("routes"):
        rows.update((row[0], row[1], row[2]) for row in data)  # type: ignore[union-attr]
    return rows


def recorded_paths(rows: set[tuple[str, str, str]]) -> set[str]:
    return {path for _method, path, _query in rows}


def query_has(
    rows: set[tuple[str, str, str]], method: str, path_pattern: str, key: str, value: str
) -> bool:
    import re

    regex = re.compile(path_pattern)
    for row_method, path, query in rows:
        if row_method != method or not regex.match(path):
            continue
        if parse_qs(query).get(key) == [value]:
            return True
    return False


def parse_qs_default(query: str) -> str:
    return parse_qs(query).get("tab", ["overview"])[0]


def write_templates(names: list[str]) -> None:
    RECORDED_TEMPLATES.update(names)
    _write("templates", sorted(RECORDED_TEMPLATES))


def read_templates() -> set[str] | None:
    if not _ledger_paths("templates"):
        return None
    merged: set[str] = set()
    for data in _read_all("templates"):
        merged.update(data)  # type: ignore[arg-type]
    return merged


def note_fields(names: list[str]) -> None:
    RECORDED_FIELDS.update(name for name in names if name)


def write_fields() -> None:
    _write("fields", sorted(RECORDED_FIELDS))


def read_fields() -> set[str] | None:
    if not _ledger_paths("fields"):
        return None
    merged: set[str] = set()
    for data in _read_all("fields"):
        merged.update(data)  # type: ignore[arg-type]
    return merged


def note_actor(role: str) -> None:
    """Record the role level of the signed-in browser actor."""
    if role:
        RECORDED_ACTORS.add(role)


def write_scripts() -> None:
    _write("scripts", sorted(RECORDED_SCRIPTS))


def read_scripts() -> set[str] | None:
    if not _ledger_paths("scripts"):
        return None
    merged: set[str] = set()
    for data in _read_all("scripts"):
        merged.update(data)  # type: ignore[arg-type]
    return merged


def write_actors() -> None:
    _write("actors", sorted(RECORDED_ACTORS))


def read_actors() -> set[str] | None:
    if not _ledger_paths("actors"):
        return None
    merged: set[str] = set()
    for data in _read_all("actors"):
        merged.update(data)  # type: ignore[arg-type]
    return merged


def write_server_errors() -> None:
    _write("server_errors", sorted([list(item) for item in RECORDED_SERVER_ERRORS]))


def read_server_errors() -> set[tuple[str, int, str]] | None:
    if not _ledger_paths("server_errors"):
        return None
    merged: set[tuple[str, int, str]] = set()
    for data in _read_all("server_errors"):
        merged.update((row[0], int(row[1]), row[2]) for row in data)  # type: ignore[union-attr]
    return merged

"""Execution-based UI coverage recorder (Phase B).

Browser tests call :func:`note_request` for every page request; the session finalizer
writes (method, path, query) rows to a JSON ledger. Gate tests read that ledger and fail
when an app UI route (or a navigation target / project tab) was never requested.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

LEDGER_DIR = Path(__file__).resolve().parent / ".coverage_data"
ROUTE_LEDGER = LEDGER_DIR / "routes.json"
TEMPLATE_LEDGER = LEDGER_DIR / "templates.json"
FIELD_LEDGER = LEDGER_DIR / "fields.json"
SCRIPT_LEDGER = LEDGER_DIR / "scripts.json"
ACTOR_LEDGER = LEDGER_DIR / "actors.json"
SERVER_ERROR_LEDGER = LEDGER_DIR / "server_errors.json"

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
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    ROUTE_LEDGER.write_text(json.dumps(sorted([list(item) for item in RECORDED])), encoding="utf-8")


def read_ledger() -> set[tuple[str, str, str]] | None:
    if not ROUTE_LEDGER.exists():
        return None
    data = json.loads(ROUTE_LEDGER.read_text(encoding="utf-8"))
    return {(row[0], row[1], row[2]) for row in data}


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
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    TEMPLATE_LEDGER.write_text(json.dumps(sorted(set(names))), encoding="utf-8")


def read_templates() -> set[str] | None:
    if not TEMPLATE_LEDGER.exists():
        return None
    return set(json.loads(TEMPLATE_LEDGER.read_text(encoding="utf-8")))


def note_fields(names: list[str]) -> None:
    RECORDED_FIELDS.update(name for name in names if name)


def write_fields() -> None:
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    FIELD_LEDGER.write_text(json.dumps(sorted(RECORDED_FIELDS)), encoding="utf-8")


def read_fields() -> set[str] | None:
    if not FIELD_LEDGER.exists():
        return None
    return set(json.loads(FIELD_LEDGER.read_text(encoding="utf-8")))


def note_actor(role: str) -> None:
    """Record the role level of the signed-in browser actor."""
    if role:
        RECORDED_ACTORS.add(role)


def write_scripts() -> None:
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    SCRIPT_LEDGER.write_text(json.dumps(sorted(RECORDED_SCRIPTS)), encoding="utf-8")


def read_scripts() -> set[str] | None:
    if not SCRIPT_LEDGER.exists():
        return None
    return set(json.loads(SCRIPT_LEDGER.read_text(encoding="utf-8")))


def write_actors() -> None:
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    ACTOR_LEDGER.write_text(json.dumps(sorted(RECORDED_ACTORS)), encoding="utf-8")


def read_actors() -> set[str] | None:
    if not ACTOR_LEDGER.exists():
        return None
    return set(json.loads(ACTOR_LEDGER.read_text(encoding="utf-8")))


def write_server_errors() -> None:
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    SERVER_ERROR_LEDGER.write_text(
        json.dumps(sorted([list(item) for item in RECORDED_SERVER_ERRORS])),
        encoding="utf-8",
    )


def read_server_errors() -> set[tuple[str, int, str]] | None:
    if not SERVER_ERROR_LEDGER.exists():
        return None
    data = json.loads(SERVER_ERROR_LEDGER.read_text(encoding="utf-8"))
    return {(row[0], int(row[1]), row[2]) for row in data}

"""Coverage for app.main: middleware, exception handlers, lifespan guards and health."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from slowapi.errors import RateLimitExceeded
from sqlalchemy.exc import DBAPIError, IntegrityError
from starlette.requests import Request

from app import main
from app.database import build_engine
from app.domain.errors import DomainError, FieldError
from app.models import AuditEvent, RequestLog, User
from app.routes.common import PasswordChangeRequired, SignInRequired
from tests.conftest import Env


def _request(
    path: str = "/coverage",
    method: str = "GET",
    *,
    accept: str | None = None,
    headers: dict[str, str] | None = None,
    session: dict[str, Any] | None = None,
    query: str = "",
    body: bytes = b"",
    content_type: str | None = None,
    client: tuple[str, int] | None = ("127.0.0.1", 50000),
) -> Request:
    raw_headers: list[tuple[bytes, bytes]] = []
    if accept:
        raw_headers.append((b"accept", accept.encode()))
    if content_type:
        raw_headers.append((b"content-type", content_type.encode()))
    for key, value in (headers or {}).items():
        raw_headers.append((key.lower().encode(), value.encode()))
    scope: dict[str, Any] = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": raw_headers,
        "client": client,
        "server": ("testserver", 80),
    }
    if session is not None:
        scope["session"] = session

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive=receive)


def _json(response: Any) -> dict[str, Any]:
    return json.loads(response.body)


def _integrity(statement: str) -> IntegrityError:
    return IntegrityError(statement, {}, Exception("database rejected the write"))


def _run_lifespan() -> None:
    async def runner() -> None:
        async with main.lifespan(main.app):
            pass

    asyncio.run(runner())


def test_lifespan_development_runs_prune(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[int] = []
    monkeypatch.setattr(main, "_prune_activity_log", lambda: called.append(1))
    monkeypatch.setattr(main.settings, "app_env", "development")
    _run_lifespan()
    assert called == [1]


def test_lifespan_production_rejects_weak_secret(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main.settings, "app_env", "production")
    monkeypatch.setattr(main.settings, "session_secret", "short")
    with pytest.raises(RuntimeError, match="strong SESSION_SECRET"):
        _run_lifespan()


def test_lifespan_production_rejects_development_bootstrap(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    with env.sessions() as session:
        session.add(
            AuditEvent(
                occurred_at=datetime.now(UTC),
                entity_type="user",
                action="development_admin_seeded",
                correlation_id="coverage",
            )
        )
        session.commit()
    monkeypatch.setattr(main.settings, "app_env", "production")
    monkeypatch.setattr(main.settings, "session_secret", "s" * 48)
    monkeypatch.setattr(main, "_prune_activity_log", lambda: None)
    with pytest.raises(RuntimeError, match="development Admin bootstrap"):
        _run_lifespan()


def test_lifespan_production_requires_exactly_one_admin(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main.settings, "app_env", "production")
    monkeypatch.setattr(main.settings, "session_secret", "s" * 48)
    monkeypatch.setattr(main, "_prune_activity_log", lambda: None)

    with env.sessions() as session:
        admin1 = session.query(User).filter(User.username == "admin1").one()
        admin2 = session.query(User).filter(User.username == "admin2").one()
        assert any(role.code == "admin" for role in admin1.roles)
        admin2.roles = []
        session.commit()

    _run_lifespan()

    with env.sessions() as session:
        admin1 = session.query(User).filter(User.username == "admin1").one()
        admin1.roles = []
        session.commit()
    with pytest.raises(RuntimeError, match="exactly one Admin"):
        _run_lifespan()


def test_request_headers_and_health(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "engine", env.engine)
    monkeypatch.setattr(main, "foreign_keys_enabled", lambda: True)
    response = env.client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["X-Request-ID"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "same-origin"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["Cache-Control"] == "no-store"


def test_static_requests_skip_no_store_and_activity_log(env: Env) -> None:
    response = env.client.get("/static/favicon.svg")
    assert response.status_code == 200
    assert "Cache-Control" not in response.headers
    with env.sessions() as session:
        assert session.query(RequestLog).filter(RequestLog.path.like("/static/%")).count() == 0


def test_request_size_limit(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main.settings, "max_request_bytes", 5)
    response = env.client.post("/login", data={"email": "person@pfizer.com"})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert response.json()["error"]["request_id"]


def test_allowed_client_network_denies_and_allows(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main.settings, "allowed_client_networks", "10.0.0.0/8")
    response = env.client.get("/", headers={"accept": "text/html"})
    assert response.status_code == 403
    assert "client_not_allowed" in response.text or "outside the networks" in response.text

    monkeypatch.setattr(main.settings, "allowed_client_networks", "not-a-network")
    response = env.client.get("/health", headers={"accept": "application/json"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "client_not_allowed"

    monkeypatch.setattr(main.settings, "allowed_client_networks", "127.0.0.0/8")
    assert env.client.get("/health").status_code != 403


def test_activity_log_error_sets_header_and_cookie(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "_log_request", lambda *_args: False)
    response = env.client.get("/no-such-page")
    assert response.status_code == 404
    assert response.headers.get("X-Activity-Log-Error") == "1"
    assert response.cookies.get("dt_activity_log_error") == "1"


def test_error_response_json_and_html_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _request(accept="application/json")
    response = main._error_response(
        request,
        403,
        "forbidden",
        "Not allowed",
        field="x",
        details=[FieldError("bad", "Bad value", "x")],
    )
    payload = _json(response)["error"]
    assert payload["code"] == "forbidden"
    assert payload["field"] == "x"
    assert payload["details"][0]["message"] == "Bad value"
    assert payload["resolution"]

    @contextmanager
    def failing_scope() -> Iterator[None]:
        raise RuntimeError("session unavailable")
        yield

    monkeypatch.setattr(main, "_session_scope", failing_scope)
    html = main._error_response(
        _request(accept="text/html", session={}), 500, "internal_error", "Boom"
    )
    assert html.status_code == 500
    assert "Boom" in html.body.decode()
    assert "Unexpected error" in html.body.decode()


def test_error_response_resolution_for_specific_codes() -> None:
    for code in (
        "admin_required",
        "role_required",
        "project_out_of_scope",
        "entry_out_of_scope",
        "self_review_forbidden",
        "entry_not_editable",
        "client_not_allowed",
        "sign_in_required",
        "session_ended",
        "password_change_required",
    ):
        payload = _json(main._error_response(_request(), 403, code, "x"))["error"]
        assert payload["resolution"], code
    payload = _json(
        main._error_response(_request(), 403, "forbidden", "x", extra={"resolution": "Custom help"})
    )["error"]
    assert payload["resolution"] == "Custom help"


def test_page_request_helpers() -> None:
    assert main._is_page_request(_request("/api/v1/x", accept="text/html")) is False
    assert main._is_page_request(_request("/entries", accept="text/html")) is True
    assert main._is_page_request(_request("/entries", method="POST")) is False


def test_sign_in_required_redirects_and_errors() -> None:
    response = asyncio.run(
        main.sign_in_required(
            _request(
                "/entries",
                query="page=2",
                accept="text/html",
                headers={"cookie": "dt_signed_in=1"},
                session={},
            ),
            SignInRequired("sign_in_required"),
        )
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")
    assert response.headers["location"].endswith("&reason=expired")
    assert "dt_signed_in" in response.headers.get("set-cookie", "")

    htmx = asyncio.run(
        main.sign_in_required(
            _request("/entries", accept="text/html", headers={"hx-request": "true"}, session={}),
            SignInRequired("sign_in_required"),
        )
    )
    assert htmx.status_code == 204
    assert htmx.headers["HX-Redirect"].startswith("/login")

    api = asyncio.run(
        main.sign_in_required(
            _request("/api/v1/projects", accept="application/json", session={}),
            SignInRequired("sign_in_required"),
        )
    )
    assert api.status_code == 401
    assert _json(api)["error"]["code"] == "sign_in_required"


def test_password_change_required_handler() -> None:
    page = asyncio.run(
        main.password_change_required(
            _request("/entries", accept="text/html"), PasswordChangeRequired()
        )
    )
    assert page.status_code == 303
    assert page.headers["location"] == "/account/password"

    htmx = asyncio.run(
        main.password_change_required(
            _request("/entries", accept="text/html", headers={"hx-request": "true"}),
            PasswordChangeRequired(),
        )
    )
    assert htmx.status_code == 204
    assert htmx.headers["HX-Redirect"] == "/account/password"

    api = asyncio.run(
        main.password_change_required(
            _request("/api/v1/projects", accept="application/json"), PasswordChangeRequired()
        )
    )
    assert api.status_code == 403
    assert _json(api)["error"]["code"] == "password_change_required"


def test_rate_limit_domain_and_http_error_handlers() -> None:
    rate = asyncio.run(
        main.rate_limit_exceeded(
            _request(accept="application/json"),
            RateLimitExceeded.__new__(RateLimitExceeded),
        )
    )
    assert rate.status_code == 429
    assert _json(rate)["error"]["code"] == "rate_limit_exceeded"

    domain = asyncio.run(
        main.domain_error(
            _request(accept="application/json"),
            DomainError("forbidden", "No access", status_code=403, extra={"hint": "h"}),
        )
    )
    assert domain.status_code == 403
    assert _json(domain)["error"]["hint"] == "h"
    assert _json(domain)["error"]["resolution"]

    http = asyncio.run(
        main.http_error(
            _request(accept="application/json"),
            HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "Gone", "extra_key": "kept"},
            ),
        )
    )
    assert http.status_code == 404
    assert _json(http)["error"]["extra_key"] == "kept"

    http_default = asyncio.run(
        main.http_error(
            _request(accept="application/json"), HTTPException(status_code=405, detail=None)
        )
    )
    assert _json(http_default)["error"]["code"] == "method_not_allowed"

    http_string = asyncio.run(
        main.http_error(
            _request(accept="application/json"), HTTPException(status_code=400, detail="Plain")
        )
    )
    assert _json(http_string)["error"]["message"] == "Plain"

    redirect = asyncio.run(
        main.http_error(
            _request("/entries", accept="text/html"),
            HTTPException(status_code=401, detail={"code": "sign_in_required"}),
        )
    )
    assert redirect.status_code == 303
    assert redirect.headers["location"] == "/login"


def test_validation_error_handler() -> None:
    response = asyncio.run(
        main.validation_error(
            _request(accept="application/json"),
            RequestValidationError(
                [
                    {"msg": "Bad value", "loc": ("body", "name")},
                    {"msg": "Wrong", "loc": ("query",)},
                ]
            ),
        )
    )
    assert response.status_code == 422
    payload = _json(response)["error"]
    assert payload["code"] == "validation_error"
    assert payload["field"] == "name"
    assert [item["field"] for item in payload["details"]] == ["name", ""]


def test_audit_insert_detection_and_integrity_handlers() -> None:
    assert main._is_audit_insert_error(_integrity(" INSERT INTO audit_events ...")) is True
    assert main._is_audit_insert_error(_integrity("INSERT INTO daily_entries ...")) is False

    audit = asyncio.run(
        main.integrity_error(
            _request(accept="application/json"),
            _integrity("INSERT INTO audit_events (x) VALUES (1)"),
        )
    )
    assert audit.status_code == 503
    assert _json(audit)["error"]["code"] == "not_saved"

    regular = asyncio.run(
        main.integrity_error(
            _request(accept="application/json"),
            _integrity("INSERT INTO daily_entries (x) VALUES (1)"),
        )
    )
    assert regular.status_code == 409
    assert _json(regular)["error"]["code"] == "integrity_error"


def test_not_saved_variants() -> None:
    backup = asyncio.run(
        main._not_saved(
            _request("/admin/backups", accept="application/json"),
            _integrity("INSERT INTO audit_events ..."),
        )
    )
    assert backup.status_code == 503
    assert _json(backup)["error"]["code"] == "backup_record_not_saved"

    retry = asyncio.run(
        main._not_saved(
            _request(
                "/entries",
                method="POST",
                accept="text/html",
                content_type="application/x-www-form-urlencoded",
                body=b"title=Visible&password=secret",
                session={},
            ),
            _integrity("INSERT INTO audit_events ..."),
        )
    )
    text = retry.body.decode()
    assert retry.status_code == 503
    assert "Visible" not in text
    assert "secret" not in text
    assert "Change not saved" in text

    retry_plain = asyncio.run(
        main._not_saved(
            _request(
                "/entries",
                method="POST",
                accept="text/html",
                content_type="application/x-www-form-urlencoded",
                body=b"title=Visible",
                session={},
            ),
            _integrity("INSERT INTO audit_events ..."),
        )
    )
    assert "Visible" in retry_plain.body.decode()

    api = asyncio.run(
        main._not_saved(
            _request("/entries", method="POST", accept="application/json"),
            _integrity("INSERT INTO daily_entries ..."),
        )
    )
    assert api.status_code == 503
    assert _json(api)["error"]["code"] == "not_saved"


def test_database_error_and_unhandled_error_handlers() -> None:
    unsafe = asyncio.run(
        main.database_error(
            _request("/entries", method="POST", accept="application/json"),
            DBAPIError("INSERT INTO daily_entries", {}, Exception("busy")),
        )
    )
    assert unsafe.status_code == 503

    safe = asyncio.run(
        main.database_error(
            _request("/entries", accept="application/json"),
            DBAPIError("SELECT 1", {}, Exception("busy")),
        )
    )
    assert safe.status_code == 500
    assert _json(safe)["error"]["code"] == "internal_error"

    unhandled = asyncio.run(
        main.unhandled_error(_request("/entries", accept="application/json"), RuntimeError("boom"))
    )
    assert unhandled.status_code == 500
    assert _json(unhandled)["error"]["code"] == "internal_error"


def test_prune_activity_log_runs_once_per_day(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, int, Path]] = []

    @contextmanager
    def scope() -> Iterator[SimpleNamespace]:
        yield SimpleNamespace(get_bind=lambda: SimpleNamespace(engine="engine"))

    monkeypatch.setattr(main, "_session_scope", scope)
    monkeypatch.setattr(main, "_last_prune", None)
    monkeypatch.setattr(
        main,
        "prune_activity",
        lambda engine, days, directory: calls.append((engine, days, directory)),
    )
    main._prune_activity_log()
    main._prune_activity_log()
    assert len(calls) == 1
    assert main._last_prune == main.local_today()


def test_prune_activity_log_failure_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    @contextmanager
    def scope() -> Iterator[SimpleNamespace]:
        yield SimpleNamespace(get_bind=lambda: SimpleNamespace(engine="engine"))

    def fail(*_args: Any) -> None:
        raise RuntimeError("disk unavailable")

    monkeypatch.setattr(main, "_session_scope", scope)
    monkeypatch.setattr(main, "_last_prune", None)
    monkeypatch.setattr(main, "prune_activity", fail)
    main._prune_activity_log()
    assert main._last_prune == main.local_today()


def test_favicon_redirects_to_svg(env: Env) -> None:
    response = env.client.get("/favicon.ico", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/static/favicon.svg"


def test_log_request_success_and_failure(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    request = _request()
    request.state.request_id = "coverage-request"
    assert main._log_request(request, 200, 12.5) is True

    @contextmanager
    def broken_scope() -> Iterator[None]:
        raise RuntimeError("db unavailable")
        yield

    monkeypatch.setattr(main, "_session_scope", broken_scope)
    assert main._log_request(request, 500, 1.0) is False


def test_health_not_ready_branches(tmp_path: Path, env: Env, monkeypatch) -> None:
    empty = tmp_path / "empty.db"
    replacement = build_engine(f"sqlite:///{empty.as_posix()}")
    monkeypatch.setattr(main, "engine", replacement)
    try:
        failed = main.health()
    finally:
        replacement.dispose()
    assert failed.status_code == 503
    assert json.loads(failed.body) == {"status": "not_ready"}

    monkeypatch.setattr(main, "engine", env.engine)
    monkeypatch.setattr(main, "foreign_keys_enabled", lambda: False)
    not_ready = main.health()
    assert not_ready.status_code == 503
    assert json.loads(not_ready.body) == {"status": "not_ready"}


def test_should_log_request_policy() -> None:
    assert main.should_log_request("POST", "/entries", 303, 10) is True
    assert main.should_log_request("GET", "/entries", 200, 10) is False
    assert main.should_log_request("GET", "/entries", 500, 10) is True
    assert main.should_log_request("GET", "/entries", 200, 1500) is True
    assert main.should_log_request("GET", "/static/app.css", 404, 10) is False
    assert main.should_log_request("GET", "/health", 200, 10) is False
    assert main.should_log_request("POST", "/entries/partials/totals", 200, 10) is False
    assert main.should_log_request("POST", "/entries/partials/totals", 500, 10) is True
    assert main.should_log_request("POST", "/entries/partials/totals", 200, 1500) is True


def test_redact_query_string_keeps_names_only() -> None:
    assert main.redact_query_string("") is None
    assert main.redact_query_string("q=secret&page=2&q=again") == "q&page"
    assert main.redact_query_string("flag") == "flag"


def test_unknown_path_renders_html_error_for_browsers(env: Env) -> None:
    response = env.client.get("/no-such-page", headers={"accept": "text/html"})
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Not found" in response.text

    api_style = env.client.get("/no-such-page", headers={"accept": "application/json"})
    assert api_style.status_code == 404
    assert api_style.json()["error"]["code"] == "not_found"


def test_chunked_request_body_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.responses import Response as StarletteResponse

    monkeypatch.setattr(main.settings, "max_request_bytes", 5)
    request = _request(method="POST", headers={"transfer-encoding": "chunked"})
    messages = [
        {"type": "http.request", "body": b"1234"},
        {"type": "http.request", "body": b"5678"},
    ]

    async def receive() -> dict[str, Any]:
        return messages.pop(0)

    request._receive = receive

    async def call_next(_request: Request) -> StarletteResponse:
        return StarletteResponse("ok")

    asyncio.run(main._controlled_response(request, call_next, "chunked-test"))
    with pytest.raises(ValueError, match="request_too_large"):
        asyncio.run(request._receive())
        asyncio.run(request._receive())

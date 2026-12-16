from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import OperationalError

from app import main as app_main
from app.models import User
from app.services import app_settings
from tests.conftest import Env


def test_sqlite_busy_timeout_is_20000(env: Env) -> None:
    with env.sessions() as session:
        timeout = session.execute(text("PRAGMA busy_timeout")).scalar_one()
        assert int(timeout) == 20000


def test_app_settings_session_cache_and_invalidation(env: Env) -> None:
    with env.sessions() as session:
        first = app_settings.load(session)
        second = app_settings.load(session)
        assert first is second

        admin = session.scalar(select(User).where(User.username == "admin1"))
        assert admin is not None
        app_settings.update(session, admin, "max_future_days", "2")
        third = app_settings.load(session)
        assert third is not first
        assert third.values["max_future_days"] == 2


def test_health_and_static_fast_path_and_gzip(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    with env.sessions() as session:
        monkeypatch.setattr(app_main, "engine", session.get_bind())
        monkeypatch.setattr(app_main, "foreign_keys_enabled", lambda: True)
        health = env.client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

    static = env.client.get("/static/favicon.svg")
    assert static.status_code == 200

    env.login("admin1")
    compressed = env.client.get("/admin/roles", headers={"Accept-Encoding": "gzip"})
    assert compressed.status_code == 200
    assert compressed.headers.get("content-encoding") == "gzip"


def test_log_request_retries_operational_error_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    class FakeSession:
        def __enter__(self) -> "FakeSession":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def add(self, _item: object) -> None:
            return None

        def commit(self) -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OperationalError("INSERT", {}, Exception("database is locked"))

    monkeypatch.setattr(app_main, "_session_scope", lambda: FakeSession())
    monkeypatch.setattr(app_main, "sleep", lambda _secs: None)

    req: Any = SimpleNamespace(
        state=SimpleNamespace(request_id="req-retry-1", audit_actor=(1, "Admin", "Admin")),
        method="POST",
        url=SimpleNamespace(path="/login", query=""),
        client=SimpleNamespace(host="127.0.0.1"),
        headers={"user-agent": "pytest"},
    )
    assert app_main._log_request(req, 303, 12.5) is True
    assert attempts == 2


def test_log_request_returns_false_after_exhausted_operational_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingSession:
        def __enter__(self) -> "FailingSession":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def add(self, _item: object) -> None:
            return None

        def commit(self) -> None:
            raise OperationalError("INSERT", {}, Exception("database is locked"))

    monkeypatch.setattr(app_main, "_session_scope", lambda: FailingSession())
    monkeypatch.setattr(app_main, "sleep", lambda _secs: None)

    req: Any = SimpleNamespace(
        state=SimpleNamespace(request_id="req-retry-2", audit_actor=(1, "Admin", "Admin")),
        method="POST",
        url=SimpleNamespace(path="/login", query=""),
        client=SimpleNamespace(host="127.0.0.1"),
        headers={"user-agent": "pytest"},
    )
    assert app_main._log_request(req, 500, 20.0) is False


def test_search_keyword_filter_coverage(env: Env) -> None:
    env.login("admin1")
    resp = env.client.get("/search/activity?q=Sample")
    assert resp.status_code == 200


def test_dashboard_and_project_progress_query_count_ceilings(env: Env) -> None:
    env.login("admin1")
    # Warm up once
    assert env.client.get("/").status_code == 200

    with env.sessions() as session:
        engine = session.get_bind()
        count = 0
        counting = False

        def before_cursor(*_args: object) -> None:
            nonlocal count
            if counting:
                count += 1

        event.listen(engine, "before_cursor_execute", before_cursor)
        try:
            counting = True
            assert env.client.get("/").status_code == 200
            counting = False
            assert count <= 48, f"GET / executed {count} SQL queries"

            count = 0
            counting = True
            assert env.client.get("/projects/progress").status_code == 200
            counting = False
            assert count <= 30, f"GET /projects/progress executed {count} SQL queries"
        finally:
            event.remove(engine, "before_cursor_execute", before_cursor)

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import OperationalError

from app import main as app_main
from app.models import ActivityType, Project, User
from app.permissions.policy import build_access
from app.services import admin as admin_service
from app.services import (
    app_settings,
    exports,
    health,
    lookups,
    progress,
    project_capacity,
    project_report,
)
from app.services.search import ActivityFilters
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
    assert "max-age=86400" not in static.headers.get("cache-control", "")

    versioned = env.client.get("/static/favicon.svg?v=1")
    assert versioned.status_code == 200
    assert versioned.headers.get("cache-control") == "public, max-age=86400"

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


def test_lookup_session_cache_and_invalidation(env: Env) -> None:
    with env.sessions() as session:
        first_types = lookups.active_activity_types(session)
        second_types = lookups.active_activity_types(session)
        assert len(first_types) == len(second_types)
        assert first_types is not second_types
        assert [row.id for row in first_types] == [row.id for row in second_types]
        assert len(lookups.active_testing_categories(session)) == len(
            lookups.active_testing_categories(session)
        )
        assert len(lookups.active_job_functions(session)) == len(
            lookups.active_job_functions(session)
        )

        admin = session.scalar(select(User).where(User.username == "admin1"))
        assert admin is not None
        created = admin_service.save_lookup(
            session,
            None,
            admin,
            ActivityType,
            admin_service.LookupInput(
                code="custom_cached_lookup",
                label="Custom Cached Lookup",
                description="",
                sort_order=99,
                is_active=True,
                is_testing=False,
            ),
        )
        updated_types = lookups.active_activity_types(session)
        assert any(item.id == created.id for item in updated_types)


def test_unified_reportable_statuses_across_services(env: Env) -> None:
    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin1"))
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert admin is not None and project is not None

        # John's seeded submitted entry on 2026-11-16 contributes 240 min (4 h) to P1.
        assert app_settings.reportable_statuses(session) == ("submitted", "reviewed", "locked")
        assert progress.metric_totals(session, project.id, date(2026, 11, 16)).effort_min == 240
        cap_sub = project_capacity.project_capacity(
            session, project, date(2026, 11, 16), date(2026, 11, 16)
        )
        assert cap_sub["total_project_min"] == 240

        # Restrict to "locked" only -> submitted entry is excluded across all services/exports.
        app_settings.update(session, admin, "reportable_entry_statuses", "locked")
        assert app_settings.reportable_statuses(session) == ("locked",)
        assert progress.metric_totals(session, project.id, date(2026, 11, 16)).effort_min == 0
        cap_locked = project_capacity.project_capacity(
            session, project, date(2026, 11, 16), date(2026, 11, 16)
        )
        assert cap_locked["total_project_min"] == 0
        rep_locked = project_report.project_report(
            session, project, date(2026, 11, 16), date(2026, 11, 16)
        )
        assert rep_locked["total_effort_min"] == 0
        hi_locked = health.health_inputs(session, project, date(2026, 11, 16))
        assert hi_locked["failure_rate_min_executed"] == 0
        req: Any = SimpleNamespace(state=SimpleNamespace())
        access = build_access(req, session, admin)
        effort_rows = list(
            exports.DATASETS["project-effort"].builder(
                session,
                access,
                ActivityFilters(start_date=date(2026, 11, 16), end_date=date(2026, 11, 16)),
            )
        )
        assert effort_rows == []
        util_rows = list(
            exports.DATASETS["engineer-utilization"].builder(
                session,
                access,
                ActivityFilters(start_date=date(2026, 11, 16), end_date=date(2026, 11, 16)),
            )
        )
        assert util_rows == []

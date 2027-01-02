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
    assert "Cache-Control" not in static.headers

    versioned = env.client.get("/static/favicon.svg?v=1")
    assert versioned.status_code == 200
    assert versioned.headers.get("cache-control") == ("public, max-age=31536000, immutable")

    font = env.client.get("/static/vendor/fonts/inter-latin.woff2")
    assert font.status_code == 200
    assert font.headers.get("cache-control") == "public, max-age=2592000"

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


def test_automation_velocity_entry_helper_filters_project() -> None:
    from app.services.dashboard_charts import _automation_velocity_chart

    entry = SimpleNamespace(
        work_date=date(2026, 1, 2),
        works=[
            SimpleNamespace(
                project_id=2,
                metrics=[
                    SimpleNamespace(
                        execution_type="automated",
                        executed=9,
                        scripts_executed=0,
                        scripts_created=6,
                        scripts_updated=5,
                    )
                ],
            ),
            SimpleNamespace(
                project_id=1,
                metrics=[
                    SimpleNamespace(
                        execution_type="automated",
                        executed=4,
                        scripts_executed=0,
                        scripts_created=2,
                        scripts_updated=1,
                    )
                ],
            ),
        ],
    )
    chart = _automation_velocity_chart([entry], date(2026, 1, 1), date(2026, 1, 2), project_id=1)
    assert chart["series"] == [
        {"name": "Automated executed", "data": [0, 4]},
        {"name": "Scripts created", "data": [0, 2]},
        {"name": "Scripts updated", "data": [0, 1]},
    ]


def test_successful_request_logging_runs_in_background_task(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from starlette.background import BackgroundTask
    from starlette.responses import Response

    from app import main as app_main

    calls: list[tuple[int, float]] = []

    def fake_log(request: Any, status_code: int, elapsed_ms: float) -> bool:
        calls.append((status_code, elapsed_ms))
        return True

    monkeypatch.setattr(app_main, "_log_request", fake_log)
    snapshot = SimpleNamespace(
        state=SimpleNamespace(request_id="req-bg", audit_actor=(None, None, None)),
        method="POST",
        url=SimpleNamespace(path="/entries", query=""),
        client=SimpleNamespace(host="127.0.0.1"),
        headers={"user-agent": "pytest"},
    )
    response = Response()
    app_main._queue_request_log(response, snapshot, 303, 12.5)
    assert response.background is not None
    asyncio.run(response.background())
    assert calls == [(303, 12.5)]

    order: list[str] = []
    response2 = Response()
    response2.background = BackgroundTask(lambda: order.append("existing"))
    monkeypatch.setattr(app_main, "_log_request", lambda *_args: order.append("log") or True)
    app_main._queue_request_log(response2, snapshot, 200, 1.0)
    asyncio.run(response2.background())
    assert order == ["existing", "log"]


def test_project_picker_pagination_preserves_filters(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.routes import projects as projects_routes

    env.login("admin1")
    monkeypatch.setattr(projects_routes, "PICKER_PAGE_SIZE", 1)
    first = env.client.get("/projects/progress?q=P").text
    assert first.count("data-picker-project=") == 1
    assert "Page 1 of 2" in first
    assert "q=P" in first
    page_two = env.client.get("/projects/progress?q=P&page=2").text
    assert page_two.count("data-picker-project=") == 1
    assert "Page 2 of 2" in page_two
    assert "q=P" in page_two
    clamped = env.client.get("/projects/progress?page=99").text
    assert clamped.count("data-picker-project=") >= 1
    assert "Page 2 of 2" in clamped


def test_session_last_activity_updates_are_throttled(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    from starlette.requests import Request

    import app.permissions.policy as policy

    now = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
    earlier = (now - timedelta(seconds=10)).isoformat()
    stale = (now - timedelta(seconds=61)).isoformat()
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None and john.credential is not None
        monkeypatch.setattr(policy, "utc_now", lambda: now)
        payload = {
            "user_id": john.id,
            "session_version": john.credential.session_version,
            "session_started_at": now.isoformat(),
            "session_last_activity_at": earlier,
        }

        def request_for(value: str) -> Request:
            scope = {
                "type": "http",
                "scheme": "http",
                "server": ("testserver", 80),
                "method": "GET",
                "path": "/entries",
                "headers": [],
                "query_string": b"",
                "session": {**payload, "session_last_activity_at": value},
            }
            return Request(scope)

        request = request_for(earlier)
        policy.current_actor(request, session)
        assert request.session["session_last_activity_at"] == earlier

        stale_request = request_for(stale)
        policy.current_actor(stale_request, session)
        assert stale_request.session["session_last_activity_at"] == now.isoformat()


def test_entry_totals_preview_post_is_not_request_logged(env: Env) -> None:
    from app.models import RequestLog

    env.login("john")
    with env.sessions() as session:
        before = session.query(RequestLog).count()
    response = env.post(
        "/entries/partials/totals",
        {
            "work_date": "2026-11-19",
            "job_function": "Automation Engineer",
            "standard_capacity_hours": "8",
            "day_status": "completed_as_planned",
            "works_json": "[]",
            "intent": "draft",
        },
    )
    assert response.status_code == 200
    with env.sessions() as session:
        after = session.query(RequestLog).count()
    assert after == before


def test_entry_reminder_is_cached_per_session_and_invalidated_on_flush(env: Env) -> None:
    from app.models import LeavePlan
    from app.services import dashboard as dashboard_service

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        first = dashboard_service.entry_reminder(session, john)
        second = dashboard_service.entry_reminder(session, john)
        assert first is second
        assert dashboard_service._REMINDER_CACHE_KEY in session.info
        session.add(
            LeavePlan(
                user_id=john.id,
                start_date=date(2026, 11, 1),
                end_date=date(2027, 1, 31),
                leave_type="planned_leave",
                day_portion="full",
            )
        )
        session.commit()
        assert dashboard_service._REMINDER_CACHE_KEY not in session.info
        refreshed = dashboard_service.entry_reminder(session, john)
        assert refreshed is None or refreshed["missing"] == []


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

            # Project-filtered team dashboard exercises the SQL automation-velocity branch.
            count = 0
            counting = True
            assert env.client.get("/?team_tab=1&team_period=7&project_id=1").status_code == 200
            counting = False
            assert count <= 48, f"GET /?team_tab=1&project_id=1 executed {count} SQL queries"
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

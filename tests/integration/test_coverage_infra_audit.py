"""Coverage for app.audit_store: schema guards, imports, merges and the shared store."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import audit_store
from app.audit_store import (
    IMPORT_KEY,
    AuditStore,
    import_archive,
    import_sqlite_audit_history,
    queue_event,
)
from app.config import Settings
from app.database import build_engine
from app.models import ActivityRetention, AppSetting, AuditEvent, RequestLog, User


def _insert_legacy_source(source: Path, *, with_users: bool = True) -> None:
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute(
            "CREATE TABLE audit_events (id INTEGER PRIMARY KEY, event_uid TEXT, occurred_at TEXT, "
            "entity_type TEXT, entity_id INTEGER, action TEXT, correlation_id TEXT, "
            "changed_fields TEXT, previous_values TEXT, new_values TEXT)"
        )
        connection.execute(
            "INSERT INTO audit_events (event_uid, occurred_at, entity_type, entity_id, action, "
            "correlation_id, new_values) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "known-event",
                "2026-01-02T03:04:05+00:00",
                "project",
                7,
                "create",
                "corr-1",
                json.dumps({"name": "P"}),
            ),
        )
        connection.execute(
            "INSERT INTO audit_events (occurred_at, entity_type, action, correlation_id) "
            "VALUES ('2026-01-03T03:04:05+00:00', 'project', 'update', 'corr-2')"
        )
        connection.execute(
            "CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, occurred_at TEXT, "
            "actor_user_id INTEGER, entity_type TEXT, entity_id INTEGER, action TEXT, "
            "changed_fields TEXT, previous_values TEXT, new_values TEXT, reason TEXT, "
            "correlation_id TEXT, client_ip TEXT, user_agent TEXT, "
            "authenticated_windows_principal TEXT)"
        )
        connection.execute(
            "INSERT INTO audit_logs (occurred_at, actor_user_id, entity_type, entity_id, action, "
            "changed_fields, correlation_id) VALUES "
            "('2026-02-01T00:00:00+00:00', 1, 'entry', 9, 'submit', ?, 'legacy-1')",
            (json.dumps({"status": "submitted"}),),
        )
        connection.execute(
            "CREATE TABLE request_logs (id INTEGER PRIMARY KEY, occurred_at TEXT, "
            "request_id TEXT, actor_user_id INTEGER, method TEXT, path TEXT, query_string TEXT, "
            "status_code INTEGER, duration_ms INTEGER)"
        )
        connection.execute(
            "INSERT INTO request_logs (occurred_at, request_id, method, path, status_code, "
            "duration_ms) VALUES ('2026-01-04T00:00:00+00:00', 'req-1', 'GET', '/x', 200, 4)"
        )
        connection.execute("CREATE TABLE activity_retention (id INTEGER PRIMARY KEY, cutoff TEXT)")
        connection.execute(
            "INSERT INTO activity_retention (id, cutoff) VALUES (1, '2026-01-01T00:00:00+00:00')"
        )
        if with_users:
            connection.execute(
                "CREATE TABLE users (id INTEGER PRIMARY KEY, display_name TEXT, job_title TEXT)"
            )
            connection.execute("INSERT INTO users VALUES (1, 'Legacy User', 'Automation Engineer')")


def test_audit_store_creates_schema_and_append_only_triggers(tmp_path: Path) -> None:
    store = AuditStore(tmp_path / "audit.db")
    try:
        with store.session() as session:
            session.add(
                AuditEvent(
                    occurred_at=datetime.now(UTC),
                    entity_type="test",
                    action="create",
                    correlation_id="coverage",
                )
            )
            session.add(
                RequestLog(
                    occurred_at=datetime.now(UTC),
                    request_id="coverage-request",
                    method="GET",
                    path="/coverage",
                    status_code=200,
                    duration_ms=1,
                )
            )
            session.commit()

        with store.session() as session:
            session.add(ActivityRetention(id=1, cutoff=datetime.now(UTC) - timedelta(days=30)))
            session.commit()

        for statement in (
            "UPDATE audit_events SET action = 'changed'",
            "DELETE FROM audit_events",
            "UPDATE request_logs SET path = '/changed'",
            "DELETE FROM request_logs",
            "INSERT INTO activity_retention (id, cutoff) VALUES (2, '2020-01-01')",
            "UPDATE activity_retention SET cutoff = '2020-01-01' WHERE id = 1",
            "DELETE FROM activity_retention",
        ):
            with pytest.raises(IntegrityError), store.session() as session:
                session.execute(text(statement))
                session.commit()
    finally:
        store.dispose()

    retention_store = AuditStore(tmp_path / "retention.db")
    try:
        with retention_store.session() as session:
            session.add(
                RequestLog(
                    occurred_at=datetime.now(UTC) - timedelta(days=31),
                    request_id="old",
                    method="GET",
                    path="/old",
                    status_code=200,
                    duration_ms=1,
                )
            )
            session.add(ActivityRetention(id=1, cutoff=datetime.now(UTC) - timedelta(days=30)))
            session.commit()
            session.execute(text("DELETE FROM request_logs"))
            session.commit()
            assert session.scalar(select(RequestLog.id)) is None
    finally:
        retention_store.dispose()

    store2 = AuditStore(tmp_path / "audit.db")
    store2.write_event(
        {
            "occurred_at": datetime.now(UTC),
            "entity_type": "test",
            "action": "write",
            "correlation_id": "write-event",
        }
    )
    store2.write_request(
        {
            "occurred_at": datetime.now(UTC),
            "request_id": "write-request",
            "method": "POST",
            "path": "/write",
            "status_code": 201,
            "duration_ms": 2,
        }
    )
    with store2.session() as session:
        assert session.scalar(select(AuditEvent.action).where(AuditEvent.action == "write"))
        assert session.scalar(select(RequestLog.id).where(RequestLog.request_id == "write-request"))
    store2.dispose()


def test_store_round_trips_with_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "configured-audit.db"
    settings = Settings(_env_file=None, audit_database_path=path)
    monkeypatch.setattr(audit_store, "get_settings", lambda: settings)
    previous = audit_store.set_store(None)
    try:
        created = audit_store.get_store()
        assert created.path == path
        assert audit_store.get_store() is created
        other = AuditStore(tmp_path / "other.db")
        assert audit_store.set_store(other) is created
        assert audit_store.get_store() is other
        other.dispose()
    finally:
        audit_store.set_store(previous)
        created.dispose()


def test_import_functions_reject_the_same_file(tmp_path: Path) -> None:
    path = tmp_path / "same.db"
    with pytest.raises(ValueError, match="must be different"):
        import_archive(path, path)
    with pytest.raises(ValueError, match="must be different"):
        import_sqlite_audit_history(path, path)


def test_import_sqlite_history_imports_all_table_shapes_and_is_idempotent(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.db"
    audit = tmp_path / "audit.db"
    _insert_legacy_source(source)
    first = import_sqlite_audit_history(source, audit)
    assert first == 4
    second = import_sqlite_audit_history(source, audit)
    assert second == 0
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute(
            "UPDATE activity_retention SET cutoff = '2026-12-01T00:00:00+00:00' WHERE id = 1"
        )
    assert import_sqlite_audit_history(source, audit) == 0

    store = AuditStore(audit)
    try:
        with store.session() as session:
            events = session.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()
            assert {event.correlation_id for event in events} == {"corr-1", "corr-2", "legacy-1"}
            legacy = next(event for event in events if event.correlation_id == "legacy-1")
            assert legacy.actor_name == "Legacy User"
            assert legacy.actor_role == "Automation Engineer"
            assert legacy.legacy_id == 1
            assert session.scalar(select(RequestLog.id)) is not None
            retention = session.get(ActivityRetention, 1)
            assert retention is not None
            assert retention.cutoff.replace(tzinfo=None) == datetime(2026, 12, 1)
    finally:
        store.dispose()


def test_import_sqlite_history_handles_missing_source_and_absent_tables(tmp_path: Path) -> None:
    assert import_sqlite_audit_history(tmp_path / "missing.db", tmp_path / "audit.db") == 0

    source = tmp_path / "empty.db"
    with closing(sqlite3.connect(source)) as connection, connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    assert import_sqlite_audit_history(source, tmp_path / "audit2.db") == 0


def test_import_archive_copies_external_archive_and_legacy_rows_once(tmp_path: Path) -> None:
    data = tmp_path / "data.db"
    data_engine = build_engine(f"sqlite:///{data.as_posix()}")
    try:
        from app.database import Base

        Base.metadata.create_all(data_engine)
        with Session(data_engine) as session:
            session.add(
                User(
                    id=1,
                    username="legacy",
                    display_name="Legacy User",
                    job_title="Automation Engineer",
                    account_status="active",
                )
            )
            session.commit()
        with closing(sqlite3.connect(data)) as connection, connection:
            connection.execute(
                "INSERT INTO audit_logs (occurred_at, actor_user_id, entity_type, entity_id, "
                "action, changed_fields, correlation_id) VALUES ('2026-03-01T00:00:00', 1, "
                "'entry', 1, 'submit', ?, 'legacy-archive')",
                (json.dumps({"status": "submitted"}),),
            )
    finally:
        data_engine.dispose()

    archive = tmp_path / "archive.db"
    archive_store = AuditStore(archive)
    archive_store.write_event(
        {
            "occurred_at": datetime(2026, 3, 2, tzinfo=UTC),
            "entity_type": "entry",
            "action": "create",
            "correlation_id": "archive-event",
        }
    )
    archive_store.write_request(
        {
            "occurred_at": datetime(2026, 3, 3, tzinfo=UTC),
            "request_id": "archive-request",
            "method": "GET",
            "path": "/archive",
            "status_code": 200,
            "duration_ms": 1,
        }
    )
    archive_store.dispose()
    with closing(sqlite3.connect(archive)) as connection, connection:
        connection.execute(
            "INSERT INTO activity_retention (id, cutoff) VALUES (1, '2026-12-01T00:00:00+00:00')"
        )

    first = import_archive(data, archive)
    assert first == 3
    assert import_archive(data, archive) == 0
    data_engine = build_engine(f"sqlite:///{data.as_posix()}")
    try:
        with Session(data_engine) as session:
            session.delete(session.get(AppSetting, IMPORT_KEY))
            session.commit()
    finally:
        data_engine.dispose()
    archive.unlink()
    assert import_archive(data, archive) == 0

    with Session(build_engine(f"sqlite:///{data.as_posix()}")) as session:
        assert session.get(AppSetting, IMPORT_KEY) is not None
        events = session.scalars(select(AuditEvent)).all()
        assert {event.correlation_id for event in events} == {
            "archive-event",
            "legacy-archive",
        }
        assert session.scalar(select(RequestLog.id)) is not None


def test_queue_event_uses_direct_insert_when_paths_match(tmp_path: Path, monkeypatch) -> None:
    shared = tmp_path / "shared.db"
    store = AuditStore(shared)
    engine = build_engine(f"sqlite:///{shared.as_posix()}")
    monkeypatch.setattr(audit_store, "get_store", lambda: store)
    try:
        with Session(engine) as session:
            queue_event(
                session,
                {
                    "occurred_at": datetime.now(UTC),
                    "entity_type": "test",
                    "action": "direct",
                    "correlation_id": "direct",
                },
            )
            assert "pending_sqlite_audit_events" not in session.info
            session.commit()
        with store.session() as session:
            assert session.scalar(select(AuditEvent.id).where(AuditEvent.action == "direct"))
    finally:
        engine.dispose()
        store.dispose()


def test_queue_event_writes_external_store_after_commit(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data.db"
    audit = tmp_path / "audit.db"
    store = AuditStore(audit)
    engine = build_engine(f"sqlite:///{data.as_posix()}")
    monkeypatch.setattr(audit_store, "get_store", lambda: store)
    try:
        with Session(engine) as session:
            queue_event(
                session,
                {
                    "occurred_at": datetime.now(UTC),
                    "entity_type": "test",
                    "action": "external",
                    "correlation_id": "external",
                },
            )
            assert session.info["pending_sqlite_audit_events"]
            session.commit()
        with store.session() as session:
            assert session.scalar(select(AuditEvent.id).where(AuditEvent.action == "external"))
    finally:
        engine.dispose()
        store.dispose()


def test_external_audit_write_failure_is_logged_not_raised(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    data = tmp_path / "data.db"
    store = AuditStore(tmp_path / "audit.db")
    engine = build_engine(f"sqlite:///{data.as_posix()}")

    def fail(_row):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(store, "write_event", fail)
    monkeypatch.setattr(audit_store, "get_store", lambda: store)
    try:
        with (
            caplog.at_level("ERROR", logger="daily_tracker.audit_store"),
            Session(engine) as session,
        ):
            queue_event(
                session,
                {
                    "occurred_at": datetime.now(UTC),
                    "entity_type": "test",
                    "action": "fails",
                    "correlation_id": "fails",
                },
            )
            session.commit()
        assert "could not be recorded" in caplog.text
    finally:
        engine.dispose()
        store.dispose()

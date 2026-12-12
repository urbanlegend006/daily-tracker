"""Coverage for app.services.legacy_audit: importing audit history from a retired audit file."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import build_engine
from app.models import ActivityRetention, AuditEvent, RequestLog, User
from app.services.legacy_audit import import_legacy_audit

AUDIT_EVENTS_DDL = (
    "CREATE TABLE audit_events (id INTEGER PRIMARY KEY, event_uid TEXT, occurred_at TEXT, "
    "actor_user_id INTEGER, actor_name TEXT, actor_role TEXT, entity_type TEXT, entity_id INTEGER, "
    "action TEXT, changed_fields TEXT, previous_values TEXT, new_values TEXT, reason TEXT, "
    "correlation_id TEXT, client_ip TEXT, user_agent TEXT, "
    "authenticated_windows_principal TEXT, legacy_id INTEGER)"
)
AUDIT_LOGS_DDL = (
    "CREATE TABLE audit_logs (id INTEGER PRIMARY KEY, occurred_at TEXT, actor_user_id INTEGER, "
    "entity_type TEXT, entity_id INTEGER, action TEXT, changed_fields TEXT, previous_values TEXT, "
    "new_values TEXT, reason TEXT, correlation_id TEXT)"
)
REQUEST_LOGS_DDL = (
    "CREATE TABLE request_logs (id INTEGER PRIMARY KEY, event_uid TEXT, occurred_at TEXT, "
    "request_id TEXT, actor_user_id INTEGER, actor_name TEXT, actor_role TEXT, method TEXT, "
    "path TEXT, query_string TEXT, status_code INTEGER, duration_ms INTEGER, client_ip TEXT, "
    "user_agent TEXT, windows_principal TEXT)"
)
RETENTION_DDL = "CREATE TABLE activity_retention (id INTEGER PRIMARY KEY, cutoff TEXT)"


@pytest.fixture
def database(template_db: Path, tmp_path: Path) -> Path:
    path = tmp_path / "operational.db"
    shutil.copy(template_db, path)
    return path


def _legacy(path: Path, *statements: tuple[str, tuple[object, ...]]) -> Path:
    with closing(sqlite3.connect(path)) as connection:
        for statement, params in statements:
            connection.execute(statement, params)
        connection.commit()
    return path


def _john_id(database: Path) -> int:
    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with sessionmaker(bind=engine)() as session:
            user_id = session.scalar(select(User.id).where(User.username == "john"))
        assert user_id is not None
        return user_id
    finally:
        engine.dispose()


def test_missing_legacy_file_imports_nothing(database: Path, tmp_path: Path) -> None:
    assert import_legacy_audit(database, tmp_path / "absent-audit.db") == 0


def test_legacy_file_cannot_be_the_application_database(database: Path) -> None:
    with pytest.raises(ValueError, match="must be different"):
        import_legacy_audit(database, database)


def test_audit_events_import_once_and_decode_json(database: Path, tmp_path: Path) -> None:
    legacy = _legacy(
        tmp_path / "legacy-audit.db",
        (AUDIT_EVENTS_DDL, ()),
        (
            "INSERT INTO audit_events (event_uid, occurred_at, entity_type, entity_id, action, "
            "changed_fields, previous_values, new_values, correlation_id) "
            "VALUES ('uid-1', '2026-06-01T10:00:00', 'project', 7, 'update', "
            '\'{"fields": ["status"]}\', \'{"status": "pending"}\', \'{"status": "active"}\', '
            "'corr-1')",
            (),
        ),
        (
            "INSERT INTO audit_events (occurred_at, entity_type, action, correlation_id) "
            "VALUES ('2026-06-02T10:00:00', 'daily_entry', 'create', 'corr-2')",
            (),
        ),
    )
    assert import_legacy_audit(database, legacy) == 2
    assert import_legacy_audit(database, legacy) == 0

    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with sessionmaker(bind=engine)() as session:
            project_event = session.scalar(
                select(AuditEvent).where(AuditEvent.event_uid == "uid-1")
            )
            assert project_event is not None
            assert project_event.new_values == {"status": "active"}
            assert project_event.previous_values == {"status": "pending"}
            assert project_event.changed_fields == {"fields": ["status"]}
            generated = session.scalars(
                select(AuditEvent).where(AuditEvent.event_uid.like("archive-%"))
            ).all()
            assert len(generated) == 1
            assert generated[0].entity_type == "daily_entry"
    finally:
        engine.dispose()


def test_request_logs_import_with_generated_uid(database: Path, tmp_path: Path) -> None:
    legacy = _legacy(
        tmp_path / "legacy-requests.db",
        (REQUEST_LOGS_DDL, ()),
        (
            "INSERT INTO request_logs (occurred_at, request_id, method, path, status_code, "
            "duration_ms) VALUES ('2026-06-01T10:00:00', 'req-1', 'GET', '/entries', 200, 12)",
            (),
        ),
    )
    assert import_legacy_audit(database, legacy) == 1
    assert import_legacy_audit(database, legacy) == 0

    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with sessionmaker(bind=engine)() as session:
            logs = session.scalars(select(RequestLog).where(RequestLog.path == "/entries")).all()
            assert len(logs) == 1
            assert logs[0].event_uid.startswith("archive-")
    finally:
        engine.dispose()


def test_legacy_audit_logs_table_maps_actor_names_once(database: Path, tmp_path: Path) -> None:
    john_id = _john_id(database)
    legacy = _legacy(
        tmp_path / "legacy-logs.db",
        (AUDIT_LOGS_DDL, ()),
        (
            "INSERT INTO audit_logs (id, occurred_at, actor_user_id, entity_type, entity_id, "
            "action, correlation_id) "
            "VALUES (41, '2026-05-01T09:00:00', ?, 'role', 3, 'update', 'legacy-1')",
            (john_id,),
        ),
        (
            "INSERT INTO audit_logs (id, occurred_at, actor_user_id, entity_type, action, "
            "correlation_id) "
            "VALUES (42, '2026-05-01T09:05:00', NULL, 'setting', 'settings_change', 'legacy-2')",
            (),
        ),
    )
    assert import_legacy_audit(database, legacy) == 2
    assert import_legacy_audit(database, legacy) == 0

    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with sessionmaker(bind=engine)() as session:
            mapped = session.scalar(select(AuditEvent).where(AuditEvent.legacy_id == 41))
            assert mapped is not None
            assert mapped.actor_name == "John"
            assert mapped.event_uid.startswith("archive-")
            unattributed = session.scalar(select(AuditEvent).where(AuditEvent.legacy_id == 42))
            assert unattributed is not None
            assert unattributed.actor_name is None
            assert unattributed.actor_role is None
    finally:
        engine.dispose()


def test_activity_retention_cutoff_only_moves_forward(database: Path, tmp_path: Path) -> None:
    first = _legacy(
        tmp_path / "retention-1.db",
        (RETENTION_DDL, ()),
        ("INSERT INTO activity_retention (id, cutoff) VALUES (1, '2020-01-01T00:00:00+00:00')", ()),
    )
    assert import_legacy_audit(database, first) == 0

    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with sessionmaker(bind=engine)() as session:
            assert session.get(ActivityRetention, 1).cutoff.year == 2020
    finally:
        engine.dispose()

    earlier = _legacy(
        tmp_path / "retention-2.db",
        (RETENTION_DDL, ()),
        ("INSERT INTO activity_retention (id, cutoff) VALUES (1, '2019-01-01T00:00:00+00:00')", ()),
    )
    import_legacy_audit(database, earlier)
    later = _legacy(
        tmp_path / "retention-3.db",
        (RETENTION_DDL, ()),
        ("INSERT INTO activity_retention (id, cutoff) VALUES (1, '2024-01-01T00:00:00+00:00')", ()),
    )
    import_legacy_audit(database, later)

    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with sessionmaker(bind=engine)() as session:
            assert session.get(ActivityRetention, 1).cutoff.year == 2024
    finally:
        engine.dispose()


def test_retention_row_without_a_legacy_cutoff_is_left_alone(
    database: Path, tmp_path: Path
) -> None:
    empty = _legacy(tmp_path / "retention-empty.db", (RETENTION_DDL, ()))
    assert import_legacy_audit(database, empty) == 0
    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with sessionmaker(bind=engine)() as session:
            assert session.get(ActivityRetention, 1) is None
    finally:
        engine.dispose()

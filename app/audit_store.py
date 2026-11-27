"""Audit records stored in the local SQLite audit database."""

import hashlib
import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database import Base, build_engine, write_intent
from app.models import ActivityRetention, AppSetting
from app.models import AuditEvent as AuditEvent
from app.models import RequestLog as RequestLog

IMPORT_KEY = "_separate_audit_import_done"
logger = logging.getLogger("daily_tracker.audit_store")


class AuditStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = build_engine(f"sqlite:///{self.path.as_posix()}")
        self.sessions = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)
        self.ensure_schema()

    def ensure_schema(self) -> None:
        Base.metadata.create_all(
            self.engine,
            tables=[
                Base.metadata.tables["audit_events"],
                Base.metadata.tables["request_logs"],
                Base.metadata.tables["activity_retention"],
            ],
            checkfirst=True,
        )
        triggers = (
            "CREATE TRIGGER IF NOT EXISTS audit_events_no_update "
            "BEFORE UPDATE ON audit_events BEGIN "
            "SELECT RAISE(ABORT, 'audit_events is append-only'); END",
            "CREATE TRIGGER IF NOT EXISTS audit_events_no_delete "
            "BEFORE DELETE ON audit_events BEGIN "
            "SELECT RAISE(ABORT, 'audit_events is append-only'); END",
            "CREATE TRIGGER IF NOT EXISTS request_logs_no_update "
            "BEFORE UPDATE ON request_logs BEGIN "
            "SELECT RAISE(ABORT, 'request_logs is append-only'); END",
            "CREATE TRIGGER IF NOT EXISTS request_logs_no_delete "
            "BEFORE DELETE ON request_logs "
            "WHEN OLD.occurred_at >= COALESCE("
            "(SELECT cutoff FROM activity_retention WHERE id = 1), '0') "
            "BEGIN SELECT RAISE(ABORT, "
            "'request_logs is append-only until the retention cutoff'); END",
            "CREATE TRIGGER IF NOT EXISTS activity_retention_insert_guard "
            "BEFORE INSERT ON activity_retention "
            "WHEN NEW.id <> 1 OR datetime(NEW.cutoff) > datetime('now', '-1 day') "
            "BEGIN SELECT RAISE(ABORT, 'invalid activity retention cutoff'); END",
            "CREATE TRIGGER IF NOT EXISTS activity_retention_update_guard "
            "BEFORE UPDATE ON activity_retention "
            "WHEN NEW.id <> OLD.id OR NEW.cutoff < OLD.cutoff "
            "OR datetime(NEW.cutoff) > datetime('now', '-1 day') "
            "BEGIN SELECT RAISE(ABORT, "
            "'the activity retention cutoff can only move forward'); END",
            "CREATE TRIGGER IF NOT EXISTS activity_retention_no_delete "
            "BEFORE DELETE ON activity_retention BEGIN "
            "SELECT RAISE(ABORT, 'activity_retention cannot be deleted'); END",
        )
        with self.engine.begin() as connection:
            for trigger in triggers:
                connection.exec_driver_sql(trigger)

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self.sessions() as session:
            yield session

    def write_request(self, row: dict[str, Any]) -> None:
        with write_intent(), self.session() as session:
            session.add(RequestLog(**row))
            session.commit()

    def write_event(self, row: dict[str, Any]) -> None:
        with self.session() as session:
            session.add(AuditEvent(**row))
            session.commit()

    def dispose(self) -> None:
        self.engine.dispose()


def _archive_uid(table: str, row: sqlite3.Row) -> str:
    raw = json.dumps(dict(row), sort_keys=True, separators=(",", ":"), default=str)
    return "archive-" + hashlib.sha256(f"{table}:{raw}".encode()).hexdigest()[:56]


def import_archive(data_path: Path, archive_path: Path) -> int:
    """Import the prior separate audit database once, without changing the source."""
    data_path, archive_path = data_path.resolve(), archive_path.resolve()
    if data_path == archive_path:
        raise ValueError("The audit archive and application database must be different files.")
    engine = build_engine(f"sqlite:///{data_path.as_posix()}")
    try:
        with Session(engine) as session:
            if session.get(AppSetting, IMPORT_KEY) is not None:
                return 0
            imported = 0
            if archive_path.exists():
                with closing(
                    sqlite3.connect(archive_path.as_uri() + "?mode=ro", uri=True)
                ) as source:
                    source.row_factory = sqlite3.Row
                    source.execute("BEGIN")
                    models = (("audit_events", AuditEvent), ("request_logs", RequestLog))
                    for table, model in models:
                        rows = source.execute(f"SELECT * FROM {table} ORDER BY id")
                        for row in rows:
                            values = dict(row)
                            values.pop("id")
                            values["event_uid"] = _archive_uid(table, row)
                            values["occurred_at"] = datetime.fromisoformat(values["occurred_at"])
                            if table == "audit_events":
                                for column in ("changed_fields", "previous_values", "new_values"):
                                    if values[column] is not None:
                                        values[column] = json.loads(values[column])
                            session.add(model(**values))
                            imported += 1
            session.flush()
            with closing(sqlite3.connect(data_path.as_uri() + "?mode=ro", uri=True)) as source:
                source.row_factory = sqlite3.Row
                users = {
                    row["id"]: row
                    for row in source.execute("SELECT id, display_name, job_title FROM users")
                }
                for row in source.execute("SELECT * FROM audit_logs ORDER BY id"):
                    if (
                        session.scalar(
                            select(AuditEvent.id).where(AuditEvent.legacy_id == row["id"])
                        )
                        is not None
                    ):
                        continue
                    values = dict(row)
                    legacy_id = values.pop("id")
                    values["event_uid"] = _archive_uid("audit_logs", row)
                    values["legacy_id"] = legacy_id
                    values["occurred_at"] = datetime.fromisoformat(values["occurred_at"])
                    actor = users.get(values["actor_user_id"])
                    values["actor_name"] = actor["display_name"] if actor else None
                    values["actor_role"] = actor["job_title"] if actor else None
                    for column in ("changed_fields", "previous_values", "new_values"):
                        if values[column] is not None:
                            values[column] = json.loads(values[column])
                    session.add(AuditEvent(**values))
                    imported += 1
            session.add(
                AppSetting(key=IMPORT_KEY, value=True, description="Audit archive imported.")
            )
            session.commit()
            return imported
    finally:
        engine.dispose()


def import_sqlite_audit_history(source_path: Path, audit_path: Path) -> int:
    """Copy history from an operational SQLite DB into its own SQLite audit file."""
    source_path, audit_path = source_path.resolve(), audit_path.resolve()
    if source_path == audit_path:
        raise ValueError(
            "The SQLite operational database and audit database must be different files."
        )
    if not source_path.exists():
        return 0
    store = AuditStore(audit_path)
    imported = 0
    try:
        with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
            source.row_factory = sqlite3.Row
            tables = {
                row[0]
                for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            users = {}
            if "users" in tables:
                users = {
                    row["id"]: row
                    for row in source.execute("SELECT id, display_name, job_title FROM users")
                }
            with store.session() as target:
                if "audit_events" in tables:
                    columns = {
                        row[1] for row in source.execute('PRAGMA table_info("audit_events")')
                    }
                    for row in source.execute("SELECT * FROM audit_events ORDER BY id"):
                        values = dict(row)
                        values = {key: value for key, value in values.items() if key in columns}
                        values.pop("id", None)
                        if not values.get("event_uid"):
                            values["event_uid"] = _archive_uid("audit_events", row)
                        values["occurred_at"] = datetime.fromisoformat(values["occurred_at"])
                        for name in ("changed_fields", "previous_values", "new_values"):
                            if values.get(name) is not None and isinstance(values[name], str):
                                values[name] = json.loads(values[name])
                        if (
                            target.scalar(
                                select(AuditEvent.id).where(
                                    AuditEvent.event_uid == values["event_uid"]
                                )
                            )
                            is None
                        ):
                            target.add(AuditEvent(**values))
                            imported += 1
                if "audit_logs" in tables:
                    for row in source.execute("SELECT * FROM audit_logs ORDER BY id"):
                        values = dict(row)
                        legacy_id = values.pop("id")
                        if (
                            target.scalar(
                                select(AuditEvent.id).where(AuditEvent.legacy_id == legacy_id)
                            )
                            is not None
                        ):
                            continue
                        values["event_uid"] = _archive_uid("audit_logs", row)
                        values["legacy_id"] = legacy_id
                        values["occurred_at"] = datetime.fromisoformat(values["occurred_at"])
                        actor = users.get(values.get("actor_user_id"))
                        values["actor_name"] = actor["display_name"] if actor else None
                        values["actor_role"] = actor["job_title"] if actor else None
                        for name in ("changed_fields", "previous_values", "new_values"):
                            if values.get(name) is not None and isinstance(values[name], str):
                                values[name] = json.loads(values[name])
                        target.add(AuditEvent(**values))
                        imported += 1
                if "request_logs" in tables:
                    for row in source.execute("SELECT * FROM request_logs ORDER BY id"):
                        values = dict(row)
                        values.pop("id", None)
                        event_uid = values.get("event_uid") or _archive_uid("request_logs", row)
                        values["event_uid"] = event_uid
                        values["occurred_at"] = datetime.fromisoformat(values["occurred_at"])
                        if (
                            target.scalar(
                                select(RequestLog.id).where(RequestLog.event_uid == event_uid)
                            )
                            is None
                        ):
                            target.add(RequestLog(**values))
                            imported += 1
                if "activity_retention" in tables:
                    retention = source.execute(
                        "SELECT id, cutoff FROM activity_retention WHERE id = 1"
                    ).fetchone()
                    if retention is not None:
                        cutoff = datetime.fromisoformat(retention["cutoff"])
                        current = target.get(ActivityRetention, 1)
                        if current is None:
                            target.add(ActivityRetention(id=1, cutoff=cutoff))
                        elif current.cutoff.replace(tzinfo=None) < cutoff.replace(tzinfo=None):
                            current.cutoff = cutoff
                target.commit()
    finally:
        store.dispose()
    return imported


_store: AuditStore | None = None


def get_store() -> AuditStore:
    global _store
    if _store is None:
        _store = AuditStore(get_settings().audit_database_path)
    return _store


def set_store(store: AuditStore | None) -> AuditStore | None:
    global _store
    previous, _store = _store, store
    return previous


def queue_event(session: Session, row: dict[str, Any]) -> None:
    bind = session.get_bind()
    bound_engine = bind if isinstance(bind, Engine) else bind.engine
    store = get_store()
    if bind.dialect.name == "sqlite" and bound_engine.url.database:
        operational_path = Path(bound_engine.url.database).resolve()
        if operational_path == store.path.resolve():
            session.add(AuditEvent(**row))
            return
    session.info.setdefault("pending_sqlite_audit_events", []).append(dict(row))


@event.listens_for(Session, "after_commit")
def _write_external_audit_events(session: Session) -> None:
    rows = session.info.pop("pending_sqlite_audit_events", [])
    for row in rows:
        try:
            get_store().write_event(row)
        except Exception:
            logger.exception(
                "Operational data committed but its SQLite audit event could not be recorded."
            )

"""Import audit history from a retired separate audit SQLite file into the application database."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import build_engine
from app.models import ActivityRetention, AuditEvent, RequestLog, User

JSON_COLUMNS = ("changed_fields", "previous_values", "new_values")


def _archive_uid(table: str, row: sqlite3.Row) -> str:
    raw = json.dumps(dict(row), sort_keys=True, separators=(",", ":"), default=str)
    return "archive-" + hashlib.sha256(f"{table}:{raw}".encode()).hexdigest()[:56]


def _values(model: Any, row: sqlite3.Row, *, skip: frozenset[str] = frozenset()) -> dict[str, Any]:
    names = {column.name for column in model.__table__.columns}
    values = {key: value for key, value in dict(row).items() if key in names and key not in skip}
    if isinstance(values.get("occurred_at"), str):
        values["occurred_at"] = datetime.fromisoformat(values["occurred_at"])
    for name in JSON_COLUMNS:
        if isinstance(values.get(name), str):
            values[name] = json.loads(values[name])
    return values


def _import_events(session: Session, source: sqlite3.Connection) -> int:
    imported = 0
    for row in source.execute("SELECT * FROM audit_events ORDER BY id"):
        values = _values(AuditEvent, row, skip=frozenset({"id"}))
        values.setdefault("event_uid", None)
        if not values["event_uid"]:
            values["event_uid"] = _archive_uid("audit_events", row)
        if session.scalar(select(AuditEvent.id).where(AuditEvent.event_uid == values["event_uid"])):
            continue
        session.add(AuditEvent(**values))
        imported += 1
    return imported


def _import_legacy_events(
    session: Session, source: sqlite3.Connection, users: dict[int, Any]
) -> int:
    imported = 0
    for row in source.execute("SELECT * FROM audit_logs ORDER BY id"):
        legacy_id = dict(row)["id"]
        if session.scalar(select(AuditEvent.id).where(AuditEvent.legacy_id == legacy_id)):
            continue
        values = _values(AuditEvent, row, skip=frozenset({"id"}))
        values["event_uid"] = _archive_uid("audit_logs", row)
        values["legacy_id"] = legacy_id
        actor_id = values.get("actor_user_id")
        actor = users.get(actor_id) if actor_id is not None else None
        values["actor_name"] = actor.display_name if actor else None
        values["actor_role"] = actor.job_title if actor else None
        session.add(AuditEvent(**values))
        imported += 1
    return imported


def _import_requests(session: Session, source: sqlite3.Connection) -> int:
    imported = 0
    for row in source.execute("SELECT * FROM request_logs ORDER BY id"):
        values = _values(RequestLog, row, skip=frozenset({"id"}))
        values["event_uid"] = values.get("event_uid") or _archive_uid("request_logs", row)
        if session.scalar(select(RequestLog.id).where(RequestLog.event_uid == values["event_uid"])):
            continue
        session.add(RequestLog(**values))
        imported += 1
    return imported


def _advance_retention(session: Session, source: sqlite3.Connection) -> None:
    row = source.execute("SELECT cutoff FROM activity_retention WHERE id = 1").fetchone()
    if row is None:
        return
    cutoff = datetime.fromisoformat(row[0])
    current = session.get(ActivityRetention, 1)
    if current is None:
        session.add(ActivityRetention(id=1, cutoff=cutoff))
    elif current.cutoff.replace(tzinfo=None) < cutoff.replace(tzinfo=None):
        current.cutoff = cutoff


def import_legacy_audit(database_path: Path, legacy_path: Path) -> int:
    """Merge audit rows from a retired audit file. Rows already present are skipped."""
    database_path, legacy_path = database_path.resolve(), legacy_path.resolve()
    if database_path == legacy_path:
        raise ValueError("The retired audit file and the application database must be different.")
    if not legacy_path.is_file():
        return 0
    engine = build_engine(f"sqlite:///{database_path.as_posix()}")
    try:
        with (
            Session(engine) as session,
            closing(sqlite3.connect(legacy_path.as_uri() + "?mode=ro", uri=True)) as source,
        ):
            source.row_factory = sqlite3.Row
            tables = {
                row[0]
                for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            users = {
                row.id: row
                for row in session.execute(select(User.id, User.display_name, User.job_title))
            }
            imported = 0
            if "audit_events" in tables:
                imported += _import_events(session, source)
            if "audit_logs" in tables:
                imported += _import_legacy_events(session, source, users)
            if "request_logs" in tables:
                imported += _import_requests(session, source)
            if "activity_retention" in tables:
                _advance_retention(session, source)
            session.commit()
            return imported
    finally:
        engine.dispose()

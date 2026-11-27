"""Audit records stored in the application database."""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database import build_engine, write_intent
from app.models import AppSetting
from app.models import AuditEvent as AuditEvent
from app.models import RequestLog as RequestLog

IMPORT_KEY = "_separate_audit_import_done"


class AuditStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.engine = build_engine(f"sqlite:///{self.path.as_posix()}")
        self.sessions = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self.sessions() as session:
            yield session

    def write_request(self, row: dict[str, Any]) -> None:
        with write_intent(), self.session() as session:
            session.add(RequestLog(**row))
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


_store: AuditStore | None = None


def get_store() -> AuditStore:
    global _store
    if _store is None:
        _store = AuditStore(get_settings().database_path)
    return _store


def set_store(store: AuditStore | None) -> AuditStore | None:
    global _store
    previous, _store = _store, store
    return previous


def queue_event(session: Session, row: dict[str, Any]) -> None:
    session.add(AuditEvent(**row))

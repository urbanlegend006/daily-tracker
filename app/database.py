from collections.abc import Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

# Write transactions take SQLite's write lock up front ("BEGIN IMMEDIATE"). A deferred
# transaction that reads and then writes can fail with SQLITE_BUSY when another connection
# committed in between; an immediate one waits for the lock (busy_timeout) instead.
_write_intent: ContextVar[bool] = ContextVar("write_intent", default=False)


class Base(DeclarativeBase):
    pass


def set_write_intent(value: bool) -> None:
    _write_intent.set(value)


@contextmanager
def write_intent() -> Iterator[None]:
    token = _write_intent.set(True)
    try:
        yield
    finally:
        _write_intent.reset(token)


def build_engine(url: str) -> Engine:
    if url.startswith("sqlite:"):
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(connection: Any, _record: object) -> None:
            # SQLite DBAPI connection methods are intentionally duck-typed here so this module
            # does not need to import sqlite3 in its MySQL-only startup path.
            connection.isolation_level = None
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

        @event.listens_for(engine, "begin")
        def _begin_sqlite_transaction(connection: Connection) -> None:
            connection.exec_driver_sql("BEGIN IMMEDIATE" if _write_intent.get() else "BEGIN")
    else:
        engine = create_engine(url, pool_pre_ping=True, pool_recycle=1800)

    return engine


settings = get_settings()
engine = build_engine(settings.database_url or f"sqlite:///{settings.database_path.as_posix()}")
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


def foreign_keys_enabled(db_engine: Engine = engine) -> bool:
    with db_engine.connect() as connection:
        if db_engine.dialect.name == "sqlite":
            enabled = connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
        else:
            enabled = connection.exec_driver_sql("SELECT @@FOREIGN_KEY_CHECKS").scalar_one()
        return int(enabled) == 1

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
def write_intent(enabled: bool = True) -> Iterator[None]:
    token = _write_intent.set(enabled)
    try:
        yield
    finally:
        _write_intent.reset(token)


def build_engine(url: str) -> Engine:
    engine = create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(connection: Any, _record: object) -> None:
        connection.isolation_level = None
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=20000")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    @event.listens_for(engine, "begin")
    def _begin_sqlite_transaction(connection: Connection) -> None:
        connection.exec_driver_sql("BEGIN IMMEDIATE" if _write_intent.get() else "BEGIN")

    return engine


settings = get_settings()
engine = build_engine(f"sqlite:///{settings.database_path.as_posix()}")
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


def foreign_keys_enabled(db_engine: Engine = engine) -> bool:
    with db_engine.connect() as connection:
        enabled = connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
        return int(enabled) == 1

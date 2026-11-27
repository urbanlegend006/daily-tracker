import argparse
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, create_engine, func, insert, inspect, select, text
from sqlalchemy.engine import make_url

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from app.audit_store import get_store, import_archive, import_sqlite_audit_history
from app.auth import service as accounts
from app.config import get_settings
from app.database import Base, SessionLocal, build_engine, engine, write_intent
from app.domain.errors import DomainError
from app.models import AppSetting, User
from app.services import admin as admin_service
from app.services import dev_data
from app.services.retention import prune_activity
from app.services.seed import CATALOG_MARKER, PERMISSION_CATALOG_VERSION, seed_defaults

ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger("daily_tracker.cli")


def database_url(database_path: Path | None = None) -> str:
    if database_path is not None:
        return f"sqlite:///{Path(database_path).resolve().as_posix()}"
    settings = get_settings()
    return settings.database_url or f"sqlite:///{settings.database_path.resolve().as_posix()}"


def alembic_config(database_path: Path | None = None) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    # ConfigParser treats percent-encoded URL credentials as interpolation syntax.
    configured = database_url(database_path)
    if database_path is None:
        configured = get_settings().database_migration_url or configured
    config.set_main_option("sqlalchemy.url", configured.replace("%", "%%"))
    config.attributes["explicit_url"] = True
    config.attributes["configure_logger"] = False
    return config


def initialize_database(database_path: Path | None = None) -> None:
    if database_path is not None:
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        config = alembic_config(path)
    else:
        if engine.dialect.name == "sqlite":
            get_settings().database_path.parent.mkdir(parents=True, exist_ok=True)
        config = alembic_config()
    if database_path is None:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            has_version = "alembic_version" in tables and (
                connection.execute(text("SELECT 1 FROM alembic_version LIMIT 1")).first()
                is not None
            )
        if (
            "alembic_version" in tables
            and not has_version
            and set(Base.metadata.tables).issubset(tables)
        ):
            logger.warning(
                "Found a complete schema without its migration marker; stamping a baseline and "
                "applying remaining migrations."
            )
            revision = "head"
            if engine.dialect.name == "sqlite":
                daily_columns = {
                    column["name"] for column in inspect(engine).get_columns("daily_entries")
                }
                if "active_work_date" not in daily_columns:
                    revision = "f3c5a8d91b72"
            command.stamp(config, revision)
            if revision != "head":
                command.upgrade(config, "head")
            initialize_audit_database()
            return
    command.upgrade(config, "head")
    logger.info("Database schema is current.")
    if database_path is None:
        initialize_audit_database()


def initialize_audit_database() -> None:
    settings = get_settings()
    if engine.dialect.name == "mysql":
        logger.info("Audit and request history use the operational MySQL database.")
        return
    store = get_store()
    store.ensure_schema()
    imported = 0
    if settings.database_path.resolve() != settings.audit_database_path.resolve():
        imported = import_sqlite_audit_history(settings.database_path, settings.audit_database_path)
    if imported:
        logger.info("Copied %d existing audit record(s) into SQLite audit storage.", imported)
    logger.info("Audit history is stored in %s.", store.path)


def seed_database() -> None:
    with SessionLocal() as session:
        seed_defaults(session)
        session.commit()
    logger.info("Default roles, permissions, lookups, settings and the default team are seeded.")


def database_setup_needed() -> str | None:
    settings = get_settings()
    configured_engine = build_engine(database_url())
    if configured_engine.dialect.name == "sqlite" and not settings.database_path.resolve().exists():
        configured_engine.dispose()
        return "The configured database does not exist."
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    try:
        with configured_engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            if "alembic_version" not in tables:
                return "The configured database needs migrations."
            current = (
                connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
            )
            if current != [head]:
                return "The configured database needs migrations."
            if "app_settings" not in tables:
                return "The configured database needs default data."
            marker = connection.execute(
                select(AppSetting.value).where(AppSetting.key == CATALOG_MARKER)
            ).scalar_one_or_none()
            if not isinstance(marker, int) or marker < PERMISSION_CATALOG_VERSION:
                return "The configured database needs default data."
        return None
    finally:
        configured_engine.dispose()


def check_database_connection() -> int:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as error:
        print(f"Database connection failed: {error}")
        return 1
    print(f"Database connection is available ({engine.dialect.name}).")
    return 0


def server_bind_settings() -> int:
    settings = get_settings()
    print(json.dumps({"host": settings.app_host, "port": settings.app_port}))
    return 0


def import_sqlite_database(source_path: Path) -> int:
    """Copy operational rows from a read-only SQLite source into an empty MySQL schema."""
    if engine.dialect.name != "mysql":
        raise RuntimeError("import-sqlite requires DATABASE_URL to point to MySQL.")
    source_path = source_path.resolve()
    if not source_path.is_file():
        raise FileNotFoundError(f"SQLite source database not found: {source_path}")
    source_url = f"sqlite+pysqlite:///{source_path.as_posix()}?mode=ro&uri=true"
    source_engine = create_engine(source_url)
    excluded = {"audit_events", "request_logs", "audit_logs", "activity_retention", "id_floors"}
    tables = [table for table in Base.metadata.sorted_tables if table.name not in excluded]
    imported: dict[str, int] = {}
    id_floors: dict[str, int] = {}
    try:
        with source_engine.connect() as source:
            source_names = set(inspect(source).get_table_names())
            if "alembic_version" not in source_names:
                raise ValueError("The SQLite source is not a migrated Daily Tracker database.")
            if "id_floors" in source_names:
                id_floors = {
                    str(table_name): int(last_id)
                    for table_name, last_id in source.execute(
                        text("SELECT table_name, last_id FROM id_floors")
                    )
                }
            imported_tables = {table.name for table in tables}
            for child_table in tables:
                if child_table.name not in source_names:
                    continue
                for foreign_key in child_table.foreign_keys:
                    parent_table = foreign_key.column.table
                    if (
                        parent_table.name not in imported_tables
                        or parent_table.name not in source_names
                    ):
                        continue
                    child_column = foreign_key.parent
                    parent_column = foreign_key.column
                    orphan_count = source.execute(
                        select(func.count())
                        .select_from(
                            child_table.outerjoin(parent_table, child_column == parent_column)
                        )
                        .where(child_column.is_not(None), parent_column.is_(None))
                    ).scalar_one()
                    if orphan_count:
                        raise ValueError(
                            f"SQLite source has {orphan_count} orphan relationship(s) from "
                            f"{child_table.name}.{child_column.name} to "
                            f"{parent_table.name}.{parent_column.name}."
                        )
            for table in tables:
                if table.name not in source_names:
                    continue
                with engine.connect() as target:
                    already_has_data = target.execute(
                        select(text("1")).select_from(table).limit(1)
                    ).first()
                if already_has_data:
                    raise ValueError(
                        f"The MySQL table {table.name} already has data; "
                        "the import requires an empty target."
                    )
            # Raise sequences before importing so a missing DDL privilege cannot leave a partially
            # imported database with an unsafe next ID. Explicit imported IDs can only raise them.
            sequence_url = get_settings().database_migration_url or database_url()
            sequence_engine = create_engine(sequence_url, pool_pre_ping=True)
            try:
                preparer = sequence_engine.dialect.identifier_preparer
                with sequence_engine.connect() as sequence_connection:
                    for table_name, floor in id_floors.items():
                        floor_table = Base.metadata.tables.get(table_name)
                        if (
                            table_name in excluded
                            or floor_table is None
                            or "id" not in floor_table.c
                            or table_name not in source_names
                        ):
                            continue
                        source_max = source.execute(
                            select(floor_table.c.id).order_by(floor_table.c.id.desc()).limit(1)
                        ).scalar()
                        next_id = max(int(source_max or 0), int(floor)) + 1
                        quoted = preparer.quote(table_name)
                        sequence_connection.exec_driver_sql(
                            f"ALTER TABLE {quoted} AUTO_INCREMENT = {next_id}"
                        )
                    sequence_connection.commit()
            finally:
                sequence_engine.dispose()
            with engine.begin() as target:
                for table in tables:
                    if table.name not in source_names:
                        continue
                    rows = source.execute(select(table)).mappings().all()
                    if rows:
                        values = [
                            {
                                key: value
                                for key, value in row.items()
                                if table.c[key].computed is None
                            }
                            for row in rows
                        ]
                        target.execute(insert(table), values)
                    imported[table.name] = len(rows)
                for table_name, expected in imported.items():
                    actual = target.execute(
                        text(f"SELECT COUNT(*) FROM `{table_name}`")
                    ).scalar_one()
                    if actual != expected:
                        raise RuntimeError(
                            f"Import verification failed for {table_name}: "
                            f"source {expected}, target {actual}."
                        )
    finally:
        source_engine.dispose()
    for table_name, count in imported.items():
        logger.info("Imported %s: %d row(s).", table_name, count)
    return sum(imported.values())


def _require_development(command_name: str) -> None:
    if get_settings().app_env != "development":
        raise RuntimeError(f"{command_name} is only allowed when APP_ENV=development.")


def _show_password(account: str, password: str) -> None:
    print(f"Temporary password for {account}: {password}")
    print("It is shown only once and must be changed at the first sign-in.")


def create_admin() -> int:
    with write_intent(), SessionLocal() as session:
        user, password = accounts.ensure_admin(session)
        session.commit()
    if password is None:
        print(f"The {user.username} account already exists. Use reset-admin-password if needed.")
        return 0
    _show_password(user.username, password)
    return 0


def seed_dev_admin() -> int:
    """Create the development-only `admin` / `admin` first-user bootstrap."""
    _require_development("seed-dev-admin")
    with write_intent(), SessionLocal() as session:
        admin, password = accounts.ensure_admin(session, initial_password="admin")
        session.commit()
    if password is None:
        print(f"The {admin.username} account already exists; its password was not overwritten.")
    else:
        print("Development Admin is ready: username=admin password=admin")
        print("This account must change its password at first sign-in.")
    return 0


def reset_admin_password() -> int:
    with write_intent(), SessionLocal() as session:
        user = session.scalar(select(User).where(User.username == accounts.ADMIN_USERNAME))
        if user is None:
            print("There is no admin account yet. Run create-admin first.")
            return 2
        password = accounts.issue_temporary_password(session, None, None, user)
        session.commit()
    _show_password(user.username, password)
    return 0


def create_user(email: str, name: str, role: str) -> int:
    with write_intent(), SessionLocal() as session:
        admin = session.scalar(select(User).where(User.username == accounts.ADMIN_USERNAME))
        if admin is None:
            print("Run create-admin first; new accounts are recorded as created by the Admin.")
            return 2
        try:
            user = admin_service.save_user(
                session,
                None,
                admin,
                admin_service.UserInput(display_name=name, email=email, role_code=role),
            )
            password = accounts.issue_temporary_password(session, None, admin, user)
        except DomainError as error:
            print(error.message)
            return 2
        session.commit()
    _show_password(user.email or user.username, password)
    return 0


def unlock_user(identifier: str) -> int:
    with write_intent(), SessionLocal() as session:
        user = accounts.find_account(session, identifier)
        if user is None:
            print(f"No account found for {identifier}.")
            return 2
        accounts.unlock(session, None, None, user)
        session.commit()
    print(f"{user.email or user.username} can sign in again.")
    return 0


def remove_samples() -> int:
    _require_development("remove-sample-data")
    backup = create_backup("pre-sample-removal")
    print(f"Backup created first: {backup}")
    with write_intent(), SessionLocal() as session:
        try:
            report = dev_data.remove_sample_data(session)
        except DomainError as error:
            session.rollback()
            print(error.message)
            return 2
        session.commit()
    if not report.users and not report.projects:
        print("No seeded sample data was found.")
        return 0
    print(f"Removed sample users: {', '.join(report.users) or 'none'}")
    print(f"Removed sample projects: {', '.join(report.projects) or 'none'}")
    for table, count in sorted(report.rows.items()):
        print(f"  {table}: {count} row(s)")
    print("Audit history was kept.")
    return 0


def seed_dev() -> int:
    _require_development("seed-dev-data")
    with write_intent(), SessionLocal() as session:
        try:
            created = dev_data.seed_dev_data(session)
        except DomainError as error:
            session.rollback()
            print(error.message)
            return 2
        session.commit()
    print(f"Development data is ready for {dev_data.TEST_USER_EMAIL}.")
    for account, password in created.items():
        _show_password(account, password)
    return 0


def prune_activity_log(days: int) -> int:
    settings = get_settings()
    count, archive = prune_activity(engine, days, Path(settings.archive_dir))
    print(
        f"Archived and removed {count} request activity row(s)."
        + (f" File: {archive}" if archive else "")
    )
    return 0


def prune_backups(directory: Path, retention_days: int) -> int:
    cutoff = datetime.now().timestamp() - timedelta(days=retention_days).total_seconds()
    removed = 0
    patterns = ("daily-tracker_*.db", "daily-tracker_*.sql", "daily-tracker-audit_*.db")
    for path in [match for pattern in patterns for match in directory.glob(pattern)]:
        if path.stat().st_mtime < cutoff:
            path.unlink()
            removed += 1
    return removed


def _snapshot(source_engine: Engine, destination: Path) -> None:
    temporary = destination.with_suffix(".db.tmp")
    with source_engine.connect() as source:
        raw_source = source.connection.driver_connection
        if not isinstance(raw_source, sqlite3.Connection):
            raise TypeError("The configured database connection is not a SQLite connection.")
        # closing(): sqlite3's context manager commits but leaves the file open (locked on Windows).
        with closing(sqlite3.connect(temporary)) as target:
            raw_source.backup(target)
    temporary.replace(destination)


def _audit_companion_path(backup_path: Path) -> Path:
    name = backup_path.name.replace("daily-tracker_", "daily-tracker-audit_", 1)
    return backup_path.with_name(name.rsplit(".", 1)[0] + ".db")


def _mysql_executable(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    program_files = Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
    candidates = (
        program_files / "MySQL" / "MySQL Server 8.4" / "bin" / f"{name}.exe",
        program_files / "MySQL" / "MySQL Server 8.0" / "bin" / f"{name}.exe",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError(
        f"{name}.exe was not found. Add the MySQL Server bin directory to PATH or install "
        "MySQL Server 8.4."
    )


@contextmanager
def _mysql_option_file(url_string: str) -> Iterator[tuple[str, str]]:
    url = make_url(url_string)
    if url.get_backend_name() != "mysql" or not url.database:
        raise ValueError("A MySQL URL with a database name is required for this operation.")

    def quote_option(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    content = "\n".join(
        (
            "[client]",
            f"host={quote_option(url.host or '127.0.0.1')}",
            f"port={url.port or 3306}",
            f"user={quote_option(url.username or '')}",
            f"password={quote_option(url.password or '')}",
            "default-character-set=utf8mb4",
            "",
        )
    )
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".cnf", prefix="daily-tracker-mysql-", delete=False
    ) as config_file:
        config_file.write(content)
        filename = config_file.name
    try:
        yield filename, url.database
    finally:
        Path(filename).unlink(missing_ok=True)


def create_backup(label: str = "") -> Path:
    """Back up the application database and its audit history."""
    settings = get_settings()
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(ZoneInfo(settings.display_timezone)).strftime("%Y%m%d_%H%M%S")
    suffix = f"_{label}" if label else ""
    extension = "sql" if engine.dialect.name == "mysql" else "db"
    destination = settings.backup_dir / f"daily-tracker_{timestamp}{suffix}.{extension}"
    audit_destination = settings.backup_dir / f"daily-tracker-audit_{timestamp}{suffix}.db"
    if destination.exists() or audit_destination.exists():
        raise FileExistsError("A backup with this timestamp already exists; retry in a second.")
    try:
        if engine.dialect.name == "mysql":
            executable = _mysql_executable("mysqldump")
            with _mysql_option_file(database_url()) as (option_file, database_name):
                result = subprocess.run(
                    [
                        executable,
                        f"--defaults-extra-file={option_file}",
                        "--single-transaction",
                        "--skip-lock-tables",
                        "--no-tablespaces",
                        "--result-file",
                        str(destination),
                        database_name,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
            if result.returncode:
                raise RuntimeError(
                    f"MySQL backup failed: {result.stderr.strip() or result.stdout.strip()}"
                )
        else:
            _snapshot(engine, destination)
        _snapshot(get_store().engine, audit_destination)
    except Exception:
        destination.unlink(missing_ok=True)
        audit_destination.unlink(missing_ok=True)
        raise
    prune_backups(settings.backup_dir, settings.backup_retention_days)
    return destination


def verify_backup(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Backup not found: {path}")
    if path.suffix.lower() == ".sql":
        if path.stat().st_size == 0:
            raise ValueError("The MySQL backup file is empty.")
        if engine.dialect.name != "mysql":
            raise ValueError("A .sql backup can only be restored when MySQL is configured.")
        return
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if result is None or result[0] != "ok":
            raise ValueError(f"Backup failed the integrity check: {result}")
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        if "alembic_version" not in tables or "daily_entries" not in tables:
            raise ValueError("The file is not a Daily Tracker database.")


def restore_backup(path: Path) -> Path | None:
    """Restore a backup while preserving the current append-only audit history."""
    verify_backup(path)
    settings = get_settings()
    safety: Path | None = None
    if engine.dialect.name == "mysql":
        if path.suffix.lower() != ".sql":
            raise ValueError("The configured MySQL database requires a .sql backup file.")
        audit_snapshot = _audit_companion_path(path)
        if not audit_snapshot.is_file():
            raise FileNotFoundError(f"Matching SQLite audit snapshot not found: {audit_snapshot}")
        safety = create_backup("pre-restore")
        executable = _mysql_executable("mysql")
        migration_url = settings.database_migration_url or database_url()
        with (
            _mysql_option_file(migration_url) as (option_file, database_name),
            path.open("rb") as source,
        ):
            result = subprocess.run(
                [executable, f"--defaults-extra-file={option_file}", database_name],
                stdin=source,
                capture_output=True,
                check=False,
            )
        if result.returncode:
            raise RuntimeError(
                f"MySQL restore failed: {result.stderr.decode(errors='replace').strip()}"
            )
        import_sqlite_audit_history(audit_snapshot, settings.audit_database_path)
        return safety
    database = Path(settings.database_path)
    if database.exists():
        safety = create_backup("pre-restore")
    database.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix="daily-tracker-restore-", suffix=".db", dir=database.parent, delete=False
    ) as temporary:
        staged = Path(temporary.name)
    try:
        with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(staged)) as target:
            source.backup(target)
        initialize_database(staged)
        import_archive(staged, settings.audit_database_path)
        if safety is not None:
            _merge_audit_history(staged, safety)
            _merge_id_floors(staged, safety)
        verify_backup(staged)
        engine.dispose()
        with (
            closing(sqlite3.connect(staged)) as source,
            closing(sqlite3.connect(database)) as target,
        ):
            source.backup(target)
    finally:
        staged.unlink(missing_ok=True)
    audit_snapshot = _audit_companion_path(path)
    if audit_snapshot.is_file():
        import_sqlite_audit_history(audit_snapshot, settings.audit_database_path)
    return safety


def _merge_audit_history(destination: Path, source: Path) -> None:
    with (
        closing(sqlite3.connect(destination)) as target,
        closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as previous,
    ):
        for table in ("audit_events", "request_logs"):
            columns = [
                row[1] for row in target.execute(f"PRAGMA table_info({table})") if row[1] != "id"
            ]
            names = ", ".join(f'"{name}"' for name in columns)
            placeholders = ", ".join("?" for _ in columns)
            uid_index = columns.index("event_uid")
            for row in previous.execute(f"SELECT {names} FROM {table}"):
                existing = target.execute(
                    f"SELECT {names} FROM {table} WHERE event_uid = ?", (row[uid_index],)
                ).fetchone()
                if existing is not None:
                    if existing != row:
                        raise ValueError(f"Conflicting audit record in {table}: {row[uid_index]}")
                    continue
                target.execute(f"INSERT INTO {table} ({names}) VALUES ({placeholders})", row)
        target.commit()


def _merge_id_floors(destination: Path, source: Path) -> None:
    """Raise each table's ID floor to the highest ID the pre-restore database ever issued."""
    with (
        closing(sqlite3.connect(destination)) as target,
        closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as previous,
    ):
        floors = dict(previous.execute("SELECT table_name, last_id FROM id_floors").fetchall())
        for (table,) in previous.execute("SELECT table_name FROM id_floors").fetchall():
            highest = previous.execute(f'SELECT max(id) FROM "{table}"').fetchone()[0] or 0
            floors[table] = max(floors[table], highest)
        for table, last_id in floors.items():
            target.execute(
                "INSERT INTO id_floors (table_name, last_id) VALUES (?, ?) "
                "ON CONFLICT(table_name) DO UPDATE SET last_id = max(last_id, excluded.last_id)",
                (table, last_id),
            )
        target.commit()


def reset_development_database() -> None:
    _require_development("reset-dev")
    if engine.dialect.name != "sqlite":
        raise RuntimeError(
            "reset-dev currently supports SQLite only; recreate MySQL data deliberately instead."
        )
    database = Path(get_settings().database_path)
    engine.dispose()
    for candidate in (
        database,
        database.with_suffix(database.suffix + "-wal"),
        database.with_suffix(database.suffix + "-shm"),
    ):
        candidate.unlink(missing_ok=True)
    initialize_database()
    seed_database()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Daily Tracker maintenance commands.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="Create or upgrade the configured operational database.")
    commands.add_parser("check-db", help="Check database readiness without writing.")
    commands.add_parser("check-db-connection", help="Test the configured database connection.")
    commands.add_parser(
        "database-dialect", help="Print the configured operational database dialect."
    )
    commands.add_parser("server-bind", help="Print the configured app host and port as JSON.")
    import_parser = commands.add_parser(
        "import-sqlite", help="Import operational rows from SQLite into a MySQL database."
    )
    import_parser.add_argument("--source", type=Path, default=get_settings().database_path)
    commands.add_parser(
        "seed", help="Idempotently create roles, permissions, lookups, settings and the team."
    )
    commands.add_parser(
        "create-admin", help="Create the admin account and print a one-time temporary password."
    )
    commands.add_parser(
        "reset-admin-password", help="Print a new one-time temporary password for admin."
    )
    commands.add_parser(
        "seed-dev-admin", help="Development only: pre-register admin/admin for first setup."
    )
    user_parser = commands.add_parser(
        "create-user", help="Create an active account and print a one-time temporary password."
    )
    user_parser.add_argument("--email", required=True)
    user_parser.add_argument("--name", required=True)
    user_parser.add_argument("--role", choices=("engineer", "lead", "manager"), default="engineer")
    unlock_parser = commands.add_parser("unlock-user", help="Unlock an account (email or admin).")
    unlock_parser.add_argument("account")
    prune_parser = commands.add_parser(
        "prune-activity", help="Archive and remove request activity older than the given days."
    )
    prune_parser.add_argument("--days", type=int, default=get_settings().activity_retention_days)
    sample_parser = commands.add_parser(
        "remove-sample-data", help="Development only: remove the seeded sample users and data."
    )
    sample_parser.add_argument("--yes", action="store_true", help="Confirm the removal.")
    commands.add_parser(
        "seed-dev-data", help="Development only: create the test account and realistic data."
    )
    commands.add_parser(
        "backup", help="Create an operational database and SQLite audit backup pair."
    )
    restore_parser = commands.add_parser(
        "restore", help="Restore a backup (stop the application first)."
    )
    restore_parser.add_argument("file", type=Path)
    restore_parser.add_argument("--yes", action="store_true", help="Confirm the restore.")
    reset_parser = commands.add_parser(
        "reset-dev", help="Delete and recreate the development database with default data."
    )
    reset_parser.add_argument("--yes", action="store_true", help="Confirm the reset.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=get_settings().log_level.upper(), format="%(levelname)s %(message)s")
    if args.command == "init-db":
        initialize_database()
    elif args.command == "check-db":
        reason = database_setup_needed()
        if reason:
            logger.info("%s", reason)
            return 2
        logger.info("Database is ready.")
    elif args.command == "check-db-connection":
        return check_database_connection()
    elif args.command == "database-dialect":
        print(engine.dialect.name)
    elif args.command == "server-bind":
        return server_bind_settings()
    elif args.command == "import-sqlite":
        count = import_sqlite_database(args.source)
        print(f"Imported {count} operational row(s) from {args.source.resolve()}.")
    elif args.command == "seed":
        seed_database()
    elif args.command == "create-admin":
        return create_admin()
    elif args.command == "reset-admin-password":
        return reset_admin_password()
    elif args.command == "seed-dev-admin":
        return seed_dev_admin()
    elif args.command == "create-user":
        return create_user(args.email, args.name, args.role)
    elif args.command == "unlock-user":
        return unlock_user(args.account)
    elif args.command == "prune-activity":
        return prune_activity_log(args.days)
    elif args.command == "remove-sample-data":
        if not args.yes:
            print("Refusing to remove sample data without --yes.")
            return 2
        return remove_samples()
    elif args.command == "seed-dev-data":
        return seed_dev()
    elif args.command == "backup":
        print(create_backup())
    elif args.command == "restore":
        if not args.yes:
            print("Refusing to restore without --yes. Stop the application first.")
            return 2
        safety = restore_backup(args.file)
        print(
            f"Restored {args.file}." + (f" Previous database saved to {safety}." if safety else "")
        )
    elif args.command == "reset-dev":
        if not args.yes:
            print("Refusing to reset without --yes.")
            return 2
        reset_development_database()
        print("Development database recreated. Run seed-dev-admin, then sign in as admin/admin.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

import json
import logging
import sqlite3
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import click
import typer
from rich.console import Console
from sqlalchemy import Engine, inspect, select, text

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from app.auth import service as accounts
from app.config import get_settings
from app.database import Base, SessionLocal, build_engine, engine, write_intent
from app.domain.errors import DomainError
from app.models import AppSetting, User
from app.services import admin as admin_service
from app.services import demo_seed, dev_data
from app.services.legacy_audit import import_legacy_audit
from app.services.retention import prune_activity
from app.services.seed import CATALOG_MARKER, PERMISSION_CATALOG_VERSION, seed_defaults

ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger("daily_tracker.cli")
console = Console()
cli_app = typer.Typer(
    name="daily-tracker",
    help="Daily Tracker maintenance commands.",
    add_completion=False,
    no_args_is_help=True,
)


def database_url(database_path: Path | None = None) -> str:
    path = Path(database_path) if database_path is not None else get_settings().database_path
    return f"sqlite:///{path.resolve().as_posix()}"


def alembic_config(database_path: Path | None = None) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    # ConfigParser treats percent-encoded URL credentials as interpolation syntax.
    config.set_main_option("sqlalchemy.url", database_url(database_path).replace("%", "%%"))
    config.attributes["explicit_url"] = True
    config.attributes["configure_logger"] = False
    return config


def initialize_database(database_path: Path | None = None) -> None:
    if database_path is not None:
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        config = alembic_config(path)
    else:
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
                "Found a complete schema without its migration marker; stamping the baseline."
            )
            command.stamp(config, "head")
            warn_retired_audit_file(get_settings().database_path)
            return
    command.upgrade(config, "head")
    logger.info("Database schema is current.")
    if database_path is None:
        warn_retired_audit_file(get_settings().database_path)


def warn_retired_audit_file(database_path: Path) -> None:
    """Audit history lives in the application database; flag a retired audit.db left beside it."""
    retired = database_path.resolve().parent / "audit.db"
    if retired.is_file() and retired != database_path.resolve():
        logger.warning(
            "Retired audit file %s is still present. Run `import-legacy-audit %s`, then delete it.",
            retired,
            retired,
        )


def seed_database() -> None:
    with write_intent(), SessionLocal() as session:
        seed_defaults(session)
        if get_settings().app_env != "production":
            accounts.ensure_admin(session, initial_password="admin")
        session.commit()
    logger.info("Default roles, permissions, lookups, settings and the default team are seeded.")
    if get_settings().app_env != "production":
        logger.info("Development Admin is ready: username=admin password=admin.")


def database_setup_needed() -> str | None:
    settings = get_settings()
    if not settings.database_path.resolve().exists():
        return "The configured database does not exist."
    configured_engine = build_engine(database_url())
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


def server_bind_settings() -> int:
    settings = get_settings()
    print(json.dumps({"host": settings.app_host, "port": settings.app_port}))
    return 0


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
    patterns = ("daily-tracker_*.db", "daily-tracker-audit_*.db")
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
    """Audit file written beside backups made before audit history moved into the database."""
    name = backup_path.name.replace("daily-tracker_", "daily-tracker-audit_", 1)
    return backup_path.with_name(name.rsplit(".", 1)[0] + ".db")


def create_backup(label: str = "") -> Path:
    """Back up the application database, which holds all audit history."""
    settings = get_settings()
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(ZoneInfo(settings.display_timezone)).strftime("%Y%m%d_%H%M%S")
    suffix = f"_{label}" if label else ""
    destination = settings.backup_dir / f"daily-tracker_{timestamp}{suffix}.db"
    if destination.exists():
        raise FileExistsError("A backup with this timestamp already exists; retry in a second.")
    try:
        _snapshot(engine, destination)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    prune_backups(settings.backup_dir, settings.backup_retention_days)
    return destination


def verify_backup(path: Path) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"Backup not found: {path}")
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
    companion = _audit_companion_path(path)
    if companion.is_file():
        import_legacy_audit(database, companion)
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


def _exit_code(code: int) -> None:
    if code != 0:
        raise typer.Exit(code=code)


@cli_app.command("init-db")
def cmd_init_db() -> None:
    """Create or upgrade the configured operational database and seed defaults."""
    initialize_database()
    seed_database()


@cli_app.command("check-db")
def cmd_check_db() -> None:
    """Check database readiness without writing."""
    reason = database_setup_needed()
    if reason:
        logger.info("%s", reason)
        console.print(f"[yellow]{reason}[/yellow]")
        raise typer.Exit(code=2)
    logger.info("Database is ready.")
    console.print("[green]Database is ready.[/green]")


@cli_app.command("server-bind")
def cmd_server_bind() -> None:
    """Print the configured app host and port as JSON."""
    _exit_code(server_bind_settings())


@cli_app.command("seed")
def cmd_seed() -> None:
    """Idempotently create roles, permissions, lookups, settings and the team."""
    seed_database()


@cli_app.command("create-admin")
def cmd_create_admin() -> None:
    """Create the admin account and print a one-time temporary password."""
    _exit_code(create_admin())


@cli_app.command("reset-admin-password")
def cmd_reset_admin_password() -> None:
    """Print a new one-time temporary password for admin."""
    _exit_code(reset_admin_password())


@cli_app.command("seed-dev-admin")
def cmd_seed_dev_admin() -> None:
    """Development only: pre-register admin/admin for first setup."""
    _exit_code(seed_dev_admin())


@cli_app.command("create-user")
def cmd_create_user(
    email: Annotated[str, typer.Option("--email", help="User email address.")],
    name: Annotated[str, typer.Option("--name", help="User display name.")],
    role: Annotated[
        str, typer.Option("--role", help="Account role: engineer, lead, or manager.")
    ] = "engineer",
) -> None:
    """Create an active account and print a one-time temporary password."""
    if role not in {"engineer", "lead", "manager"}:
        raise typer.BadParameter("Role must be engineer, lead, or manager.", param_hint="--role")
    _exit_code(create_user(email, name, role))


@cli_app.command("unlock-user")
def cmd_unlock_user(
    account: Annotated[str, typer.Argument(help="Account email or admin username.")],
) -> None:
    """Unlock an account (email or admin)."""
    _exit_code(unlock_user(account))


@cli_app.command("prune-activity")
def cmd_prune_activity(
    days: Annotated[
        int | None,
        typer.Option("--days", help="Archive and remove activity older than N days."),
    ] = None,
) -> None:
    """Archive and remove request activity older than the given days."""
    retention_days = days if days is not None else get_settings().activity_retention_days
    _exit_code(prune_activity_log(retention_days))


@cli_app.command("remove-sample-data")
def cmd_remove_sample_data(
    yes: Annotated[bool, typer.Option("--yes", help="Confirm the removal.")] = False,
) -> None:
    """Development only: remove the seeded sample users and data."""
    if not yes:
        console.print("[red]Refusing to remove sample data without --yes.[/red]")
        raise typer.Exit(code=2)
    _exit_code(remove_samples())


@cli_app.command("seed-dev-data")
def cmd_seed_dev_data() -> None:
    """Development only: create the test account and realistic data."""
    _exit_code(seed_dev())


@cli_app.command("seed-demo")
def cmd_seed_demo() -> None:
    """Development only: seed 5 demo users, 12 projects, and 2 months of daily activity."""
    _require_development("seed-demo")
    with write_intent(), SessionLocal() as session:
        seed_defaults(session)
        summary = demo_seed.seed_demo_data(session)
        session.commit()
    console.print(
        f"[green]Demo data ready:[/green] {summary['projects']} projects, "
        f"5 users (password: [bold]{summary['password']}[/bold])."
    )
    for account in summary["users"]:
        console.print(f"  - {account}")


@cli_app.command("backup")
def cmd_backup() -> None:
    """Create a backup of the application database (it includes all audit history)."""
    print(create_backup())


@cli_app.command("import-legacy-audit")
def cmd_import_legacy_audit(
    file: Annotated[Path, typer.Argument(help="Retired audit.db or a legacy audit backup file.")],
) -> None:
    """Merge audit history from a retired audit file into the application database."""
    if not file.is_file():
        console.print(f"[red]Audit file not found: {file}[/red]")
        raise typer.Exit(code=2)
    count = import_legacy_audit(get_settings().database_path, file)
    console.print(f"[green]Imported {count} audit record(s) from {file}.[/green]")


@cli_app.command("restore")
def cmd_restore(
    file: Annotated[Path, typer.Argument(help="Backup file to restore.")],
    yes: Annotated[bool, typer.Option("--yes", help="Confirm the restore.")] = False,
) -> None:
    """Restore a backup (stop the application first)."""
    if not yes:
        console.print("[red]Refusing to restore without --yes. Stop the application first.[/red]")
        raise typer.Exit(code=2)
    safety = restore_backup(file)
    suffix = f" Previous database saved to {safety}." if safety else ""
    console.print(f"[green]Restored {file}.{suffix}[/green]")


@cli_app.command("reset-dev")
def cmd_reset_dev(
    yes: Annotated[bool, typer.Option("--yes", help="Confirm the reset.")] = False,
) -> None:
    """Delete and recreate the development database with default data."""
    if not yes:
        console.print("[red]Refusing to reset without --yes.[/red]")
        raise typer.Exit(code=2)
    reset_development_database()
    console.print(
        "[green]Development database recreated. "
        "Run seed-dev-admin, then sign in as admin/admin.[/green]"
    )


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=get_settings().log_level.upper(), format="%(levelname)s %(message)s")
    try:
        result = cli_app(args=argv, standalone_mode=False)
    except click.exceptions.Exit as exc:
        return int(exc.exit_code)
    except click.ClickException as exc:
        exc.show()
        return int(exc.exit_code)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1
    return int(result) if isinstance(result, int) else 0


if __name__ == "__main__":
    sys.exit(main())

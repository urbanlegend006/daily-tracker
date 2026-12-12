"""Coverage for app.cli commands, backups, restores and database readiness branches."""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import click
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import cli
from app.auth import passwords
from app.config import Settings
from app.database import build_engine, write_intent
from app.domain.errors import DomainError
from app.models import AuditEvent, RequestLog, Team, User
from app.services.seed import seed_defaults, seed_samples


@dataclass
class CliEnv:
    settings: Settings
    engine: Any
    sessions: sessionmaker[Session]
    data: Path
    paths: Path


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CliEnv:
    paths = tmp_path / "workspace"
    data = paths / "data.db"
    data.parent.mkdir(parents=True, exist_ok=True)
    cli.initialize_database(data)
    engine = build_engine(f"sqlite:///{data.as_posix()}")
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = Settings(
        _env_file=None,
        app_env="development",
        database_path=data,
        backup_dir=paths / "backups",
        archive_dir=paths / "archive",
        backup_retention_days=30,
    )
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "engine", engine)
    monkeypatch.setattr(cli, "SessionLocal", sessions)

    with write_intent(), sessions() as session:
        seed_defaults(session)
        session.commit()

    env = CliEnv(settings, engine, sessions, data, paths)
    try:
        yield env
    finally:
        engine.dispose()


def _run(*args: str) -> int:
    return cli.main(list(args))


def test_database_url_and_alembic_config_use_temp_path(cli_env: CliEnv) -> None:
    url = cli.database_url(cli_env.data)
    assert url.startswith("sqlite:///")
    assert "data.db" in url
    config = cli.alembic_config(cli_env.data)
    assert config.attributes["explicit_url"] is True
    assert config.attributes["configure_logger"] is False


def test_init_db_seed_and_server_bind_commands(cli_env: CliEnv, capsys) -> None:
    assert _run("init-db") == 0
    assert _run("seed") == 0
    assert _run("server-bind") == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload == {
        "host": cli_env.settings.app_host,
        "port": cli_env.settings.app_port,
    }
    with cli_env.sessions() as session:
        assert session.scalar(select(User.id).where(User.username == "admin")) is not None


def test_check_db_branches(cli_env: CliEnv, tmp_path: Path, monkeypatch, capsys) -> None:
    assert _run("check-db") == 0
    assert "Database is ready" in capsys.readouterr().out

    cli_env.settings.database_path = tmp_path / "missing.db"
    assert _run("check-db") == 2
    assert "does not exist" in capsys.readouterr().out
    assert not cli_env.settings.database_path.exists()

    cli_env.settings.database_path = cli_env.data
    with sqlite3.connect(cli_env.data) as connection:
        connection.execute("DROP TABLE alembic_version")
    assert _run("check-db") == 2
    assert "needs migrations" in capsys.readouterr().out


def test_database_setup_needed_reports_each_incomplete_state(
    cli_env: CliEnv, tmp_path: Path
) -> None:
    assert cli.database_setup_needed() is None

    missing = tmp_path / "still-missing.db"
    cli_env.settings.database_path = missing
    assert "does not exist" in (cli.database_setup_needed() or "")

    mismatched = tmp_path / "mismatched.db"
    cli.initialize_database(mismatched)
    cli_env.settings.database_path = mismatched
    with sqlite3.connect(mismatched) as connection:
        connection.execute("UPDATE alembic_version SET version_num = 'out-of-date'")
    assert "needs migrations" in (cli.database_setup_needed() or "")

    no_defaults = tmp_path / "no-defaults.db"
    cli.initialize_database(no_defaults)
    with sqlite3.connect(no_defaults) as connection:
        connection.execute("DROP TABLE app_settings")
    cli_env.settings.database_path = no_defaults
    assert "needs default data" in (cli.database_setup_needed() or "")

    old_catalog = tmp_path / "old-catalog.db"
    cli.initialize_database(old_catalog)
    with sqlite3.connect(old_catalog) as connection:
        connection.execute("DROP TABLE app_settings")
        connection.execute(
            "CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT, description TEXT, "
            "updated_at TEXT NOT NULL DEFAULT '2026-01-01', updated_by_id INTEGER)"
        )
        connection.execute(
            "INSERT INTO app_settings (key, value) VALUES ('_permission_catalog_version', '1')"
        )
    cli_env.settings.database_path = old_catalog
    assert "needs default data" in (cli.database_setup_needed() or "")


def test_create_admin_reset_and_unlock(cli_env: CliEnv, capsys) -> None:
    assert cli.reset_admin_password() == 2
    assert "no admin account" in capsys.readouterr().out

    assert _run("create-admin") == 0
    assert "Temporary password for admin" in capsys.readouterr().out
    assert _run("create-admin") == 0
    assert "already exists" in capsys.readouterr().out

    assert _run("reset-admin-password") == 0
    assert "Temporary password for admin" in capsys.readouterr().out

    assert cli.unlock_user("nobody@pfizer.com") == 2
    assert "No account found" in capsys.readouterr().out
    assert _run("unlock-user", "admin") == 0
    assert "can sign in again" in capsys.readouterr().out


def test_create_user_success_and_domain_error(cli_env: CliEnv, capsys) -> None:
    assert cli.create_user("person@pfizer.com", "Person", "engineer") == 2
    assert "Run create-admin first" in capsys.readouterr().out

    assert cli.create_admin() == 0
    capsys.readouterr()
    assert cli.create_user("person@pfizer.com", "Person", "engineer") == 0
    assert "Temporary password for person@pfizer.com" in capsys.readouterr().out
    assert cli.create_user("person@pfizer.com", "Person", "engineer") == 2
    assert "already uses this email" in capsys.readouterr().out
    assert cli.create_user("other@pfizer.com", "Other", "admin") == 2
    assert "Admin role" in capsys.readouterr().out


def test_create_user_command_role_guard(cli_env: CliEnv, capsys) -> None:
    assert _run("create-admin") == 0
    capsys.readouterr()
    assert (
        _run(
            "create-user",
            "--email",
            "bad-role@pfizer.com",
            "--name",
            "Bad",
            "--role",
            "admin",
        )
        == 2
    )
    assert "Role must be engineer, lead, or manager" in capsys.readouterr().err
    assert (
        _run("create-user", "--email", "ok@pfizer.com", "--name", "Ok", "--role", "engineer") == 0
    )


def test_seed_dev_admin_guards_and_command(cli_env: CliEnv, capsys) -> None:
    assert _run("seed-dev-admin") == 0
    output = capsys.readouterr().out
    assert "username=admin password=admin" in output
    assert _run("seed-dev-admin") == 0
    assert "already exists" in capsys.readouterr().out

    cli_env.settings.app_env = "production"
    with pytest.raises(RuntimeError, match="only allowed when APP_ENV=development"):
        cli.seed_dev_admin()


def test_sample_removal_guards_and_empty_removal(cli_env: CliEnv, capsys) -> None:
    assert _run("remove-sample-data") == 2
    assert "Refusing" in capsys.readouterr().out
    assert _run("remove-sample-data", "--yes") == 0
    assert "No seeded sample data was found" in capsys.readouterr().out

    cli_env.settings.app_env = "production"
    with pytest.raises(RuntimeError, match="only allowed when APP_ENV=development"):
        cli.remove_samples()


def test_sample_removal_removes_seeded_samples(cli_env: CliEnv, capsys) -> None:
    with write_intent(), cli_env.sessions() as session:
        seed_samples(
            session,
            password_hash=passwords.hash_password("Sample-Password-1"),
            include_acceptance=True,
        )
        session.commit()
    assert _run("remove-sample-data", "--yes") == 0
    output = capsys.readouterr().out
    assert "Removed sample users" in output
    assert "Backup created first" in output
    with cli_env.sessions() as session:
        assert session.scalar(select(User.id).where(User.username == "john")) is None


def test_seed_dev_data_and_reset_dev_guards(cli_env: CliEnv, capsys) -> None:
    assert _run("seed-dev-data") == 0
    assert "Development data is ready" in capsys.readouterr().out
    assert _run("seed-dev-data") == 0

    assert _run("reset-dev") == 2
    assert "Refusing" in capsys.readouterr().out
    assert _run("reset-dev", "--yes") == 0
    assert "Development database recreated" in capsys.readouterr().out
    with cli_env.sessions() as session:
        assert session.scalar(select(User.id).where(User.username == "admin")) is not None

    cli_env.settings.app_env = "production"
    with pytest.raises(RuntimeError, match="only allowed when APP_ENV=development"):
        cli.reset_development_database()


def test_seed_dev_data_production_guard(cli_env: CliEnv) -> None:
    cli_env.settings.app_env = "production"
    with pytest.raises(RuntimeError, match="only allowed when APP_ENV=development"):
        cli.seed_dev()


def test_prune_activity_log_and_command(cli_env: CliEnv, capsys) -> None:
    assert _run("prune-activity", "--days", "30") == 0
    assert "Archived and removed 0" in capsys.readouterr().out

    with write_intent(), cli_env.sessions() as session:
        session.add(
            RequestLog(
                occurred_at=datetime.now(UTC) - timedelta(days=60),
                request_id="old-request",
                method="GET",
                path="/old",
                status_code=200,
                duration_ms=1,
            )
        )
        session.commit()
    assert cli.prune_activity_log(30) == 0
    assert "Archived and removed 1" in capsys.readouterr().out
    with pytest.raises(ValueError, match="at least 2 days"):
        cli.prune_activity_log(1)


def test_prune_backups_removes_only_old_matching_files(cli_env: CliEnv) -> None:
    backup_dir = cli_env.paths / "retention"
    backup_dir.mkdir()
    old_ops = backup_dir / "daily-tracker_old.db"
    old_audit = backup_dir / "daily-tracker-audit_old.db"
    fresh = backup_dir / "daily-tracker_fresh.db"
    other = backup_dir / "other.db"
    for path in (old_ops, old_audit, fresh, other):
        path.write_bytes(b"")
    old = (datetime.now() - timedelta(days=10)).timestamp()
    os.utime(old_ops, (old, old))
    os.utime(old_audit, (old, old))

    assert cli.prune_backups(backup_dir, 5) == 2
    assert not old_ops.exists()
    assert not old_audit.exists()
    assert fresh.exists()
    assert other.exists()


def test_backup_verify_and_companion_path(cli_env: CliEnv) -> None:
    backup = cli.create_backup("coverage")
    assert backup.is_file()
    cli.verify_backup(backup)
    companion = cli._audit_companion_path(backup)
    assert companion.name.startswith("daily-tracker-audit_")
    assert not companion.exists()

    missing = cli_env.paths / "missing.db"
    with pytest.raises(FileNotFoundError):
        cli.verify_backup(missing)

    bogus = cli_env.paths / "bogus.db"
    sqlite3.connect(bogus).close()
    with pytest.raises(ValueError, match="integrity check|not a Daily Tracker"):
        cli.verify_backup(bogus)


def test_backup_command_prints_path(cli_env: CliEnv, capsys) -> None:
    assert _run("backup") == 0
    printed = Path(capsys.readouterr().out.strip())
    assert printed.is_file()
    assert printed.parent == cli_env.settings.backup_dir


def test_restore_backup_and_restore_command(cli_env: CliEnv, capsys) -> None:
    backup = cli.create_backup("before-change")
    with write_intent(), cli_env.sessions() as session:
        session.add(Team(code="TEMP", name="After backup"))
        session.commit()
    assert _run("restore", str(cli_env.paths / "missing.db")) == 2
    assert "Refusing to restore" in capsys.readouterr().out

    safety = cli.restore_backup(backup)
    assert safety is not None and safety.is_file()
    with cli_env.sessions() as session:
        assert session.scalar(select(Team.id).where(Team.code == "TEMP")) is None
    for previous in cli_env.settings.backup_dir.glob("*pre-restore*"):
        previous.unlink()
    assert _run("restore", str(backup), "--yes") == 0
    assert "Restored" in capsys.readouterr().out


def test_merge_id_floors_raises_to_highest_previous_id(tmp_path: Path) -> None:
    destination = tmp_path / "destination.db"
    source = tmp_path / "source.db"
    for path in (destination, source):
        with sqlite3.connect(path) as connection:
            connection.execute(
                "CREATE TABLE id_floors (table_name TEXT PRIMARY KEY, last_id INTEGER NOT NULL)"
            )
            connection.execute("CREATE TABLE widgets (id INTEGER PRIMARY KEY)")
    with sqlite3.connect(destination) as connection:
        connection.execute("INSERT INTO id_floors VALUES ('widgets', 3)")
    with sqlite3.connect(source) as connection:
        connection.execute("INSERT INTO id_floors VALUES ('widgets', 5)")
        connection.execute("INSERT INTO widgets (id) VALUES (9), (11)")

    cli._merge_id_floors(destination, source)
    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT last_id FROM id_floors").fetchone() == (11,)


def test_main_help_unknown_command_and_check_exit(cli_env: CliEnv, capsys) -> None:
    assert cli.main(["--help"]) == 0
    assert cli.main(["no-such-command"]) == 2
    assert "No such command" in capsys.readouterr().err
    cli_env.settings.database_path = cli_env.paths / "not-created.db"
    assert cli.main(["check-db"]) == 2


def test_initialize_database_stamps_complete_schema_without_version(
    cli_env: CliEnv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "unmarked.db"
    cli.initialize_database(path)
    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM alembic_version")
    cli_env.settings.database_path = path
    cli_env.engine.dispose()
    replacement = build_engine(f"sqlite:///{path.as_posix()}")
    monkeypatch.setattr(cli, "engine", replacement)
    try:
        cli.initialize_database()
    finally:
        replacement.dispose()
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT count(*) FROM alembic_version").fetchone()[0] == 1


def test_remove_samples_and_seed_dev_handle_domain_errors(
    cli_env: CliEnv, monkeypatch, capsys
) -> None:
    def fail(*_args, **_kwargs):
        raise DomainError("sample_blocked", "Blocked by coverage")

    monkeypatch.setattr(cli.dev_data, "remove_sample_data", fail)
    assert cli.remove_samples() == 2
    assert "Blocked by coverage" in capsys.readouterr().out

    monkeypatch.setattr(cli.dev_data, "seed_dev_data", fail)
    assert cli.seed_dev() == 2
    assert "Blocked by coverage" in capsys.readouterr().out


def test_backup_errors_and_verification(cli_env: CliEnv, monkeypatch, tmp_path) -> None:
    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        @property
        def connection(self):
            return self

        @property
        def driver_connection(self):
            return object()

    class FakeEngine:
        def connect(self):
            return FakeConnection()

    with pytest.raises(TypeError):
        cli._snapshot(FakeEngine(), tmp_path / "not-sqlite.db")

    def fail_snapshot(*_args):
        raise RuntimeError("snapshot failed")

    monkeypatch.setattr(cli, "_snapshot", fail_snapshot)
    with pytest.raises(RuntimeError):
        cli.create_backup("coverage-failure")
    assert not list(cli_env.settings.backup_dir.glob("*coverage-failure*"))

    bad = tmp_path / "bad-backup.db"
    bad.write_text("not a sqlite database", encoding="utf-8")
    with pytest.raises(sqlite3.DatabaseError):
        cli.verify_backup(bad)


def test_merge_audit_history_detects_conflict(tmp_path) -> None:
    destination = tmp_path / "destination.db"
    source = tmp_path / "source.db"
    for path, action in ((destination, "create"), (source, "update")):
        with sqlite3.connect(path) as connection:
            connection.execute(
                "CREATE TABLE audit_events (event_uid TEXT PRIMARY KEY, action TEXT)"
            )
            connection.execute("INSERT INTO audit_events VALUES ('uid-1', ?)", (action,))
    with pytest.raises(ValueError, match="Conflicting audit record"):
        cli._merge_audit_history(destination, source)


def test_exit_code_and_main_exception_branches(cli_env: CliEnv, monkeypatch) -> None:
    with pytest.raises(click.exceptions.Exit):
        cli._exit_code(2)

    def exit_app(*args, **kwargs):
        raise click.exceptions.Exit(3)

    monkeypatch.setattr(cli, "cli_app", exit_app)
    assert cli.main([]) == 3

    def system_exit_app(*args, **kwargs):
        raise SystemExit(4)

    monkeypatch.setattr(cli, "cli_app", system_exit_app)
    assert cli.main([]) == 4

    def system_exit_text(*args, **kwargs):
        raise SystemExit("text")

    monkeypatch.setattr(cli, "cli_app", system_exit_text)
    assert cli.main([]) == 1


def test_warn_retired_audit_file_flags_a_leftover_audit_db(tmp_path: Path, caplog) -> None:
    database = tmp_path / "data.db"
    cli.warn_retired_audit_file(database)
    assert "Retired audit file" not in caplog.text

    (tmp_path / "audit.db").write_bytes(b"")
    cli.warn_retired_audit_file(database)
    assert "Retired audit file" in caplog.text
    assert "import-legacy-audit" in caplog.text


def test_warn_retired_audit_file_ignores_the_database_itself(tmp_path: Path, caplog) -> None:
    database = tmp_path / "audit.db"
    database.write_bytes(b"")
    cli.warn_retired_audit_file(database)
    assert "Retired audit file" not in caplog.text


def test_import_legacy_audit_command_merges_and_checks_file(
    cli_env: CliEnv, tmp_path: Path, capsys
) -> None:
    assert _run("import-legacy-audit", str(tmp_path / "missing-audit.db")) == 2
    assert "Audit file not found" in capsys.readouterr().out

    legacy = tmp_path / "legacy-audit.db"
    with sqlite3.connect(legacy) as connection:
        connection.execute(
            "CREATE TABLE audit_events (id INTEGER PRIMARY KEY, event_uid TEXT, occurred_at TEXT, "
            "actor_user_id INTEGER, actor_name TEXT, actor_role TEXT, entity_type TEXT, "
            "entity_id INTEGER, action TEXT, changed_fields TEXT, previous_values TEXT, "
            "new_values TEXT, reason TEXT, correlation_id TEXT, client_ip TEXT, user_agent TEXT, "
            "authenticated_windows_principal TEXT, legacy_id INTEGER)"
        )
        connection.execute(
            "INSERT INTO audit_events "
            "(event_uid, occurred_at, entity_type, action, correlation_id) "
            "VALUES ('cli-uid', '2026-06-01T10:00:00', 'project', 'create', 'corr')"
        )
    assert _run("import-legacy-audit", str(legacy)) == 0
    assert "Imported 1 audit record" in capsys.readouterr().out
    assert _run("import-legacy-audit", str(legacy)) == 0
    assert "Imported 0 audit record" in capsys.readouterr().out


def test_restore_merges_the_companion_audit_file_of_an_old_backup(cli_env: CliEnv) -> None:
    backup = cli.create_backup("with-companion")
    companion = cli._audit_companion_path(backup)
    with sqlite3.connect(companion) as connection:
        connection.execute(
            "CREATE TABLE audit_events (id INTEGER PRIMARY KEY, event_uid TEXT, occurred_at TEXT, "
            "entity_type TEXT, action TEXT, correlation_id TEXT)"
        )
        connection.execute(
            "INSERT INTO audit_events "
            "(event_uid, occurred_at, entity_type, action, correlation_id) "
            "VALUES ('companion-uid', '2026-06-03T10:00:00', 'project', 'create', 'corr-companion')"
        )
    cli.restore_backup(backup)
    with cli_env.sessions() as session:
        assert (
            session.scalar(select(AuditEvent.id).where(AuditEvent.event_uid == "companion-uid"))
            is not None
        )


def test_create_backup_rejects_duplicate_timestamp(cli_env: CliEnv, monkeypatch) -> None:
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(cli, "datetime", FixedDatetime)
    first = cli.create_backup("duplicate")
    assert first.is_file()
    with pytest.raises(FileExistsError):
        cli.create_backup("duplicate")


def test_verify_backup_rejects_integrity_failure(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    backup = tmp_path / "integrity.db"
    backup.write_bytes(b"x")

    class FakeConnection:
        def execute(self, *_args, **_kwargs):
            return SimpleNamespace(fetchone=lambda: ("corrupt",))

        def close(self):
            pass

    monkeypatch.setattr(cli.sqlite3, "connect", lambda *_args, **_kwargs: FakeConnection())
    with pytest.raises(ValueError, match="integrity check"):
        cli.verify_backup(backup)


def test_merge_audit_history_skips_identical_records(tmp_path) -> None:
    destination = tmp_path / "destination.db"
    source = tmp_path / "source.db"
    for path in (destination, source):
        with sqlite3.connect(path) as connection:
            connection.execute(
                "CREATE TABLE audit_events (event_uid TEXT PRIMARY KEY, action TEXT)"
            )
            connection.execute("INSERT INTO audit_events VALUES ('uid-1', 'create')")
            connection.execute("CREATE TABLE request_logs (event_uid TEXT PRIMARY KEY, path TEXT)")
    cli._merge_audit_history(destination, source)

import json
import re
import sqlite3
from contextlib import closing
from datetime import date
from html import unescape
from pathlib import Path

import pytest
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from app.audit_store import AuditEvent, AuditStore, RequestLog, import_archive
from app.cli import initialize_database, main
from app.config import get_settings
from app.database import Base, build_engine, foreign_keys_enabled
from app.models import (
    ActivityRetention,
    AppSetting,
    AuditLog,
    DailyEntry,
    Role,
    Team,
    TestMetricEntry,
    User,
)
from app.services.audit import record
from tests.conftest import Env
from tests.integration.test_entry_workflow import created_entry, entry_form, lookup


def test_migrations_create_complete_schema_on_clean_database(tmp_path: Path) -> None:
    path = tmp_path / "fresh.db"
    initialize_database(path)
    engine = build_engine(f"sqlite:///{path.as_posix()}")
    try:
        assert foreign_keys_enabled(engine)
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            for required in (
                "users",
                "roles",
                "permissions",
                "user_roles",
                "teams",
                "user_team_assignments",
                "projects",
                "project_assignments",
                "project_phases",
                "project_milestones",
                "project_deliverables",
                "project_progress_configurations",
                "project_progress_snapshots",
                "project_health_history",
                "daily_entries",
                "project_work_entries",
                "activity_types",
                "testing_categories",
                "test_metric_entries",
                "failure_follow_ups",
                "risks",
                "blockers",
                "dependencies",
                "action_items",
                "review_comments",
                "app_settings",
                "audit_logs",
            ):
                assert required in tables, required
            diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
            diff = [
                item
                for item in diff
                if not (
                    item[0] == "add_index" and item[1].name == "uq_daily_user_date_active_mysql"
                )
            ]
            assert diff == [], diff
            assert connection.execute(text("SELECT count(*) FROM activity_types")).scalar() == 24
    finally:
        engine.dispose()


def test_database_readiness_checks_configured_path_without_creating_it(
    env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    path = tmp_path / "custom database.db"
    monkeypatch.setattr(settings, "database_url", None)
    monkeypatch.setattr(settings, "database_path", path)
    assert main(["check-db"]) == 2

    assert not path.exists()
    initialize_database(path)
    assert main(["check-db"]) == 2

    monkeypatch.setattr(settings, "database_path", env.path)
    assert main(["check-db"]) == 0
    with env.engine.begin() as connection:
        connection.execute(
            text("UPDATE app_settings SET value = '2' WHERE key = '_permission_catalog_version'")
        )
    assert main(["check-db"]) == 2
    with env.engine.begin() as connection:
        connection.execute(
            text("UPDATE app_settings SET value = '4' WHERE key = '_permission_catalog_version'")
        )
    with env.engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = 'ca466367c5de'"))
    assert main(["check-db"]) == 2


def test_standalone_audit_store_is_append_only_with_retention(tmp_path: Path) -> None:
    from datetime import timedelta

    from app.utils.timeutil import utc_now

    store = AuditStore(tmp_path / "audit-only.db")
    try:
        occurred_at = utc_now() - timedelta(days=31)
        with store.session() as session:
            session.add(
                AuditEvent(
                    occurred_at=utc_now(),
                    entity_type="test",
                    action="create",
                    correlation_id="append-only-audit-test",
                )
            )
            session.add(
                RequestLog(
                    occurred_at=occurred_at,
                    request_id="append-only-request-test",
                    method="GET",
                    path="/audit-test",
                    status_code=200,
                    duration_ms=1,
                )
            )
            session.commit()

        with pytest.raises(IntegrityError), store.session() as session:
            session.execute(text("UPDATE audit_events SET action = 'changed'"))
            session.commit()

        with pytest.raises(IntegrityError), store.session() as session:
            session.execute(text("DELETE FROM request_logs"))
            session.commit()

        with store.session() as session:
            session.add(ActivityRetention(id=1, cutoff=utc_now() - timedelta(days=30)))
            session.commit()
            session.execute(text("DELETE FROM request_logs"))
            session.commit()
            assert session.scalar(select(RequestLog.id)) is None
    finally:
        store.dispose()


def test_audit_events_and_requests_go_to_the_application_database(env: Env) -> None:
    env.login("john")
    env.client.get("/projects?status=active")
    with env.session() as session:
        sign_in = session.scalar(select(AuditEvent).where(AuditEvent.action == "sign_in"))
        assert sign_in is not None and sign_in.actor_name == "John"
        assert sign_in.actor_role == "Automation Engineer"
        logs = session.scalars(select(RequestLog).order_by(RequestLog.id)).all()
        project_log = next(log for log in logs if log.path == "/projects")
        assert project_log.query_string == "status=active"
        assert project_log.actor_name == "John" and project_log.status_code == 200
        assert not any(log.path.startswith("/static/") for log in logs)
        assert session.scalar(select(func.count()).select_from(AuditLog)) == 0
        actor = session.scalar(select(User).where(User.username == "john"))
        record(session, None, actor=actor, entity_type="user", entity_id=1, action="probe")
        session.rollback()
        record(session, None, actor=actor, entity_type="user", entity_id=1, action="kept")
        session.commit()
    with env.session() as session:
        actions = set(session.scalars(select(AuditEvent.action)).all())
        assert "kept" in actions and "probe" not in actions
    with env.engine.begin() as connection, pytest.raises(Exception, match="append-only"):
        connection.execute(text("DELETE FROM audit_events"))


def test_audit_insert_failure_rolls_back_and_retry_saves_once(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    works = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["documentation"],
            "title": "Retry work",
            "hours": "8",
        }
    ]
    data = {
        "csrf_token": env.token(),
        "form_token": env.form_token("/entries"),
        **entry_form("2026-11-19", works),
    }
    with env.engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TRIGGER reject_audit BEFORE INSERT ON audit_events "
                "BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"
            )
        )
    response = env.client.post("/entries", data=data, headers={"accept": "text/html"})
    assert response.status_code == 503
    assert "not saved" in response.text and "Yes, try again" in response.text
    assert created_entry(env, "john", date(2026, 11, 19)) is None
    values = {
        unescape(name): unescape(value)
        for name, value in re.findall(
            r'<input type="hidden" name="([^"]*)" value="([^"]*)">', response.text
        )
    }
    with env.engine.begin() as connection:
        connection.execute(text("DROP TRIGGER reject_audit"))
    retry = env.client.post("/entries", data=values, follow_redirects=False)
    assert retry.status_code == 303
    repeated = env.client.post("/entries", data=values, follow_redirects=False)
    assert repeated.status_code == 303 and repeated.headers["location"] == "/entries"
    entry = created_entry(env, "john", date(2026, 11, 19))
    assert entry is not None
    with env.session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(DailyEntry)
                .where(DailyEntry.work_date == date(2026, 11, 19))
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.entity_type == "daily_entry",
                    AuditEvent.entity_id == entry.id,
                    AuditEvent.action == "create",
                )
            )
            == 1
        )


def test_nested_audit_rollback_keeps_only_committed_events(env: Env) -> None:
    with env.session() as session:
        nested = session.begin_nested()
        record(session, None, actor=None, entity_type="test", entity_id=1, action="discarded")
        session.flush()
        nested.rollback()
        record(session, None, actor=None, entity_type="test", entity_id=1, action="kept")
        session.commit()
    with env.session() as session:
        actions = set(
            session.scalars(select(AuditEvent.action).where(AuditEvent.entity_type == "test"))
        )
    assert actions == {"kept"}


def test_outer_rollback_discards_released_savepoint_audit(env: Env) -> None:
    with env.session() as session:
        with session.begin_nested():
            record(session, None, actor=None, entity_type="test", entity_id=1, action="nested")
            session.flush()
        session.rollback()
    with env.session() as session:
        assert session.scalar(select(AuditEvent.id).where(AuditEvent.entity_type == "test")) is None


def test_request_log_failure_does_not_undo_saved_change(env: Env) -> None:
    with env.engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TRIGGER reject_request BEFORE INSERT ON request_logs "
                "BEGIN SELECT RAISE(ABORT, 'activity unavailable'); END"
            )
        )
    response = env.sign_in("john.sample@pfizer.com")
    assert response.status_code == 303
    assert response.headers["X-Activity-Log-Error"] == "1"
    with env.session() as session:
        assert session.scalar(select(AuditEvent.id).where(AuditEvent.action == "sign_in"))


def test_ids_are_not_reused_after_rows_are_deleted(env: Env) -> None:
    with env.session() as session:
        first = Team(code="T1", name="First")
        session.add(first)
        session.commit()
        first_id = first.id
    with env.engine.begin() as connection:
        connection.execute(text("DELETE FROM teams WHERE id = :id"), {"id": first_id})
    with env.session() as session:
        second = Team(code="T2", name="Second")
        session.add(second)
        session.commit()
        assert second.id > first_id


def test_separate_audit_archive_is_imported_once(env: Env, tmp_path: Path) -> None:
    env.login("john")
    archive = tmp_path / "old-audit.db"
    with closing(sqlite3.connect(env.path)) as source, source:
        source.execute("ATTACH DATABASE ? AS archive", (str(archive),))
        for table in ("audit_events", "request_logs"):
            columns = [
                row[1]
                for row in source.execute(f"PRAGMA table_info({table})")
                if row[1] != "event_uid"
            ]
            names = ", ".join(f'"{name}"' for name in columns)
            source.execute(f"CREATE TABLE archive.{table} AS SELECT {names} FROM main.{table}")
    target = tmp_path / "new-data.db"
    initialize_database(target)
    first = import_archive(target, archive)
    assert first > 0
    assert import_archive(target, archive) == 0
    with closing(sqlite3.connect(archive)) as source, closing(sqlite3.connect(target)) as target_db:
        for table in ("audit_events", "request_logs"):
            assert (
                source.execute(f"SELECT count(*) FROM {table}").fetchone()
                == target_db.execute(f"SELECT count(*) FROM {table}").fetchone()
            )


def test_legacy_audit_rows_are_copied_once(env: Env, tmp_path: Path) -> None:
    with env.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO audit_logs (occurred_at, actor_user_id, entity_type, entity_id, "
                "action, correlation_id) VALUES ('2026-01-02 03:04:05', "
                "(SELECT id FROM users WHERE username = 'john'), 'project', 7, 'create', 'legacy')"
            )
        )
    assert import_archive(env.path, tmp_path / "missing-audit.db") == 1
    assert import_archive(env.path, tmp_path / "missing-audit.db") == 0
    with env.audit.session() as audit:
        event = audit.scalar(select(AuditEvent).where(AuditEvent.correlation_id == "legacy"))
        assert event is not None and event.actor_name == "John" and event.legacy_id is not None
    with env.session() as session:
        assert session.scalar(select(func.count()).select_from(AuditLog)) == 1


def test_database_constraints_are_enforced(env: Env) -> None:
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry))
        assert entry is not None
        duplicate = DailyEntry(
            user_id=entry.user_id,
            team_id=entry.team_id,
            work_date=entry.work_date,
            job_function="x",
        )
        session.add(duplicate)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
        metric = session.scalar(select(TestMetricEntry))
        assert metric is not None
        metric.passed = metric.executed + 1
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
        orphan = DailyEntry(
            user_id=99999, team_id=entry.team_id, work_date=date(2026, 1, 2), job_function="x"
        )
        session.add(orphan)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
        entry.leave_min = entry.standard_capacity_min + 60
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_failed_write_rolls_back_whole_transaction(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    works = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["documentation"],
            "title": "ok",
            "hours": "2",
        },
        {"project_id": 999, "activity_type_id": ids["documentation"], "title": "bad", "hours": "2"},
    ]
    assert env.post("/entries", entry_form("2026-11-19", works)).status_code == 422
    with env.sessions() as session:
        assert (
            session.scalar(select(DailyEntry).where(DailyEntry.work_date == date(2026, 11, 19)))
            is None
        )


def test_backup_and_restore_round_trip(tmp_path: Path, template_db: Path) -> None:
    import os
    import shutil
    import subprocess
    import sys

    from app import cli

    database = tmp_path / "live.db"
    shutil.copy(template_db, database)
    environment = {
        **os.environ,
        "DATABASE_URL": "",
        "DATABASE_MIGRATION_URL": "",
        "DATABASE_PATH": str(database),
        "BACKUP_DIR": str(tmp_path / "backups"),
        "AUDIT_DATABASE_PATH": str(tmp_path / "audit.db"),
        "APP_ENV": "development",
    }

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "app.cli", *args],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
            cwd=Path(__file__).resolve().parents[2],
        )

    backup = run("backup")
    assert backup.returncode == 0, backup.stderr
    backup_file = Path(backup.stdout.strip().splitlines()[-1])
    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with Session(engine) as session:
            team = Team(code="LOST", name="Created after the backup")
            session.add(team)
            session.commit()
            removed_team_id = team.id
    finally:
        engine.dispose()
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE users SET display_name = 'Changed' WHERE username = 'john'")
        connection.execute(
            "INSERT INTO audit_events "
            "(event_uid, occurred_at, entity_type, action, correlation_id)"
            " VALUES ('after-backup', '2026-01-01', 'test', 'create', 'after-backup')"
        )
    assert run("restore", str(backup_file)).returncode == 2  # requires --yes
    restored = run("restore", str(backup_file), "--yes")
    assert restored.returncode == 0, restored.stderr
    with closing(sqlite3.connect(database)) as connection:
        name = connection.execute("SELECT display_name FROM users WHERE username = 'john'")
        assert name.fetchone()[0] == "John"
        assert (
            connection.execute(
                "SELECT count(*) FROM audit_events WHERE event_uid = 'after-backup'"
            ).fetchone()[0]
            == 1
        )
    backups = [p.name for p in (tmp_path / "backups").iterdir()]
    assert any("pre-restore" in name for name in backups)
    engine = build_engine(f"sqlite:///{database.as_posix()}")
    try:
        with Session(engine) as session:
            team = Team(code="AFTER", name="Created after restore")
            session.add(team)
            session.commit()
            assert team.id > removed_team_id
    finally:
        engine.dispose()
    bogus = tmp_path / "bogus.db"
    sqlite3.connect(bogus).close()
    with pytest.raises(ValueError):
        cli.verify_backup(bogus)


def test_restore_merge_rejects_conflicting_audit_records(tmp_path: Path, template_db: Path) -> None:
    import shutil

    from app.cli import _merge_audit_history

    original, previous = tmp_path / "restore.db", tmp_path / "previous.db"
    shutil.copy(template_db, original)
    shutil.copy(template_db, previous)
    for path, action in ((original, "create"), (previous, "update")):
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute(
                "INSERT INTO audit_events "
                "(event_uid, occurred_at, entity_type, action, correlation_id) "
                "VALUES ('same-id', '2026-01-01', 'test', ?, 'reference')",
                (action,),
            )
    with pytest.raises(ValueError, match="Conflicting audit record"):
        _merge_audit_history(original, previous)
    with closing(sqlite3.connect(original)) as connection:
        assert connection.execute(
            "SELECT action FROM audit_events WHERE event_uid = 'same-id'"
        ).fetchone() == ("create",)


def test_json_api_end_to_end(env: Env) -> None:
    assert env.client.get("/api/v1/projects").status_code == 401
    assert env.client.get("/api/v1/projects").json()["error"]["code"] == "sign_in_required"
    env.login("john")
    token = env.token()
    headers = {"x-csrf-token": token}
    projects = env.client.get("/api/v1/projects?sort=-code").json()
    assert [p["code"] for p in projects["items"]] == ["P2", "P1"]
    entries = env.client.get("/api/v1/daily-entries?work_date=2026-11-16").json()
    entry = entries["items"][0]
    assert entry["capacity_utilization_pct"] == 100.0
    ui_rates = entry["works"][0]["metrics"][0]["rates"]
    assert ui_rates["pass_rate"] == 75.0 and ui_rates["failure_rate"] == 25.0
    ids = lookup(env)
    body = {
        "work_date": "2026-11-19",
        "job_function": "Engineer",
        "standard_capacity_hours": "8",
        "works": [
            {
                "project_id": ids["P1"],
                "activity_type_id": ids["documentation"],
                "title": "API work",
                "hours": "8",
            }
        ],
    }
    assert env.client.post("/api/v1/daily-entries", json=body).status_code == 403
    created = env.client.post("/api/v1/daily-entries?submit=true", json=body, headers=headers)
    assert created.status_code == 201, created.text
    assert created.headers["location"].startswith("/api/v1/daily-entries/")
    invalid = env.client.post(
        "/api/v1/daily-entries",
        json={**body, "work_date": "2026-11-18", "meeting_hours": "-1"},
        headers=headers,
    )
    error = invalid.json()["error"]
    assert invalid.status_code == 422 and error["code"] and error["request_id"]
    assert error["field"] == "meeting_hours"
    env.login("validation-lead")
    headers = {"x-csrf-token": env.token()}
    entry_id = created.json()["id"]
    stale = env.client.post(
        f"/api/v1/daily-entries/{entry_id}/transitions",
        json={"action": "review", "version": 0},
        headers=headers,
    )
    assert stale.status_code == 409
    reviewed = env.client.post(
        f"/api/v1/daily-entries/{entry_id}/transitions", json={"action": "review"}, headers=headers
    )
    assert reviewed.status_code == 200 and reviewed.json()["status"] == "reviewed"
    assert env.client.get("/api/v1/follow-ups?overdue=true").json()["total"] == 1
    assert env.client.get("/api/v1/raid/risks").json()["items"] == []
    assert env.client.get("/api/v1/dashboards/team?work_date=2026-11-16").status_code == 200
    csv_text = env.client.get("/api/v1/exports/test-metrics").text
    assert "pass_rate_pct" in csv_text
    openapi = env.client.get("/api/openapi.json").json()
    assert "/api/v1/daily-entries" in openapi["paths"]


def test_admin_user_role_and_settings_management(env: Env) -> None:
    env.login("admin1")
    created = env.post(
        "/admin/users",
        {"display_name": "Asha Rao", "email": "Asha.Rao@pfizer.com", "role_code": "lead"},
    )
    assert created.status_code == 200 and 'id="temporary-password"' in created.text
    wrong_domain = env.post(
        "/admin/users", {"display_name": "Eve", "email": "eve@example.com", "role_code": "engineer"}
    )
    assert wrong_domain.status_code == 422 and "Use your @pfizer.com email address." in (
        wrong_domain.text
    )
    with env.sessions() as session:
        asha = session.scalar(select(User).where(User.email == "asha.rao@pfizer.com"))
        assert asha is not None and [r.code for r in asha.roles] == ["lead"]
        assert asha.job_title == "Automation Lead" and asha.team_assignments
        assert asha.credential is not None and asha.credential.must_change_password
        engineer_role = session.scalar(select(Role).where(Role.code == "engineer"))
        assert engineer_role is not None
    saved = env.post(
        "/admin/settings",
        {
            "overtime_explanation_threshold_hours": "3",
            "productive_meeting": "on",
            "productive_support": "on",
        },
    )
    assert saved.status_code == 303
    with env.sessions() as session:
        setting = session.get(AppSetting, "overtime_explanation_threshold_hours")
        assert setting is not None and setting.value == 3.0
        log = session.scalar(select(AuditEvent).where(AuditEvent.action == "settings_change"))
        assert log is not None and log.actor_name == "Administrator 1"
    invalid = env.post("/admin/settings", {"health_amber_lag_pp": "30"})
    assert invalid.status_code == 422
    grants = env.post(f"/admin/roles/{engineer_role.id}", {"scope_entry.create": "own"})
    assert grants.status_code == 303
    reserved = env.post(f"/admin/roles/{engineer_role.id}", {"scope_admin.users": "all"})
    assert reserved.status_code == 422 and "reserved for the Admin role" in reserved.text
    lookup_add = env.post(
        "/admin/lookups/activity-types",
        {
            "code": "pair_testing",
            "label": "Pair testing",
            "sort_order": "50",
            "is_active": "on",
            "is_testing": "on",
        },
    )
    assert lookup_add.status_code == 303
    env.login("manager")
    denied = env.post("/admin/settings", {"max_future_days": "2"})
    assert denied.status_code == 403 and "Only the Admin" in denied.text


def test_audit_history_is_read_only_and_records_details(env: Env) -> None:
    env.login("manager")
    page = env.client.get("/audit?action=sign_in")
    assert page.status_code == 200 and "sign_in" in page.text
    assert env.client.post("/audit", data={}).status_code in {403, 405}
    env.login("validation-lead")
    with env.sessions() as session:
        entry_id = session.scalar(select(DailyEntry.id))
    env.post(
        f"/entries/{entry_id}/transition",
        {"action": "return", "reason": "Missing defect references."},
    )
    with env.audit.session() as audit:
        log = audit.scalar(select(AuditEvent).where(AuditEvent.action == "return"))
        assert log is not None and log.reason == "Missing defect references."
        assert log.previous_values == {"status": "submitted"}
        assert "csrf_token" not in json.dumps(log.new_values)

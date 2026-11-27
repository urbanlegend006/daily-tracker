import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.auth import accounts as legacy_accounts
from app.auth import passwords
from app.auth import service as accounts
from app.config import get_settings
from app.database import write_intent
from app.main import app
from app.models import (
    AuditEvent,
    DailyEntry,
    FailureFollowUp,
    LoginAttemptWindow,
    Project,
    RequestLog,
    Risk,
    User,
    UserCredential,
)
from app.services import dev_data
from app.services.retention import prune_activity
from app.utils.timeutil import utc_now
from tests.conftest import TEST_PASSWORD, Env, csrf
from tests.integration.test_entry_workflow import entry_form, lookup

NEW_PASSWORD = "Another-Long-Passphrase-9"


def _register(env: Env, **fields: str) -> object:
    token = csrf(env.client.get("/register").text)
    data = {
        "display_name": "Priya Shah",
        "email": "priya.shah@pfizer.com",
        "requested_role": "lead",
        "password": NEW_PASSWORD,
        "confirm_password": NEW_PASSWORD,
        "csrf_token": token,
        **fields,
    }
    return env.client.post("/register", data=data, follow_redirects=False)


def _user(env: Env, email: str) -> User:
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None
        session.expunge(user)
        return user


def _activate(env: Env, email: str, role: str = "engineer") -> None:
    env.login("admin1")
    user = _user(env, email)
    response = env.post(f"/admin/users/{user.id}/status", {"action": "activate", "role_code": role})
    assert response.status_code == 303, response.text
    env.logout()


def test_service_module_is_canonical_and_legacy_accounts_is_compatible() -> None:
    names = {
        "PASSWORD_MIN",
        "ADMIN_USERNAME",
        "authenticate",
        "register",
        "change_password",
        "ensure_admin",
        "unlock",
        "issue_temporary_password",
        "admin_usernames",
        "development_admin_was_seeded",
    }
    for name in names:
        assert getattr(legacy_accounts, name) is getattr(accounts, name), name


def test_registration_validates_input_and_creates_a_pending_account(env: Env) -> None:
    invalid = _register(
        env,
        display_name=" ",
        email="priya@example.com",
        requested_role="admin",
        password="short",
        confirm_password="different",
    )
    assert invalid.status_code == 422
    for message in (
        "Enter your full name.",
        "Use your @pfizer.com email address.",
        "The Admin role can&#39;t be requested.",
        "Use at least 12 characters for the password.",
        "The passwords don&#39;t match.",
    ):
        assert message in invalid.text, message
    assert 'aria-invalid="true"' in invalid.text

    assert _register(env, password="priya.shah@pfizer.com").status_code == 422
    created = _register(env, email="  Priya.Shah@PFIZER.com ")
    assert created.status_code == 303 and created.headers["location"] == "/login?reason=registered"
    assert (
        "The Admin must activate your account" in env.client.get(created.headers["location"]).text
    )
    user = _user(env, "priya.shah@pfizer.com")
    assert (user.account_status, user.is_active, user.requested_role) == ("pending", False, "lead")
    with env.sessions() as session:
        credential = session.scalar(select(UserCredential).where(UserCredential.user_id == user.id))
        stored = session.get(User, user.id)
        assert stored is not None and [role.code for role in stored.roles] == ["engineer"]
        assert credential is not None and credential.password_hash.startswith("$argon2id$")
        assert NEW_PASSWORD not in credential.password_hash
        event = session.scalar(select(AuditEvent).where(AuditEvent.action == "register"))
        assert event is not None and NEW_PASSWORD not in json.dumps(event.new_values)

    duplicate = _register(env, email="PRIYA.SHAH@pfizer.com")
    assert duplicate.status_code == 409 and "An account already uses this email" in duplicate.text


def test_sign_in_reports_each_failure_specifically(env: Env) -> None:
    unknown = env.sign_in("nobody@pfizer.com")
    assert unknown.status_code == 401 and "No account uses this email" in unknown.text
    domain = env.sign_in("john@example.com")
    assert domain.status_code == 422
    assert "Use your @pfizer.com email address." in domain.text
    blank = env.sign_in("", "")
    assert "Enter your @pfizer.com email address." in blank.text

    _register(env)
    pending = env.sign_in("priya.shah@pfizer.com", NEW_PASSWORD)
    assert pending.status_code == 403 and "waiting for Admin activation" in pending.text
    wrong = env.sign_in("john.sample@pfizer.com", "wrong-password-value")
    assert wrong.status_code == 401
    assert "Incorrect password. 9 attempts left" in wrong.text

    with env.engine.begin() as connection:
        connection.execute(
            text("UPDATE users SET account_status = 'rejected', is_active = 0 WHERE email = :e"),
            {"e": "priya.shah@pfizer.com"},
        )
    rejected = env.sign_in("priya.shah@pfizer.com", NEW_PASSWORD)
    assert "Your registration was rejected" in rejected.text
    with env.engine.begin() as connection:
        connection.execute(
            text("UPDATE users SET account_status = 'deactivated' WHERE email = :e"),
            {"e": "priya.shah@pfizer.com"},
        )
    assert "has been deactivated" in env.sign_in("priya.shah@pfizer.com", NEW_PASSWORD).text

    expired = env.client.post(
        "/login",
        data={"email": "john.sample@pfizer.com", "password": TEST_PASSWORD, "csrf_token": "x"},
    )
    assert expired.status_code == 403 and "The page expired. Reload and try again." in expired.text


def test_accounts_lock_after_ten_failures_until_unlocked(env: Env) -> None:
    for _ in range(9):
        assert env.sign_in("john.sample@pfizer.com", "wrong-password-value").status_code == 401
    locked = env.sign_in("john.sample@pfizer.com", "wrong-password-value")
    assert locked.status_code == 423 and "Account locked until" in locked.text
    still_locked = env.sign_in("john.sample@pfizer.com")
    assert still_locked.status_code == 423 and "ask the Admin to unlock it" in still_locked.text
    with env.sessions() as session:
        assert (
            session.scalar(
                select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "lockout")
            )
            == 1
        )
    env.login("admin1")
    john = env.user_id("john")
    assert env.post(f"/admin/users/{john}/unlock", {}).status_code == 303
    env.logout()
    env.login("john")


def test_ip_throttle_preserves_login_details_and_clears_after_success(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "login_ip_failure_limit", 2)
    monkeypatch.setattr(settings, "login_ip_window_minutes", 15)
    for _ in range(2):
        failed = env.sign_in("john.sample@pfizer.com", "incorrect-password-value")
        assert failed.status_code == 401 and "Incorrect password" in failed.text
    limited = env.sign_in("john.sample@pfizer.com", "incorrect-password-value")
    assert limited.status_code == 429
    assert "Too many failed sign-in attempts" in limited.text
    assert 1 <= int(limited.headers["retry-after"]) <= 900
    with env.sessions() as session:
        bucket = session.scalar(select(LoginAttemptWindow))
        assert bucket is not None and bucket.ip_hash != "127.0.0.1"

    retry_time = datetime.now(UTC) + timedelta(minutes=16)
    monkeypatch.setattr(accounts, "utc_now", lambda: retry_time)
    signed_in = env.sign_in("john.sample@pfizer.com", TEST_PASSWORD)
    assert signed_in.status_code == 303
    with env.sessions() as session:
        assert session.scalar(select(LoginAttemptWindow)) is None


def test_idle_session_expires_and_shows_notice(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.permissions.policy as policy

    now = datetime(2026, 11, 27, tzinfo=UTC)
    monkeypatch.setattr(accounts, "utc_now", lambda: now)
    monkeypatch.setattr(policy, "utc_now", lambda: now)
    env.login("john")
    monkeypatch.setattr(policy, "utc_now", lambda: now + timedelta(minutes=61))
    expired = env.client.get("/entries", follow_redirects=False)
    assert expired.status_code == 303 and "reason=expired" in expired.headers["location"]
    assert (
        "Your session expired. Sign in again." in env.client.get(expired.headers["location"]).text
    )

    monkeypatch.setattr(policy, "utc_now", lambda: now)
    monkeypatch.setattr(get_settings(), "session_idle_timeout_minutes", 900)
    env.login("john")
    monkeypatch.setattr(policy, "utc_now", lambda: now + timedelta(hours=12))
    absolute_expired = env.client.get("/entries", follow_redirects=False)
    assert absolute_expired.status_code == 303
    assert "reason=expired" in absolute_expired.headers["location"]


def test_admin_activates_and_manages_accounts_with_self_protection(env: Env) -> None:
    _register(env)
    priya = _user(env, "priya.shah@pfizer.com")
    env.login("admin1")
    listing = env.client.get("/admin/users?status=pending").text
    assert "Priya Shah" in listing and "Automation Lead" in listing
    activated = env.post(
        f"/admin/users/{priya.id}/status", {"action": "activate", "role_code": "lead"}
    )
    assert activated.status_code == 303
    priya = _user(env, "priya.shah@pfizer.com")
    assert priya.account_status == "active" and priya.job_title == "Automation Lead"
    admin1 = env.user_id("admin1")
    own = env.post(f"/admin/users/{admin1}/status", {"action": "deactivate"})
    assert own.status_code == 409 and "own account" in own.text
    escalate = env.post(
        f"/admin/users/{priya.id}/role", {"role_code": "admin", "version": str(priya.version)}
    )
    assert escalate.status_code == 422 and "The Admin role can&#39;t be assigned" in escalate.text
    created = env.post(
        "/admin/users", {"display_name": "Eve", "email": "eve@pfizer.com", "role_code": "admin"}
    )
    assert created.status_code == 422

    with TestClient(app, client=("127.0.0.1", 50001)) as other:
        token = csrf(other.get("/login").text)
        signed_in = other.post(
            "/login",
            data={"email": "priya.shah@pfizer.com", "password": NEW_PASSWORD, "csrf_token": token},
            follow_redirects=False,
        )
        assert signed_in.status_code == 303
        assert other.get("/projects/onboard").status_code == 200
        assert (
            env.post(f"/admin/users/{priya.id}/status", {"action": "deactivate"}).status_code == 303
        )
        ended = other.get("/", follow_redirects=False)
        assert ended.status_code == 303 and "reason=session_ended" in ended.headers["location"]
        page = other.get(ended.headers["location"]).text
        assert "You were signed out because your password was reset" in page
    actions = {
        event.action
        for event in env.session().scalars(
            select(AuditEvent).where(AuditEvent.entity_id == priya.id)
        )
    }
    assert {"register", "activate", "sign_in", "deactivate"} <= actions


def test_temporary_password_must_be_changed_at_next_sign_in(env: Env) -> None:
    env.login("admin1")
    john = env.user_id("john")
    issued = env.post(f"/admin/users/{john}/temporary-password", {})
    assert issued.status_code == 200
    match = re.search(r'<code id="temporary-password">([^<]+)</code>', issued.text)
    assert match is not None
    temporary = match.group(1)
    env.logout()

    signed_in = env.sign_in("john.sample@pfizer.com", temporary)
    assert signed_in.headers["location"] == "/account/password"
    assert env.client.get("/", follow_redirects=False).headers["location"] == "/account/password"
    api = env.client.get("/api/v1/projects")
    assert api.status_code == 403 and api.json()["error"]["code"] == "password_change_required"
    page = env.client.get("/account/password")
    assert "You must set a new password before continuing." in page.text

    def change(current: str, new: str, confirm: str | None = None) -> object:
        return env.client.post(
            "/account/password",
            data={
                "current_password": current,
                "password": new,
                "confirm_password": new if confirm is None else confirm,
                "csrf_token": csrf(env.client.get("/account/password").text),
            },
            follow_redirects=False,
        )

    assert "Your current password is incorrect." in change("wrong", NEW_PASSWORD).text
    assert "Use at least 12 characters" in change(temporary, "short").text
    assert "different from your current one" in change(temporary, temporary).text
    assert "The passwords don&#39;t match." in change(temporary, NEW_PASSWORD, "other").text
    changed = change(temporary, NEW_PASSWORD)
    assert changed.status_code == 303 and changed.headers["location"] == "/"
    assert env.client.get("/").status_code == 200
    env.logout()
    assert env.sign_in("john.sample@pfizer.com", temporary).status_code == 401
    assert env.sign_in("john.sample@pfizer.com", NEW_PASSWORD).headers["location"] == "/"


def test_admin_account_gets_a_one_time_password_and_production_bootstrap_mode(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    with env.sessions() as session:
        admin, password = accounts.ensure_admin(session)
        for old_admin in session.scalars(
            select(User).where(User.username.in_(("admin1", "admin2")))
        ):
            old_admin.roles = []
        session.commit()
        assert password and len(password) >= 16
        assert accounts.ensure_admin(session)[1] is None
        assert admin.credential is not None and admin.credential.must_change_password
        assert password not in admin.credential.password_hash
    assert env.sign_in("admin", password).headers["location"] == "/account/password"

    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "session_secret", "s" * 48)
    with TestClient(app):
        pass  # A one-time password is intentionally usable until it is changed.


def test_seed_dev_admin_is_guarded_idempotent_and_audited(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import cli

    monkeypatch.setattr(cli, "SessionLocal", env.sessions)
    with env.sessions() as session:
        _admin, random_password = accounts.ensure_admin(session)
        session.commit()
        assert random_password and random_password != "admin"
    assert cli.seed_dev_admin() == 0
    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None and admin.credential is not None
        assert admin.credential.must_change_password
        assert passwords.verify_password(admin.credential.password_hash, "admin")
        original_hash = admin.credential.password_hash
        assert (
            session.scalar(
                select(AuditEvent.id).where(AuditEvent.action == "development_admin_seeded")
            )
            is not None
        )
    assert cli.seed_dev_admin() == 0
    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None and admin.credential is not None
        assert admin.credential.password_hash == original_hash
    monkeypatch.setattr(get_settings(), "app_env", "production")
    with pytest.raises(RuntimeError, match="only allowed when APP_ENV=development"):
        cli.seed_dev_admin()


def test_production_rejects_a_development_admin_marker(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import cli

    monkeypatch.setattr(cli, "SessionLocal", env.sessions)
    with env.sessions() as session:
        _admin, random_password = accounts.ensure_admin(session)
        session.commit()
        assert random_password and random_password != "admin"
    assert cli.seed_dev_admin() == 0
    with env.sessions() as session:
        for old_admin in session.scalars(
            select(User).where(User.username.in_(("admin1", "admin2")))
        ):
            old_admin.roles = []
        session.commit()
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "session_secret", "s" * 48)
    with pytest.raises(RuntimeError, match="development Admin bootstrap"), TestClient(app):
        pass


def test_sign_out_and_expired_sessions_explain_what_happened(env: Env) -> None:
    env.login("john")
    signed_out = env.client.post(
        "/logout", data={"csrf_token": env.token()}, follow_redirects=False
    )
    assert signed_out.headers["location"] == "/login?reason=signed_out"
    assert "You have signed out." in env.client.get(signed_out.headers["location"]).text
    assert (
        env.client.get("/entries", follow_redirects=False)
        .headers["location"]
        .startswith("/login?next=%2Fentries")
    )
    env.login("john")
    env.client.cookies.delete("dt_session")
    expired = env.client.get("/entries", follow_redirects=False).headers["location"]
    assert "reason=expired" in expired
    assert "Your session expired. Sign in again." in env.client.get(expired).text
    unauthenticated = env.client.get("/api/v1/projects")
    assert unauthenticated.status_code == 401


def test_form_tokens_are_required_for_create_forms(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    works = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["documentation"],
            "title": "x",
            "hours": "8",
        }
    ]
    missing = env.post("/entries", {**entry_form("2026-11-19", works), "form_token": ""})
    assert missing.status_code == 409 and "This form expired" in missing.text
    with env.sessions() as session:
        assert (
            session.scalar(select(DailyEntry.id).where(DailyEntry.work_date == date(2026, 11, 19)))
            is None
        )
    assert env.post("/entries", entry_form("2026-11-19", works)).status_code == 303


def test_api_idempotency_key_prevents_repeating_a_completed_request(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    headers = {"x-csrf-token": env.token(), "idempotency-key": "entry-2026-11-19"}
    body = {
        "work_date": "2026-11-19",
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "works": [
            {
                "project_id": ids["P1"],
                "activity_type_id": ids["documentation"],
                "title": "API",
                "hours": "8",
            }
        ],
    }
    assert env.client.post("/api/v1/daily-entries", json=body, headers=headers).status_code == 201
    again = env.client.post("/api/v1/daily-entries", json=body, headers=headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_processed"
    with env.sessions() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(DailyEntry)
                .where(DailyEntry.work_date == date(2026, 11, 19))
            )
            == 1
        )


def test_database_failure_on_save_reports_nothing_was_saved(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    from app.routes import entries as entry_routes

    def busy(*_: object, **__: object) -> None:
        raise OperationalError("INSERT", {}, sqlite3.OperationalError("database is locked"))

    monkeypatch.setattr(entry_routes, "save_entry", busy)
    ids = lookup(env)
    env.login("john")
    works = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["documentation"],
            "title": "x",
            "hours": "8",
        }
    ]
    response = env.post(
        "/entries", entry_form("2026-11-19", works), headers={"accept": "text/html"}
    )
    assert response.status_code == 503
    assert "not saved because the database was busy" in response.text
    assert "Yes, try again" in response.text and 'name="works_json"' in response.text


def test_write_requests_take_the_write_lock_up_front(env: Env) -> None:
    from sqlalchemy import event

    statements: list[str] = []

    def capture(*args: object) -> None:
        statements.append(str(args[2]))

    event.listen(env.engine, "before_cursor_execute", capture)
    try:
        with env.sessions() as session:
            session.execute(select(User.id)).all()
            session.rollback()
        with write_intent(), env.sessions() as session:
            session.execute(select(User.id)).all()
            session.rollback()
    finally:
        event.remove(env.engine, "before_cursor_execute", capture)
    begins = [statement for statement in statements if statement.startswith("BEGIN")]
    assert begins == ["BEGIN", "BEGIN IMMEDIATE"]


def test_activity_log_is_archived_after_the_retention_period(env: Env, tmp_path: Path) -> None:
    old = utc_now() - timedelta(days=45)
    with env.sessions() as session:
        for index in range(3):
            session.add(
                RequestLog(
                    occurred_at=old + timedelta(minutes=index),
                    request_id=f"old-{index}",
                    method="GET",
                    path="/old",
                    status_code=200,
                    duration_ms=1,
                )
            )
        session.add(
            RequestLog(
                request_id="recent", method="GET", path="/new", status_code=200, duration_ms=1
            )
        )
        session.commit()
    count, archive = prune_activity(env.engine, 30, tmp_path / "archive")
    assert count == 3 and archive is not None
    lines = archive.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["request_id"] for line in lines] == ["old-0", "old-1", "old-2"]
    with env.sessions() as session:
        remaining = session.scalars(select(RequestLog.request_id)).all()
        assert "recent" in remaining and not any(r.startswith("old-") for r in remaining)
    with env.engine.begin() as connection, pytest.raises(Exception, match="append-only"):
        connection.execute(text("DELETE FROM request_logs WHERE request_id = 'recent'"))
    with env.engine.begin() as connection, pytest.raises(Exception, match="only move forward"):
        connection.execute(text("UPDATE activity_retention SET cutoff = '2000-01-01 00:00:00'"))
    assert prune_activity(env.engine, 30, tmp_path / "archive") == (0, None)


def test_sample_data_removal_and_development_data(env: Env) -> None:
    with env.sessions() as session:
        audit_before = session.scalar(select(func.count()).select_from(AuditEvent))
        report = dev_data.remove_sample_data(session)
        session.commit()
        assert len(report.users) == 6 and report.projects == ["P1", "P2"]
        assert session.scalar(select(func.count()).select_from(User)) == 0
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == audit_before
        created = dev_data.seed_dev_data(session, today=date(2026, 11, 26))
        session.commit()
        assert set(created) == {"admin", dev_data.TEST_USER_EMAIL}
        user = session.scalar(select(User).where(User.email == dev_data.TEST_USER_EMAIL))
        assert user is not None and user.job_title == "Automation Engineer"
        statuses = session.scalars(
            select(DailyEntry.status)
            .where(DailyEntry.user_id == user.id)
            .order_by(DailyEntry.work_date)
        ).all()
        assert statuses == ["submitted"] * 4 + ["draft"]
        assert session.scalar(select(func.count()).select_from(Project)) == 2
        assert session.scalar(select(func.count()).select_from(FailureFollowUp)) == 1
        assert session.scalar(select(func.count()).select_from(Risk)) == 1
        assert dev_data.seed_dev_data(session, today=date(2026, 11, 26)) == {}
        session.commit()
        assert session.scalar(select(func.count()).select_from(DailyEntry)) == 5

"""Extra route coverage for authentication and administration pages."""

from datetime import date

from sqlalchemy import select

from app.models import (
    ActivityType,
    AuditEvent,
    NonWorkingDay,
    PasswordResetRequest,
    Role,
    RoleRequest,
    User,
)
from tests.conftest import TEST_PASSWORD, Env, csrf

NEW_PASSWORD = "Another-Long-Passphrase-9"


def _user(env: Env, username: str) -> User:
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == username))
        assert user is not None
        session.expunge(user)
        return user


def _forgot(env: Env, identifier: str) -> object:
    token = csrf(env.client.get("/forgot-password").text)
    return env.client.post(
        "/forgot-password",
        data={"identifier": identifier, "csrf_token": token},
        follow_redirects=False,
    )


def test_auth_pages_redirect_csrf_and_open_redirect_protection(env: Env) -> None:
    assert env.client.get("/login").status_code == 200
    assert env.client.get("/register").status_code == 200
    assert env.client.get("/forgot-password").status_code == 200
    assert env.client.get("/identity", follow_redirects=False).headers["location"] == "/login"

    expired = env.sign_in("john.sample@pfizer.com", TEST_PASSWORD)
    assert expired.status_code == 303
    assert env.client.get("/login", follow_redirects=False).headers["location"] == "/"
    assert env.client.get("/register", follow_redirects=False).headers["location"] == "/"
    assert env.client.get("/forgot-password", follow_redirects=False).headers["location"] == "/"

    token = env.token()
    invalid = env.client.post(
        "/register", data={"csrf_token": "wrong", "email": "x@pfizer.com"}, follow_redirects=False
    )
    assert invalid.status_code == 403 and "page expired" in invalid.text.lower()
    assert (
        env.client.post(
            "/forgot-password", data={"csrf_token": "wrong"}, follow_redirects=False
        ).status_code
        == 403
    )

    env.logout()
    token = csrf(env.client.get("/login").text)
    unsafe = env.client.post(
        "/login",
        data={
            "email": "john.sample@pfizer.com",
            "password": TEST_PASSWORD,
            "next": "//evil.example/steal",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert unsafe.status_code == 303 and unsafe.headers["location"] == "/"
    env.logout()
    token = csrf(env.client.get("/login").text)
    safe = env.client.post(
        "/login",
        data={
            "email": "john.sample@pfizer.com",
            "password": TEST_PASSWORD,
            "next": "/entries?status=draft",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert safe.status_code == 303 and safe.headers["location"] == "/entries?status=draft"

    env.logout()
    anonymous = env.client.post("/logout", data={"csrf_token": "wrong"}, follow_redirects=False)
    assert anonymous.status_code == 303
    assert anonymous.headers["location"] == "/login?reason=signed_out"
    assert env.client.get("/logout").status_code in {404, 405}


def test_change_password_branches(env: Env) -> None:
    env.login("john")
    page = env.client.get("/account/password")
    assert page.status_code == 200
    expired = env.client.post(
        "/account/password",
        data={
            "current_password": TEST_PASSWORD,
            "password": NEW_PASSWORD,
            "confirm_password": NEW_PASSWORD,
            "csrf_token": "wrong",
        },
        follow_redirects=False,
    )
    assert expired.status_code == 403 and "page expired" in expired.text.lower()
    wrong = env.client.post(
        "/account/password",
        data={
            "current_password": "not-the-password",
            "password": NEW_PASSWORD,
            "confirm_password": NEW_PASSWORD,
            "csrf_token": csrf(page.text),
        },
        follow_redirects=False,
    )
    assert wrong.status_code == 401 and "current password is incorrect" in wrong.text


def test_forgot_password_and_admin_reset_request_lifecycle(env: Env) -> None:
    empty = _forgot(env, "   ")
    assert empty.status_code == 422 and "Enter your email or username" in empty.text
    assert _forgot(env, "nobody@pfizer.com").status_code == 200
    created = _forgot(env, "john.sample@pfizer.com")
    assert created.status_code == 200
    with env.sessions() as session:
        request = session.scalar(
            select(PasswordResetRequest).where(PasswordResetRequest.status == "pending")
        )
        assert request is not None and request.user_id == env.user_id("john")
        request_id = request.id
    # A second request while one is pending must not create a duplicate.
    _forgot(env, "john.sample@pfizer.com")
    with env.sessions() as session:
        assert (
            session.scalar(
                select(PasswordResetRequest).where(
                    PasswordResetRequest.user_id == env.user_id("john"),
                    PasswordResetRequest.status == "pending",
                )
            )
            is not None
        )

    env.login("admin1")
    listing = env.client.get("/admin/users")
    assert listing.status_code == 200 and "John" in listing.text
    approved = env.post(f"/admin/password-resets/{request_id}/approve", {})
    assert approved.status_code == 200 and 'id="temporary-password"' in approved.text
    with env.sessions() as session:
        assert session.get(PasswordResetRequest, request_id).status == "approved"
    again = env.post(f"/admin/password-resets/{request_id}/approve", {})
    assert again.status_code == 303
    assert env.post("/admin/password-resets/999999/approve", {}).status_code == 404
    assert env.post("/admin/password-resets/999999/reject", {}).status_code == 404

    env.logout()
    _forgot(env, "john.sample@pfizer.com")
    with env.sessions() as session:
        second = session.scalar(
            select(PasswordResetRequest).where(PasswordResetRequest.status == "pending")
        )
        assert second is not None
        second_id = second.id
    env.login("admin1")
    rejected = env.post(f"/admin/password-resets/{second_id}/reject", {})
    assert rejected.status_code == 303
    with env.sessions() as session:
        assert session.get(PasswordResetRequest, second_id).status == "rejected"
    env.post(f"/admin/password-resets/{second_id}/reject", {})

    own = env.post(f"/admin/users/{env.user_id('admin1')}/temporary-password", {})
    assert own.status_code == 409 and "Use Change password" in own.text


def test_admin_user_status_role_and_lookup_failures(env: Env) -> None:
    env.login("admin1")
    john = _user(env, "john")
    invalid_action = env.post(f"/admin/users/{john.id}/status", {"action": "bogus"})
    assert invalid_action.status_code == 422 and "valid account action" in invalid_action.text
    deactivated = env.post(f"/admin/users/{john.id}/status", {"action": "deactivate"})
    assert deactivated.status_code == 303
    assert env.post(f"/admin/users/{john.id}/status", {"action": "deactivate"}).status_code == 409
    assert env.post(f"/admin/users/{john.id}/status", {"action": "reactivate"}).status_code == 303

    bad_role = env.post(
        f"/admin/users/{john.id}/role",
        {"role_code": "not_a_role", "version": str(_user(env, "john").version)},
    )
    assert bad_role.status_code == 422 and "valid non-Admin role" in bad_role.text
    self_role = env.post(f"/admin/users/{env.user_id('admin1')}/role", {"role_code": "lead"})
    assert self_role.status_code == 409 and "own role" in self_role.text
    admin2 = _user(env, "admin2")
    fixed = env.post(
        f"/admin/users/{admin2.id}/role",
        {"role_code": "lead", "version": str(admin2.version)},
    )
    assert fixed.status_code == 409 and "Admin account" in fixed.text
    assert env.post(f"/admin/users/{john.id}/unlock", {}).status_code == 303

    assert env.client.get("/admin/lookups", follow_redirects=False).status_code == 303
    assert env.client.get("/admin/lookups/not-a-table").status_code == 404
    assert env.post("/admin/lookups/not-a-table", {}).status_code == 404
    duplicate = env.post(
        "/admin/lookups/activity-types",
        {"code": "documentation", "label": "Duplicate", "sort_order": "1"},
    )
    assert duplicate.status_code == 409 and "already exists" in duplicate.text
    with env.sessions() as session:
        activity = session.scalar(select(ActivityType).where(ActivityType.code == "documentation"))
        assert activity is not None
        activity_id = activity.id
    immutable = env.post(
        f"/admin/lookups/activity-types/{activity_id}",
        {
            "code": activity.code,
            "label": activity.label,
            "sort_order": "1",
            "version": str(activity.version),
        },
    )
    assert immutable.status_code == 303
    invalid = env.post(
        "/admin/lookups/testing-categories",
        {"code": "bad code", "label": ""},
    )
    assert invalid.status_code == 422


def test_admin_role_requests_and_role_grants(env: Env) -> None:
    env.login("manager")
    missing = env.post("/roles/request", {"name": "No Grants"})
    assert missing.status_code == 422 and "at least one permission" in missing.text
    bad_code = env.post(
        "/roles/request",
        {"name": "Bad Code", "code": "1bad", "scope_project.view": "all"},
    )
    assert bad_code.status_code == 422
    created = env.post(
        "/roles/request",
        {
            "name": "Coverage Reviewer",
            "code": "coverage_reviewer",
            "description": "Coverage route test",
            "scope_project.view": "all",
        },
    )
    assert created.status_code == 303
    with env.sessions() as session:
        request = session.scalar(select(RoleRequest).where(RoleRequest.code == "coverage_reviewer"))
        assert request is not None
        request_id = request.id
    env.login("admin1")
    assert env.post("/admin/role-requests/999999/approve", {}).status_code == 404
    assert env.post("/admin/role-requests/999999/reject", {}).status_code == 404
    rejected = env.post(f"/admin/role-requests/{request_id}/reject", {"review_notes": "Not needed"})
    assert rejected.status_code == 303
    with env.sessions() as session:
        assert session.get(RoleRequest, request_id).status == "rejected"
    assert env.post(f"/admin/role-requests/{request_id}/approve", {}).status_code == 303
    assert env.post("/admin/roles/999999", {}).status_code == 404
    with env.sessions() as session:
        admin_role = session.scalar(select(Role).where(Role.code == "admin"))
        engineer_role = session.scalar(select(Role).where(Role.code == "engineer"))
        assert admin_role is not None and engineer_role is not None
        admin_role_id, engineer_role_id = admin_role.id, engineer_role.id
    assert env.post(f"/admin/roles/{admin_role_id}", {"scope_entry.view": "all"}).status_code == 409
    reserved = env.post(f"/admin/roles/{engineer_role_id}", {"scope_admin.users": "all"})
    assert reserved.status_code == 422 and "reserved for the Admin role" in reserved.text


def test_admin_settings_calendar_backups_capacity_and_audit_branches(
    env: Env, tmp_path, monkeypatch
) -> None:
    env.login("admin1")
    assert env.client.get("/admin/settings").status_code == 200
    assert env.post("/admin/settings", {}).status_code == 303
    bad_value = env.post("/admin/settings", {"standard_workday_hours": "99"})
    assert bad_value.status_code == 422 and "at most 24" in bad_value.text
    bad_list = env.post("/admin/settings", {"working_weekdays": "0,9"})
    assert bad_list.status_code == 422
    saved = env.post("/admin/settings", {"working_weekdays": "0,1,2", "productive_admin": "on"})
    assert saved.status_code == 303
    with env.sessions() as session:
        assert (
            session.scalar(select(AuditEvent.id).where(AuditEvent.action == "settings_change"))
            is not None
        )

    assert env.client.get("/admin/calendar").status_code == 200
    assert env.post("/admin/calendar", {"label": "Missing date"}).status_code == 422
    assert env.post("/admin/calendar", {"work_date": "2026-12-24"}).status_code == 422
    too_long = env.post("/admin/calendar", {"work_date": "2026-12-24", "label": "x" * 121})
    assert too_long.status_code == 422
    assert (
        env.post(
            "/admin/calendar", {"work_date": "2026-12-24", "label": "Coverage holiday"}
        ).status_code
        == 303
    )
    assert (
        env.post("/admin/calendar", {"work_date": "2026-12-24", "label": "Duplicate"}).status_code
        == 422
    )
    with env.sessions() as session:
        day = session.scalar(
            select(NonWorkingDay).where(NonWorkingDay.work_date == date(2026, 12, 24))
        )
        assert day is not None
        day_id = day.id
    assert env.post(f"/admin/calendar/{day_id}/delete", {}).status_code == 303
    assert env.post("/admin/calendar/999999/delete", {}).status_code == 404

    (tmp_path / "backups").mkdir()
    monkeypatch.setattr("app.routes.admin.get_settings", lambda: _BackupSettings(tmp_path))

    def _fake_backup():
        destination = tmp_path / "backups" / "coverage.db"
        destination.write_bytes(b"sqlite")
        return destination

    monkeypatch.setattr("app.cli.create_backup", _fake_backup)
    assert env.client.get("/admin/backups").status_code == 200
    created = env.post("/admin/backups", {})
    assert created.status_code == 303
    assert (tmp_path / "backups" / "coverage.db").exists()

    assert env.client.get("/capacity").status_code == 200
    john = env.user_id("john")
    assert env.post(f"/capacity/{john}", {"standard_daily_hours": "abc"}).status_code == 422
    assert env.post(f"/capacity/{john}", {"standard_daily_hours": "25"}).status_code == 422
    assert env.post(f"/capacity/{john}", {"standard_daily_hours": "7.5"}).status_code == 303
    assert env.post(f"/capacity/{john}", {"standard_daily_hours": ""}).status_code == 303
    assert env.post("/capacity/999999", {"standard_daily_hours": "8"}).status_code == 403

    for url in (
        "/audit",
        "/audit?tab=requests&path=/projects&status=200&page=abc",
        "/audit?entity_type=user&entity_id=1&action=sign_in",
        "/audit?actor_id=1",
    ):
        assert env.client.get(url).status_code == 200, url
    reverse = env.client.get("/audit?start_date=2026-12-31&end_date=2026-01-01")
    assert reverse.status_code == 200 and "start date must be on or before" in reverse.text

    env.login("john")
    assert env.client.get("/capacity").status_code == 403


class _BackupSettings:
    def __init__(self, root):
        self.backup_dir = str(root / "backups")

    def __getattr__(self, name):
        from app.config import get_settings

        return getattr(get_settings(), name)


def test_admin_index_and_password_change_required_gate(env: Env) -> None:
    env.login("admin1")
    assert env.client.get("/admin").status_code == 200
    env.logout()
    env.login("john")
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == "john"))
        assert user is not None and user.credential is not None
        user.credential.must_change_password = True
        session.commit()
    redirected = env.client.get("/entries", follow_redirects=False)
    assert redirected.status_code == 303 and redirected.headers["location"] == "/account/password"


def test_change_password_account_locked_clears_session(env: Env, monkeypatch) -> None:
    from app.domain.errors import DomainError
    from app.routes import auth as auth_routes

    def locked(*_args, **_kwargs):
        raise DomainError("account_locked", "Account locked.", status_code=423)

    monkeypatch.setattr(auth_routes.accounts, "change_password", locked)
    env.login("john")
    page = env.client.get("/account/password")
    response = env.client.post(
        "/account/password",
        data={
            "current_password": TEST_PASSWORD,
            "password": NEW_PASSWORD,
            "confirm_password": NEW_PASSWORD,
            "csrf_token": csrf(page.text),
        },
        follow_redirects=False,
    )
    assert response.status_code == 423
    assert "Sign in" in response.text

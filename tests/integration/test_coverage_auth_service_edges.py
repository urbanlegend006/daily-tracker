from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.auth import service as accounts
from app.domain.errors import DomainError
from app.models import LoginAttemptWindow, User
from tests.conftest import TEST_PASSWORD, Env


def test_email_and_password_problem_branches() -> None:
    assert accounts.email_problem("").startswith("Enter your @")
    problems = accounts.password_problems("x" * 129, "x" * 129, email=None, current="different")
    assert any(problem.field == "password" for problem in problems)


def test_locked_message_without_deadline() -> None:
    class Credential:
        locked_until = None

    assert "Ask the Admin" in accounts._locked_message(Credential())


def test_record_ip_failure_resets_old_window(env: Env) -> None:
    from starlette.requests import Request

    request = Request(
        {
            "type": "http",
            "headers": [],
            "client": ("10.0.0.1", 1),
        }
    )
    with env.sessions() as session:
        key = accounts._client_ip_hash(request)
        session.add(
            LoginAttemptWindow(
                ip_hash=key,
                window_started_at=datetime.now(UTC) - timedelta(hours=1),
                failed_attempts=50,
            )
        )
        session.commit()
        accounts.record_ip_failure(session, request)
        session.commit()
        window = session.get(LoginAttemptWindow, key)
        assert window is not None and window.failed_attempts == 1


def test_authenticate_error_branches(env: Env) -> None:
    with env.sessions() as session:
        with pytest.raises(DomainError) as missing_password:
            accounts.authenticate(session, None, "john.sample@pfizer.com", "")
        assert missing_password.value.code == "password_required"

        with pytest.raises(DomainError) as admin_missing:
            accounts.authenticate(session, None, "admin", "x")
        assert admin_missing.value.code == "admin_not_initialized"

        with pytest.raises(DomainError) as unknown:
            accounts.authenticate(session, None, "unknown", "x")
        assert unknown.value.code == "email_domain"

        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        john.credential.locked_until = datetime.now(UTC) - timedelta(minutes=1)
        john.credential.failed_attempts = 3
        session.commit()
        authenticated = accounts.authenticate(
            session, None, "john.sample@pfizer.com", TEST_PASSWORD
        )
        assert authenticated.id == john.id
        assert john.credential.locked_until is None


def test_authenticate_inactive_and_rehash_branches(env: Env, monkeypatch) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        john.is_active = False
        session.commit()
        with pytest.raises(DomainError) as inactive:
            accounts.authenticate(session, None, "john.sample@pfizer.com", TEST_PASSWORD)
        assert inactive.value.code == "account_deactivated"

        john.is_active = True
        session.commit()
        monkeypatch.setattr(accounts.passwords, "needs_rehash", lambda _hash: True)
        accounts.authenticate(session, None, "john.sample@pfizer.com", TEST_PASSWORD)
        session.commit()


def test_registration_role_and_username_branches(env: Env) -> None:
    with env.sessions() as session:
        assert accounts.unique_username(session, "john.sample@pfizer.com").startswith("john")
        with pytest.raises(DomainError) as missing_role:
            accounts.role_by_code(session, "missing-role")
        assert missing_role.value.code == "setup_incomplete"


def test_change_password_and_unlock_branches(env: Env) -> None:
    with env.sessions() as session:
        user = User(
            username="no-credential",
            display_name="No Credential",
            account_status="active",
            is_active=True,
            version=1,
        )
        session.add(user)
        session.commit()
        with pytest.raises(DomainError) as no_credential:
            accounts.change_password(
                session,
                None,
                user,
                current="x",
                password="New-Password-123",
                confirm="New-Password-123",
            )
        assert no_credential.value.code == "no_credential"
        accounts.unlock(session, None, None, user)

        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        john.credential.failed_attempts = 10
        session.commit()
        with pytest.raises(DomainError) as locked:
            accounts.change_password(
                session,
                None,
                john,
                current="wrong",
                password="New-Password-123",
                confirm="New-Password-123",
            )
        assert locked.value.code == "account_locked"


def test_ensure_admin_existing_credential_branches(env: Env) -> None:
    with env.sessions() as session:
        admin, password = accounts.ensure_admin(session, initial_password="admin")
        assert password == "admin"
        session.commit()
        admin.credential.must_change_password = False
        session.commit()
        again, new_password = accounts.ensure_admin(session, initial_password="other")
        assert again.id == admin.id and new_password is None

        admin.credential.must_change_password = True
        session.commit()
        assert "admin" in " ".join(accounts.admins_with_temporary_password(session))

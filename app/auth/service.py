"""Email/password sign-in and credential lifecycle.

Only this package knows about passwords. The rest of the application works with the signed-in
`User`, so Azure AD can replace this module later without changing feature code.
There is no default or documented production password.
The development-only CLI may explicitly bootstrap a known local credential.
"""

import hashlib
import hmac
import math
import re
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.orm import Session

from app.auth import passwords
from app.config import get_settings
from app.domain.errors import DomainError, FieldError
from app.models import (
    AuditEvent,
    LoginAttemptWindow,
    Role,
    Team,
    User,
    UserCredential,
    UserTeamAssignment,
)
from app.permissions.catalog import ASSIGNABLE_ROLES, DEFAULT_ROLE, PRIVILEGED_ROLE, ROLE_NAMES
from app.services.audit import record
from app.utils.timeutil import local_today, to_local, utc_now

__all__ = ["utc_now"]

PASSWORD_MIN = 12
PASSWORD_MAX = 128
ADMIN_USERNAME = "admin"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+$")

STATUS_ERRORS = {
    "pending": ("account_pending", "Your registration is waiting for Admin activation."),
    "rejected": ("account_rejected", "Your registration was rejected. Contact the Admin."),
    "deactivated": ("account_deactivated", "Your account has been deactivated. Contact the Admin."),
}


def normalize_email(value: str) -> str:
    return value.strip().lower()


def email_problem(email: str) -> str | None:
    domain = get_settings().allowed_email_domain.lower()
    if not email:
        return f"Enter your @{domain} email address."
    if not _EMAIL.match(email) or not email.endswith("@" + domain):
        return f"Use your @{domain} email address."
    return None


def password_problems(
    password: str, confirm: str, *, email: str | None, current: str | None = None
) -> list[FieldError]:
    problems: list[FieldError] = []
    if len(password) < PASSWORD_MIN:
        problems.append(
            FieldError(
                "password_too_short",
                f"Use at least {PASSWORD_MIN} characters for the password.",
                "password",
            )
        )
    if len(password) > PASSWORD_MAX:
        problems.append(
            FieldError(
                "password_too_long",
                f"Use at most {PASSWORD_MAX} characters for the password.",
                "password",
            )
        )
    if email and password.strip().lower() == email.lower():
        problems.append(
            FieldError("password_is_email", "The password can't be your email address.", "password")
        )
    if current is not None and password == current:
        problems.append(
            FieldError(
                "password_unchanged",
                "Choose a password different from your current one.",
                "password",
            )
        )
    if password != confirm:
        problems.append(
            FieldError("password_mismatch", "The passwords don't match.", "confirm_password")
        )
    return problems


def temporary_password() -> str:
    return secrets.token_urlsafe(12)


def find_account(session: Session, identifier: str) -> User | None:
    value = identifier.strip().lower()
    if "@" in value:
        return session.scalar(select(User).where(func.lower(User.email) == value))
    # Only accounts without an email (the Admin account) sign in by username.
    return session.scalar(
        select(User).where(func.lower(User.username) == value, User.email.is_(None))
    )


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def is_locked(credential: UserCredential) -> bool:
    locked_until = _aware(credential.locked_until)
    return locked_until is not None and locked_until > utc_now()


def _locked_message(credential: UserCredential) -> str:
    settings = get_settings()
    until = to_local(credential.locked_until)
    if until is None:
        return "Account locked. Ask the Admin to unlock it."
    return (
        f"Account locked until {until:%H:%M} after {settings.lockout_threshold} failed attempts. "
        "Try again then, or ask the Admin to unlock it."
    )


def _lock(credential: UserCredential) -> None:
    settings = get_settings()
    credential.failed_attempts = 0
    credential.locked_until = utc_now() + timedelta(minutes=settings.lockout_minutes)
    credential.session_version += 1


def _client_ip_hash(request: Request | None) -> str:
    ip = request.client.host if request is not None and request.client is not None else "unknown"
    secret = get_settings().session_secret.encode("utf-8")
    return hmac.new(secret, ip.encode("utf-8"), hashlib.sha256).hexdigest()


def check_ip_failure_limit(session: Session, request: Request | None) -> None:
    settings = get_settings()
    key = _client_ip_hash(request)
    if session.get_bind().dialect.name == "mysql":
        statement = mysql_insert(LoginAttemptWindow).values(
            ip_hash=key,
            window_started_at=utc_now(),
            failed_attempts=0,
        )
        session.execute(statement.on_duplicate_key_update(ip_hash=statement.inserted.ip_hash))
        window = session.scalar(
            select(LoginAttemptWindow).where(LoginAttemptWindow.ip_hash == key).with_for_update()
        )
    else:
        window = session.get(LoginAttemptWindow, key)
    if window is None:
        return
    started = _aware(window.window_started_at) or utc_now()
    expires = started + timedelta(minutes=settings.login_ip_window_minutes)
    now = utc_now()
    if now >= expires or window.failed_attempts < settings.login_ip_failure_limit:
        return
    retry_after = max(1, math.ceil((expires - now).total_seconds()))
    wait_minutes = max(1, math.ceil(retry_after / 60))
    minute_label = "minute" if wait_minutes == 1 else "minutes"
    raise DomainError(
        "sign_in_rate_limited",
        "Too many failed sign-in attempts from this network. "
        f"Try again in {wait_minutes} {minute_label}.",
        field="email",
        status_code=429,
        extra={"retry_after": retry_after},
    )


def record_ip_failure(session: Session, request: Request | None) -> None:
    settings = get_settings()
    now = utc_now()
    key = _client_ip_hash(request)
    if session.get_bind().dialect.name == "mysql":
        statement = mysql_insert(LoginAttemptWindow).values(
            ip_hash=key,
            window_started_at=now,
            failed_attempts=1,
        )
        expired = LoginAttemptWindow.window_started_at <= now - timedelta(
            minutes=settings.login_ip_window_minutes
        )
        session.execute(
            statement.on_duplicate_key_update(
                [
                    (
                        "failed_attempts",
                        case((expired, 1), else_=LoginAttemptWindow.failed_attempts + 1),
                    ),
                    (
                        "window_started_at",
                        case((expired, now), else_=LoginAttemptWindow.window_started_at),
                    ),
                ]
            )
        )
        session.execute(
            delete(LoginAttemptWindow)
            .where(
                LoginAttemptWindow.window_started_at < now - timedelta(days=1),
                LoginAttemptWindow.ip_hash != key,
            )
            .execution_options(synchronize_session=False)
        )
        return
    window = session.get(LoginAttemptWindow, key)
    if window is None:
        session.add(
            LoginAttemptWindow(
                ip_hash=key,
                window_started_at=now,
                failed_attempts=1,
            )
        )
    else:
        started = _aware(window.window_started_at) or now
        if now >= started + timedelta(minutes=settings.login_ip_window_minutes):
            window.window_started_at = now
            window.failed_attempts = 1
        else:
            window.failed_attempts += 1
    session.execute(
        delete(LoginAttemptWindow)
        .where(
            LoginAttemptWindow.window_started_at < now - timedelta(days=1),
            LoginAttemptWindow.ip_hash != key,
        )
        .execution_options(synchronize_session=False)
    )


def clear_ip_failures(session: Session, request: Request | None) -> None:
    window = session.get(LoginAttemptWindow, _client_ip_hash(request))
    if window is not None:
        session.delete(window)


def _audit_user(
    session: Session,
    request: Request | None,
    actor: User | None,
    user: User | None,
    action: str,
    **values: object,
) -> None:
    record(
        session,
        request,
        actor=actor,
        entity_type="user",
        entity_id=user.id if user else None,
        action=action,
        new_values=dict(values) or None,
    )


def authenticate(session: Session, request: Request | None, identifier: str, password: str) -> User:
    """Return the user for valid credentials; raise DomainError with the specific reason otherwise.

    Failed attempts and lockouts are recorded on the session: the caller commits in both cases.
    """
    settings = get_settings()
    domain = settings.allowed_email_domain
    value = identifier.strip().lower()
    if not value:
        raise DomainError("email_required", f"Enter your @{domain} email address.", field="email")
    if "@" in value and (problem := email_problem(value)):
        raise DomainError("email_domain", problem, field="email")
    if not password:
        raise DomainError("password_required", "Enter your password.", field="password")
    user = find_account(session, value)
    credential = (
        session.scalar(
            select(UserCredential).where(UserCredential.user_id == user.id).with_for_update()
        )
        if user is not None
        else None
    )
    if user is None or credential is None:
        passwords.burn_time(password)
        _audit_user(session, request, None, None, "sign_in_failed", email=value, reason="unknown")
        if "@" not in value:
            raise DomainError("email_domain", f"Use your @{domain} email address.", field="email")
        raise DomainError(
            "unknown_account",
            "No account uses this email. Check it, or register for an account.",
            field="email",
            status_code=401,
            extra={"register": True},
        )
    if is_locked(credential):
        raise DomainError(
            "account_locked", _locked_message(credential), field="email", status_code=423
        )
    if credential.locked_until is not None:
        credential.locked_until = None
        credential.failed_attempts = 0
    if not passwords.verify_password(credential.password_hash, password):
        credential.failed_attempts += 1
        if credential.failed_attempts >= settings.lockout_threshold:
            _lock(credential)
            _audit_user(session, request, None, user, "lockout")
            raise DomainError(
                "account_locked", _locked_message(credential), field="email", status_code=423
            )
        _audit_user(session, request, None, user, "sign_in_failed", reason="wrong_password")
        left = settings.lockout_threshold - credential.failed_attempts
        raise DomainError(
            "wrong_password",
            f"Incorrect password. {left} attempt{'s' if left != 1 else ''} left before the "
            f"account locks for {settings.lockout_minutes} minutes.",
            field="password",
            status_code=401,
        )
    credential.failed_attempts = 0
    status = user.account_status if user.account_status in STATUS_ERRORS else None
    if status is None and (not user.is_active or user.is_system):
        status = "deactivated"
    if status is not None:
        code, message = STATUS_ERRORS[status]
        raise DomainError(code, message, field="email", status_code=403)
    if passwords.needs_rehash(credential.password_hash):
        credential.password_hash = passwords.hash_password(password)
    credential.last_sign_in_at = utc_now()
    _audit_user(session, request, user, user, "sign_in")
    return user


def unique_username(session: Session, email: str) -> str:
    local = email.split("@", 1)[0].lower()
    base = re.sub(r"[^a-z0-9_.-]+", ".", local).strip(".")[:56] or "user"
    candidate, suffix = base, 1
    while session.scalar(select(User.id).where(func.lower(User.username) == candidate)):
        suffix += 1
        candidate = f"{base}.{suffix}"
    return candidate


def role_by_code(session: Session, code: str) -> Role:
    role = session.scalar(select(Role).where(Role.code == code))
    if role is None:
        raise DomainError(
            "setup_incomplete",
            "Roles are not set up. Ask the host operator to run the database setup commands.",
            status_code=503,
        )
    return role


def join_default_team(session: Session, user: User) -> None:
    if any(assignment.end_date is None for assignment in user.team_assignments):
        return
    team = session.scalar(select(Team).where(Team.is_active.is_(True)).order_by(Team.id))
    if team is not None:
        session.add(
            UserTeamAssignment(user=user, team=team, start_date=local_today(), is_primary=True)
        )


def register(
    session: Session,
    request: Request | None,
    *,
    display_name: str,
    email: str,
    password: str,
    confirm: str,
    requested_role: str,
) -> User:
    """Create a pending account; the Admin activates it before it can be used."""
    display_name = " ".join(display_name.split())
    email = normalize_email(email)
    problems: list[FieldError] = []
    if not display_name:
        problems.append(FieldError("name_required", "Enter your full name.", "display_name"))
    elif len(display_name) > 120:
        problems.append(
            FieldError("name_too_long", "Use at most 120 characters for the name.", "display_name")
        )
    if problem := email_problem(email):
        problems.append(FieldError("email_domain", problem, "email"))
    if requested_role not in ASSIGNABLE_ROLES:
        problems.append(
            FieldError(
                "role_invalid",
                "Choose Automation Engineer, Automation Lead or Automation Manager. "
                "The Admin role can't be requested.",
                "requested_role",
            )
        )
    problems += password_problems(password, confirm, email=email)
    if not problems and session.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise DomainError(
            "email_taken",
            "An account already uses this email. Sign in instead, or ask the Admin to reset "
            "your password.",
            field="email",
            status_code=409,
        )
    if problems:
        raise DomainError.many(problems)
    user = User(
        username=unique_username(session, email),
        display_name=display_name,
        email=email,
        job_title=ROLE_NAMES[DEFAULT_ROLE],
        is_active=False,
        account_status="pending",
        requested_role=requested_role,
        roles=[role_by_code(session, DEFAULT_ROLE)],
        version=1,
    )
    user.credential = UserCredential(password_hash=passwords.hash_password(password))
    session.add(user)
    session.flush()
    _audit_user(
        session,
        request,
        user,
        user,
        "register",
        display_name=display_name,
        email=email,
        requested_role=requested_role,
    )
    return user


def change_password(
    session: Session,
    request: Request | None,
    user: User,
    *,
    current: str,
    password: str,
    confirm: str,
) -> None:
    credential = user.credential
    if credential is None:
        raise DomainError("no_credential", "This account has no password to change.")
    if not passwords.verify_password(credential.password_hash, current):
        credential.failed_attempts += 1
        if credential.failed_attempts >= get_settings().lockout_threshold:
            _lock(credential)
            _audit_user(session, request, user, user, "lockout")
            raise DomainError(
                "account_locked",
                _locked_message(credential),
                field="current_password",
                status_code=423,
            )
        _audit_user(session, request, user, user, "password_change_failed")
        raise DomainError(
            "wrong_current_password",
            "Your current password is incorrect.",
            field="current_password",
            status_code=401,
        )
    problems = password_problems(password, confirm, email=user.email, current=current)
    if problems:
        raise DomainError.many(problems)
    credential.password_hash = passwords.hash_password(password)
    credential.must_change_password = False
    credential.failed_attempts = 0
    credential.password_changed_at = utc_now()
    credential.session_version += 1
    _audit_user(session, request, user, user, "password_change")


def issue_temporary_password(
    session: Session, request: Request | None, actor: User | None, user: User
) -> str:
    """Set a random temporary password that must be changed at next sign-in; return it once."""
    password = temporary_password()
    if user.credential is None:
        user.credential = UserCredential(password_hash=passwords.hash_password(password))
    else:
        user.credential.password_hash = passwords.hash_password(password)
        user.credential.session_version += 1
    user.credential.must_change_password = True
    user.credential.failed_attempts = 0
    user.credential.locked_until = None
    user.credential.password_changed_at = utc_now()
    session.flush()
    _audit_user(session, request, actor, user, "password_reset")
    return password


def unlock(session: Session, request: Request | None, actor: User | None, user: User) -> None:
    if user.credential is None:
        return
    user.credential.locked_until = None
    user.credential.failed_attempts = 0
    _audit_user(session, request, actor, user, "unlock")


def ensure_admin(
    session: Session, *, initial_password: str | None = None
) -> tuple[User, str | None]:
    """Create the single `admin` account with a one-time password.

    `initial_password` is accepted for the explicit development bootstrap command. The ordinary
    recovery path leaves it unset and generates a random temporary password.
    """
    user = session.scalar(select(User).where(User.username == ADMIN_USERNAME))
    if user is not None:
        if initial_password is None:
            return user, None
        credential = user.credential
        if credential is None or not credential.must_change_password:
            return user, None
        if development_admin_was_seeded(session) or passwords.verify_password(
            credential.password_hash, initial_password
        ):
            return user, None
        credential.password_hash = passwords.hash_password(initial_password)
        credential.failed_attempts = 0
        credential.locked_until = None
        credential.session_version += 1
        _audit_user(session, None, None, user, "development_admin_seeded", username=ADMIN_USERNAME)
        session.flush()
        return user, initial_password
    user = User(
        username=ADMIN_USERNAME,
        display_name="Admin",
        job_title=ROLE_NAMES[PRIVILEGED_ROLE],
        account_status="active",
        is_active=True,
        roles=[role_by_code(session, PRIVILEGED_ROLE)],
        version=1,
    )
    session.add(user)
    session.flush()
    if initial_password is None:
        return user, issue_temporary_password(session, None, None, user)
    user.credential = UserCredential(
        password_hash=passwords.hash_password(initial_password), must_change_password=True
    )
    _audit_user(session, None, None, user, "development_admin_seeded", username=ADMIN_USERNAME)
    session.flush()
    return user, initial_password


def admins_with_temporary_password(session: Session) -> list[str]:
    return list(
        session.scalars(
            select(User.username)
            .join(UserCredential, UserCredential.user_id == User.id)
            .where(
                User.roles.any(Role.code == PRIVILEGED_ROLE),
                UserCredential.must_change_password.is_(True),
            )
        ).all()
    )


def admin_usernames(session: Session) -> list[str]:
    return list(
        session.scalars(
            select(User.username).where(User.roles.any(Role.code == PRIVILEGED_ROLE))
        ).all()
    )


def development_admin_was_seeded(session: Session) -> bool:
    return (
        session.scalar(
            select(AuditEvent.id).where(AuditEvent.action == "development_admin_seeded").limit(1)
        )
        is not None
    )

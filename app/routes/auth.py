"""Sign-in pages: sign in, register, change password, sign out."""

import hmac
import re
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import service as accounts
from app.database import get_session
from app.domain.errors import DomainError, FieldError
from app.models import PasswordResetRequest, User
from app.permissions.catalog import ASSIGNABLE_ROLES, ROLE_NAMES
from app.permissions.policy import SESSION_USER, SESSION_VERSION, current_actor
from app.rate_limit import limiter
from app.routes.common import (
    PageContext,
    csrf_token,
    flash,
    page_context,
    redirect,
    render,
)
from app.services import notifications
from app.services.audit import record

router = APIRouter()

SIGNED_IN_COOKIE = "dt_signed_in"
NOTICES = {
    "session_ended": (
        "warning",
        "You were signed out because your password was reset or your account changed. "
        "Sign in again.",
    ),
    "expired": ("warning", "Your session expired. Sign in again."),
    "signed_out": ("info", "You have signed out."),
    "registered": (
        "success",
        "Registration received. The Admin must activate your account before you can sign in.",
    ),
}
PAGE_EXPIRED = DomainError("csrf_invalid", "The page expired. Reload and try again.")


def _context(error: DomainError | None) -> dict[str, Any]:
    if error is None:
        return {"errors": [], "field_errors": {}}
    errors = error.details or [FieldError(error.code, error.message, error.field)]
    field_errors: dict[str, list[str]] = {}
    for item in errors:
        if item.field:
            field_errors.setdefault(item.field, []).append(item.message)
    return {"errors": errors, "field_errors": field_errors}


def _safe_next(value: str | None) -> str:
    if (
        not value
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or value.split("?", 1)[0] in {"/login", "/logout", "/register"}
    ):
        return "/"
    return value


def _csrf_ok(request: Request, supplied: str) -> bool:
    expected = request.session.get("csrf_token")
    return isinstance(expected, str) and bool(supplied) and hmac.compare_digest(expected, supplied)


def _signed_in(request: Request, session: Session) -> User | None:
    if not isinstance(request.session.get(SESSION_USER), int):
        return None
    try:
        return current_actor(request, session)
    except Exception:
        return None


def _login_page(
    request: Request,
    *,
    form: dict[str, str] | None = None,
    error: DomainError | None = None,
    notice: str | None = None,
    next_path: str = "/",
    status_code: int = 200,
) -> Response:
    level, message = NOTICES.get(notice or "", (None, None))
    return render(
        request,
        "login.html",
        {
            "form": form or {},
            "notice": {"level": level, "message": message} if message else None,
            "next_path": _safe_next(next_path),
            **_context(error),
        },
        status_code=status_code,
    )


@router.get("/login", name="login")
def login_page(request: Request, session: Session = Depends(get_session)) -> Response:
    if _signed_in(request, session) is not None:
        return redirect("/")
    csrf_token(request)
    params = request.query_params
    notice = params.get("reason")
    return _login_page(request, notice=notice, next_path=params.get("next", "/"))


@router.post("/login", name="login_submit")
def login_submit(
    request: Request,
    csrf_token_value: str = Form("", alias="csrf_token"),
    email: str = Form(""),
    password: str = Form(""),
    next_path: str = Form("/", alias="next"),
    session: Session = Depends(get_session),
) -> Response:
    form = {"email": email.strip()}
    if not _csrf_ok(request, csrf_token_value):
        csrf_token(request)
        return _login_page(request, form=form, error=PAGE_EXPIRED, status_code=403)
    try:
        accounts.check_ip_failure_limit(session, request)
        user = accounts.authenticate(session, request, email, password)
    except DomainError as error:
        if error.code != "sign_in_rate_limited":
            accounts.record_ip_failure(session, request)
        session.commit()
        response = _login_page(
            request, form=form, error=error, next_path=next_path, status_code=error.status_code
        )
        if error.code == "sign_in_rate_limited":
            response.headers["Retry-After"] = str(error.extra["retry_after"])
        return response
    accounts.clear_ip_failures(session, request)
    session.commit()
    credential = user.credential
    assert credential is not None
    request.session.clear()
    request.session[SESSION_USER] = user.id
    request.session[SESSION_VERSION] = credential.session_version
    now = accounts.utc_now().isoformat()
    request.session["session_started_at"] = now
    request.session["session_last_activity_at"] = now
    csrf_token(request)
    request.state.audit_actor = (user.id, user.display_name, user.job_title)
    target = "/account/password" if credential.must_change_password else _safe_next(next_path)
    response = redirect(target)
    from app.config import get_settings

    response.set_cookie(
        SIGNED_IN_COOKIE,
        "1",
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        samesite="lax",
        secure=get_settings().app_env == "production",
    )
    return response


def _register_page(
    request: Request,
    form: dict[str, str] | None = None,
    error: DomainError | None = None,
    status_code: int = 200,
) -> Response:
    return render(
        request,
        "register.html",
        {
            "form": form or {},
            "role_options": [(code, ROLE_NAMES[code]) for code in ASSIGNABLE_ROLES],
            "password_min": accounts.PASSWORD_MIN,
            **_context(error),
        },
        status_code=status_code,
    )


@router.get("/register", name="register")
def register_page(request: Request, session: Session = Depends(get_session)) -> Response:
    if _signed_in(request, session) is not None:
        return redirect("/")
    csrf_token(request)
    return _register_page(request)


@router.post("/register", name="register_submit")
@limiter.limit("10/minute")
def register_submit(
    request: Request,
    csrf_token_value: str = Form("", alias="csrf_token"),
    display_name: str = Form(""),
    email: str = Form(""),
    requested_role: str = Form("engineer"),
    password: str = Form(""),
    confirm_password: str = Form(""),
    session: Session = Depends(get_session),
) -> Response:
    form = {"display_name": display_name, "email": email.strip(), "requested_role": requested_role}
    if not _csrf_ok(request, csrf_token_value):
        csrf_token(request)
        return _register_page(request, form, PAGE_EXPIRED, 403)
    try:
        accounts.register(
            session,
            request,
            display_name=display_name,
            email=email,
            password=password,
            confirm=confirm_password,
            requested_role=requested_role,
        )
    except DomainError as error:
        session.rollback()
        return _register_page(request, form, error, error.status_code)
    session.commit()
    return redirect("/login?reason=registered")


def _password_page(
    ctx: PageContext, error: DomainError | None = None, status_code: int = 200
) -> Response:
    credential = ctx.actor.credential
    required = bool(credential and credential.must_change_password)
    crumbs: list[tuple[str, str | None]] = (
        [("Change password", None)]
        if required
        else [("My Profile", "/account/profile"), ("Change password", None)]
    )
    return render(
        ctx,
        "change_password.html",
        {
            "required": required,
            "password_min": accounts.PASSWORD_MIN,
            "breadcrumbs": crumbs,
            **_context(error),
        },
        status_code=status_code,
    )


@router.get("/account/password", name="change_password")
def change_password_page(ctx: PageContext = Depends(page_context)) -> Response:
    return _password_page(ctx)


@router.post("/account/password", name="change_password_submit")
def change_password_submit(
    csrf_token_value: str = Form("", alias="csrf_token"),
    current_password: str = Form(""),
    password: str = Form(""),
    confirm_password: str = Form(""),
    ctx: PageContext = Depends(page_context),
) -> Response:
    if not _csrf_ok(ctx.request, csrf_token_value):
        return _password_page(ctx, PAGE_EXPIRED, 403)
    try:
        accounts.change_password(
            ctx.session,
            ctx.request,
            ctx.actor,
            current=current_password,
            password=password,
            confirm=confirm_password,
        )
    except DomainError as error:
        if error.code == "account_locked":
            ctx.session.commit()
            ctx.request.session.clear()
            return _login_page(ctx.request, error=error, status_code=error.status_code)
        if error.code in {"wrong_current_password"}:
            ctx.session.commit()
        else:
            ctx.session.rollback()
        return _password_page(ctx, error, error.status_code)
    ctx.session.commit()
    credential = ctx.actor.credential
    assert credential is not None
    ctx.request.session[SESSION_VERSION] = credential.session_version
    flash(ctx.request, "Password changed.")
    return redirect("/")


def _profile_page(
    ctx: PageContext,
    error: DomainError | None = None,
    status_code: int = 200,
    form: dict[str, str] | None = None,
) -> Response:
    roles = [ROLE_NAMES.get(role.code, role.name) for role in ctx.actor.roles]
    team = next(
        (
            assignment.team.name
            for assignment in ctx.actor.team_assignments
            if assignment.end_date is None and assignment.team.is_active
        ),
        None,
    )
    return render(
        ctx,
        "profile.html",
        {
            "roles": roles,
            "team_name": team,
            "form": form if form is not None else {"mobile": ctx.actor.mobile or ""},
            "breadcrumbs": [("My Profile", None)],
            **(
                {"errors": [error], "field_errors": {error.field: [error.message]}} if error else {}
            ),
        },
        status_code=status_code,
    )


@router.get("/account/profile", name="profile")
def profile_page(ctx: PageContext = Depends(page_context)) -> Response:
    return _profile_page(ctx)


@router.post("/account/profile", name="profile_save")
def profile_save(
    csrf_token_value: str = Form("", alias="csrf_token"),
    mobile: str = Form(""),
    ctx: PageContext = Depends(page_context),
) -> Response:
    if not _csrf_ok(ctx.request, csrf_token_value):
        return _profile_page(ctx, PAGE_EXPIRED, 403, form={"mobile": mobile})
    clean = mobile.strip()
    if clean and (len(clean) > 32 or not re.fullmatch(r"[0-9+() .-]+", clean)):
        return _profile_page(
            ctx,
            DomainError(
                "mobile_invalid",
                "Enter a valid mobile number (up to 32 characters).",
                field="mobile",
            ),
            422,
            form={"mobile": mobile},
        )
    previous = ctx.actor.mobile
    new_value = clean or None
    if previous != new_value:
        ctx.actor.mobile = new_value
        ctx.actor.version += 1
        record(
            ctx.session,
            ctx.request,
            actor=ctx.actor,
            entity_type="user",
            entity_id=ctx.actor.id,
            action="profile_update",
            previous_values={"mobile": previous},
            new_values={"mobile": new_value},
        )
        ctx.session.commit()
        flash(ctx.request, "Profile updated.")
    else:
        flash(ctx.request, "No changes to save.", "info")
    return redirect("/account/profile")


@router.get("/forgot-password", name="forgot_password_page")
def forgot_password_page(request: Request, session: Session = Depends(get_session)) -> Response:
    if _signed_in(request, session) is not None:
        return redirect("/")
    return render(
        request,
        "forgot_password.html",
        {"form": {}, "submitted": False, **_context(None)},
    )


@router.post("/forgot-password", name="forgot_password_submit")
@limiter.limit("10/minute")
def forgot_password_submit(
    request: Request,
    session: Session = Depends(get_session),
    csrf: str = Form(default="", alias="csrf_token"),
    identifier: str = Form(default=""),
) -> Response:
    if not _csrf_ok(request, csrf):
        return render(
            request,
            "forgot_password.html",
            {"form": {"identifier": identifier}, "submitted": False, **_context(PAGE_EXPIRED)},
            status_code=403,
        )
    cleaned = identifier.strip()
    if not cleaned:
        err = DomainError(
            "identifier_required", "Enter your email or username.", field="identifier"
        )
        return render(
            request,
            "forgot_password.html",
            {"form": {"identifier": identifier}, "submitted": False, **_context(err)},
            status_code=422,
        )
    user = accounts.find_account(session, cleaned)
    if (
        user is not None
        and user.is_active
        and not user.is_system
        and user.account_status == "active"
    ):
        existing = session.scalar(
            select(PasswordResetRequest.id).where(
                PasswordResetRequest.user_id == user.id,
                PasswordResetRequest.status == "pending",
            )
        )
        if existing is None:
            session.add(
                PasswordResetRequest(
                    user_id=user.id,
                    status="pending",
                    client_ip=request.client.host if request.client else None,
                )
            )
            record(
                session,
                request,
                actor=user,
                entity_type="user",
                entity_id=user.id,
                action="password_reset_requested",
            )
            notifications.notify_users(
                session,
                recipients=notifications.active_admin_ids(session),
                actor=user,
                category="request",
                entity_type="user",
                entity_id=user.id,
                title=f"Password reset requested by {user.display_name}",
                summary=user.email or user.username,
                link_url="/admin/users",
            )
            session.commit()
    return render(
        request,
        "forgot_password.html",
        {"form": {}, "submitted": True, **_context(None)},
    )


@router.post("/logout", name="logout")
def logout(
    request: Request,
    csrf_token_value: str = Form("", alias="csrf_token"),
    session: Session = Depends(get_session),
) -> Response:
    user = _signed_in(request, session)
    if user is not None and _csrf_ok(request, csrf_token_value):
        record(
            session,
            request,
            actor=user,
            entity_type="user",
            entity_id=user.id,
            action="sign_out",
        )
        session.commit()
    request.session.clear()
    response = redirect("/login?reason=signed_out")
    response.delete_cookie(SIGNED_IN_COOKIE)
    return response


@router.get("/identity", include_in_schema=False)
def legacy_identity() -> Response:
    return redirect("/login")

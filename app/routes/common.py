"""Shared web-layer helpers: page context, rendering, CSRF, flashes, duplicate-submit tokens."""

import json
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from app.calculations.overdue import is_overdue_at, is_overdue_date
from app.config import get_settings
from app.coverage import RecordingLoader, record_template
from app.database import get_session, write_intent
from app.domain import choices
from app.domain.errors import DomainError, FieldError
from app.models import FormSubmissionToken, IdempotencyKey, User
from app.permissions.catalog import ROLE_ACCESS_HELP, SCOPE_ACCESS_HELP
from app.permissions.policy import Access, build_access, current_actor, require_csrf
from app.services.comments_history import humanize_action, humanize_entity, humanize_key
from app.services.notifications import display_summary, unread_count
from app.utils import formatting
from app.utils.timeutil import local_today, utc_now

templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")
templates.env.loader = RecordingLoader(templates.env.loader)
env = templates.env
env.filters["hours"] = formatting.hours
env.filters["hours_plain"] = formatting.hours_plain
env.filters["pct"] = formatting.pct
env.filters["bp_pct"] = formatting.bp_pct
env.filters["bp_plain"] = formatting.bp_plain
env.filters["date"] = formatting.fmt_date
env.filters["datetime"] = formatting.fmt_datetime
env.filters["text"] = formatting.text
env.filters["number"] = formatting.number
env.filters["health_rule_value"] = formatting.health_rule_value
env.filters["audit_value"] = formatting.audit_value
env.globals["label"] = choices.label
env.globals["choices"] = choices
env.globals["settings"] = get_settings()
env.globals["role_access_help"] = ROLE_ACCESS_HELP


def build_query_url(
    path: str,
    params: Mapping[str, Any] | Any = None,
    *,
    drop: Iterable[str] = (),
    **overrides: Any,
) -> str:
    """Build a local URL carrying existing query parameters with optional changes."""
    if callable(params):
        params = params()
    drop_set = set(drop)
    override_keys = set(overrides)
    pairs: list[tuple[str, str]] = []
    for key, value in (params or {}).items():
        if key in drop_set or key in override_keys:
            continue
        if value is None or value == "":
            continue
        if isinstance(value, list | tuple):
            for item in value:
                if item is not None and item != "":
                    pairs.append((key, str(item)))
        else:
            pairs.append((key, str(value)))
    for key, value in overrides.items():
        if value is None or value == "":
            continue
        if isinstance(value, list | tuple):
            for item in value:
                if item is not None and item != "":
                    pairs.append((key, str(item)))
        else:
            pairs.append((key, str(value)))
    return f"{path}?{urlencode(pairs)}" if pairs else path


env.globals["query_url"] = build_query_url


def _asset_version() -> str:
    static_root = Path(__file__).resolve().parents[1] / "static"
    newest = max(
        (
            path.stat().st_mtime_ns
            for path in static_root.rglob("*")
            if path.suffix in {".js", ".css"}
        ),
        default=0,
    )
    return str(newest)


env.globals["asset_version"] = _asset_version()


def _json_script(value: Any) -> Markup:
    """Serialise data for a <script type="application/json"> block safely."""
    text = json.dumps(value, default=str).replace("<", "\\u003c").replace(">", "\\u003e")
    return Markup(text.replace("&", "\\u0026"))  # noqa: S704 - escaped above


env.filters["json_script"] = _json_script
env.filters["humanize_action"] = humanize_action
env.filters["humanize_entity"] = humanize_entity
env.filters["humanize_key"] = humanize_key


def _leave_type_label(code: str) -> str:
    from app.services.leaves import LEAVE_TYPES

    return dict(LEAVE_TYPES).get(code, code.replace("_", " ").capitalize())


env.filters["leave_type"] = _leave_type_label


def _overdue_at(kind: str, status: str, due_at: Any) -> bool:
    return is_overdue_at(kind, status, due_at, utc_now())


def _overdue_date(kind: str, status: str, due: Any) -> bool:
    return is_overdue_date(kind, status, due, local_today())


env.globals["overdue_at"] = _overdue_at
env.globals["overdue_date"] = _overdue_date
env.globals["notification_summary"] = display_summary


class SignInRequired(Exception):
    """Raised when a page needs a signed-in user; handled as a redirect to /login."""

    def __init__(self, reason: str = "sign_in_required") -> None:
        super().__init__(reason)
        self.reason = reason


class PasswordChangeRequired(Exception):
    """Raised when the signed-in user must replace a temporary password before continuing."""


PASSWORD_CHANGE_PATHS = frozenset({"/account/password", "/logout"})


NAVIGATION: tuple[tuple[str, str, str, str | None], ...] = (
    ("Dashboard", "/", "speedometer2", "dashboard.personal"),
    ("My Daily Activity", "/entries", "calendar-check", "entry.create"),
    ("New daily entry", "/entries/new", "plus-circle", "entry.create"),
    ("Leave Tracker", "/leaves", "calendar2-week", "leave.manage_own"),
    ("Team Leave Calendar", "/leaves/team", "calendar3", "leave.view_team"),
    ("Activity Search", "/search/activity", "search", "entry.view"),
    ("Projects", "/projects", "kanban", "project.view"),
    ("Project Requests", "/project-requests", "inbox", "project.request_create"),
    ("Project Requests", "/admin/project-requests", "inbox", "project.approve_request"),
    ("Project Onboarding", "/projects/onboard", "rocket-takeoff", "project.create"),
    ("Project Dashboard", "/projects/progress", "graph-up", "report.view"),
    ("Risks and Actions", "/raid", "exclamation-triangle", "raid.create"),
    ("Follow-ups", "/followups", "flag", "entry.view"),
    ("Reports", "/reports", "file-earmark-spreadsheet", "report.view"),
    ("Team Capacity", "/capacity", "person-workspace", "capacity.manage"),
    ("Capacity Forecast", "/capacity/forecast", "calendar-range", "dashboard.team"),
    ("Request Role", "/roles/request", "shield-plus", "role.request"),
    ("Administration", "/admin", "gear", "admin.users"),
    ("Audit History", "/audit", "clock-history", "audit.view"),
)


@dataclass
class PageContext:
    request: Request
    session: Session
    actor: User
    access: Access


def csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def page_context(request: Request, session: Session = Depends(get_session)) -> PageContext:
    try:
        actor = current_actor(request, session)
    except HTTPException as error:
        if error.status_code == 401:
            detail: dict[str, Any] = error.detail if isinstance(error.detail, dict) else {}
            raise SignInRequired(str(detail.get("code", "sign_in_required"))) from error
        raise
    credential = actor.credential
    if (
        credential is not None
        and credential.must_change_password
        and request.url.path not in PASSWORD_CHANGE_PATHS
    ):
        raise PasswordChangeRequired()
    return PageContext(request, session, actor, build_access(request, session, actor))


async def form_context(request: Request, session: Session = Depends(get_session)) -> PageContext:
    """Page context for state-changing form posts: CSRF is verified first.

    API callers may send an `Idempotency-Key` header. The key is stored in the same transaction
    as the change, so a retried request whose first attempt committed is rejected, not repeated.
    """
    await require_csrf(request)
    ctx = page_context(request, session)
    key = request.headers.get("idempotency-key", "").strip()
    if key and request.url.path.startswith("/api/"):
        if len(key) > 128:
            raise DomainError(
                "idempotency_key_invalid", "Idempotency-Key must be at most 128 characters."
            )
        if session.get(IdempotencyKey, (ctx.actor.id, key)) is not None:
            raise DomainError(
                "already_processed",
                "This request was already completed. Check the saved record instead of retrying.",
                status_code=409,
            )
        session.add(
            IdempotencyKey(
                user_id=ctx.actor.id,
                key=key,
                method=request.method,
                path=request.url.path[:500],
            )
        )
    return ctx


def flash(request: Request, message: str, level: str = "success") -> None:
    messages = request.session.get("flash", [])
    if not isinstance(messages, list):
        messages = []
    messages.append({"level": level, "message": message})
    request.session["flash"] = messages[-6:]


def flash_warnings(request: Request, warnings: list[FieldError]) -> None:
    seen: set[tuple[str, str]] = set()
    for warning in warnings:
        key = (warning.code, warning.message)
        if key in seen:
            continue
        seen.add(key)
        flash(request, warning.message, "warning")
        if len(seen) == 5:
            break


def navigation(access: Access | None) -> list[dict[str, str]]:
    if access is None:
        return []
    items = []
    for title, href, icon, permission in NAVIGATION:
        if (
            permission is None
            or access.can(permission)
            or (permission == "raid.create" and access.can("raid.manage"))
            or (
                permission == "admin.users"
                and any(
                    access.can(code)
                    for code in ("admin.roles", "admin.settings", "admin.lookups", "admin.backup")
                )
            )
        ):
            items.append({"title": title, "href": href, "icon": icon})
    return items


def render(
    ctx: PageContext | Request,
    template: str,
    context: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
) -> Response:
    record_template(template)
    if isinstance(ctx, PageContext):
        request, actor, access = ctx.request, ctx.actor, ctx.access
        unread = unread_count(ctx.session, ctx.actor.id)
    else:
        request, actor, access = ctx, None, None
        unread = 0
    flashes = request.session.pop("flash", []) if "session" in request.scope else []
    reminder = None
    if (
        isinstance(ctx, PageContext)
        and access is not None
        and access.can("entry.create")
        and request.method == "GET"
        and request.headers.get("hx-request") != "true"
        and not template.startswith("partials/")
    ):
        from app.services import dashboard as dashboard_service

        reminder = dashboard_service.entry_reminder(ctx.session, ctx.actor)
    base: dict[str, Any] = {
        "actor": actor,
        "access": access,
        "entry_reminder": reminder,
        "password_change_required": bool(
            actor is not None and actor.credential and actor.credential.must_change_password
        ),
        "csrf_token": csrf_token(request) if "session" in request.scope else "",
        "nav": navigation(access),
        "unread_notification_count": unread,
        "current_path": request.url.path,
        "flashes": flashes,
        "today": local_today(),
        "errors": [],
        "field_errors": {},
        "form": {},
        "breadcrumbs": [],
    }
    base.update(context or {})
    return templates.TemplateResponse(
        request=request, name=template, context=base, status_code=status_code
    )


def error_context(error: DomainError) -> dict[str, Any]:
    details = error.details or [FieldError(error.code, error.message, error.field)]
    if error.status_code == 403:
        details = [*details, FieldError("access_help", SCOPE_ACCESS_HELP)]
    field_errors: dict[str, list[str]] = {}
    for detail in details:
        if detail.field:
            field_errors.setdefault(detail.field, []).append(detail.message)
    return {"errors": details, "field_errors": field_errors}


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def form_dict(form: FormData) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key in form:
        if key in {"csrf_token", "form_token"}:
            continue
        values = form.getlist(key)
        data[key] = values if key.endswith("_ids") else values[-1]
    return data


def checkbox(form: dict[str, Any], name: str) -> bool:
    return str(form.get(name, "")).lower() in {"on", "true", "1", "yes"}


def safe_page_int(value: Any, *, default: int = 1) -> int:
    text = str(value or "").strip()
    if text.isdigit():
        return max(1, int(text))
    return default


def parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as error:
        raise DomainError("invalid_date", "Dates must use YYYY-MM-DD.") from error


def issue_form_token(session: Session, actor: User, purpose: str) -> str:
    # End any read transaction first, then write in an immediate one (see app.database).
    session.commit()
    token = secrets.token_urlsafe(24)
    with write_intent():
        session.add(FormSubmissionToken(token=token, user_id=actor.id, purpose=purpose))
        session.commit()
    return token


def consume_form_token(session: Session, actor: User, token: Any, purpose: str) -> None:
    """Require the form's one-time token, rejecting resubmission (double click, browser retry)."""
    row = (
        session.scalar(
            select(FormSubmissionToken).where(
                FormSubmissionToken.token == token,
                FormSubmissionToken.user_id == actor.id,
                FormSubmissionToken.purpose == purpose,
            )
        )
        if isinstance(token, str) and token
        else None
    )
    if row is None:
        raise DomainError(
            "form_expired",
            "This form expired or was opened in another session. Check your details and "
            "submit again.",
            status_code=409,
        )
    if row.consumed_at is not None:
        raise DomainError(
            "duplicate_submission",
            "This form was already submitted. Check the saved record before trying again.",
            status_code=409,
        )
    row.consumed_at = utc_now()


def wants_html(request: Request) -> bool:
    if request.url.path.startswith("/api/"):
        return False
    return "text/html" in request.headers.get("accept", "")

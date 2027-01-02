import asyncio
import ipaddress
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from time import perf_counter, sleep
from types import SimpleNamespace
from typing import Annotated, Any
from urllib.parse import quote
from uuid import uuid4

import structlog
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import Response

from alembic.config import Config
from alembic.script import ScriptDirectory
from app.api.v1 import router as api_router
from app.auth.service import admin_usernames, development_admin_was_seeded
from app.config import get_settings
from app.coverage import rendered_templates
from app.database import (
    SessionLocal,
    engine,
    foreign_keys_enabled,
    get_session,
    set_write_intent,
    write_intent,
)
from app.domain.errors import DomainError, FieldError
from app.logging_config import configure_logging
from app.models import RequestLog
from app.models.base import utc_now
from app.permissions.catalog import ADMIN_ACCESS_HELP, ROLE_ACCESS_HELP, SCOPE_ACCESS_HELP
from app.permissions.policy import build_access, current_actor
from app.rate_limit import limiter
from app.routes import (
    admin,
    auth,
    comments,
    dashboard,
    entries,
    followups,
    leaves,
    notifications,
    projects,
    raid,
    search,
)
from app.routes.common import (
    PageContext,
    PasswordChangeRequired,
    SignInRequired,
    navigation,
    page_context,
    render,
    wants_html,
)
from app.services.notifications import unread_count
from app.services.retention import prune_activity
from app.utils.timeutil import local_now, local_today

settings = get_settings()
ROOT = Path(__file__).resolve().parent.parent
configure_logging(settings.log_level)
logger = structlog.get_logger("daily_tracker")

ERROR_MESSAGES: dict[str, str] = {
    "sign_in_required": "Sign in to continue.",
    "session_ended": (
        "You were signed out because your password was reset or your account changed. "
        "Sign in again."
    ),
    "session_expired": "Your session expired. Sign in again.",
    "password_change_required": "You must set a new password before continuing.",
    "forbidden": "Your role does not have access to this feature.",
    "project_out_of_scope": "This project is outside your team or projects.",
    "client_not_allowed": "This device is outside the networks allowed to use Daily Tracker.",
    "csrf_missing": "The page expired. Reload and try again.",
    "csrf_invalid": "The page expired. Reload and try again.",
    "not_found": "The page or record was not found.",
    "internal_error": "Something went wrong. The error was logged; try again or contact support.",
    "integrity_error": "The change conflicts with existing data and was not saved.",
}
TITLES = {
    400: "Bad request",
    401: "Sign-in required",
    403: "Not allowed",
    404: "Not found",
    409: "Conflict",
    413: "Request too large",
    429: "Too many requests",
    422: "Please check your input",
    423: "Account locked",
    500: "Unexpected error",
    503: "Change not saved",
}
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
READ_ONLY_POST_PATHS = frozenset({"/entries/partials/totals"})
SLOW_REQUEST_LOG_MS = 1000
_last_prune: date | None = None


def should_log_request(method: str, path: str, status_code: int, elapsed_ms: float) -> bool:
    """Activity logging is for changes, errors and slow requests, not every read."""
    if path.startswith("/static/") or path == "/health":
        return False
    if path in READ_ONLY_POST_PATHS and status_code < 400 and elapsed_ms < SLOW_REQUEST_LOG_MS:
        return False
    return method not in SAFE_METHODS or status_code >= 400 or elapsed_ms >= SLOW_REQUEST_LOG_MS


def redact_query_string(raw: str) -> str | None:
    """Keep query parameter names only, so search text and identifiers are not stored."""
    if not raw:
        return None
    names: list[str] = []
    for part in raw.split("&"):
        name = part.split("=", 1)[0]
        if name and name not in names:
            names.append(name)
    return ("&".join(names))[:2000] or None


@contextmanager
def _session_scope() -> Iterator[Session]:
    """Yield a session, honoring FastAPI dependency overrides during tests."""
    override = app.dependency_overrides.get(get_session)
    if override is not None:
        with contextmanager(override)() as session:
            yield session
        return
    with SessionLocal() as session:
        yield session


def _prune_activity_log() -> None:
    """Archive and remove request activity past the retention period (at most daily)."""
    global _last_prune
    today = local_today()
    if _last_prune == today:
        return
    _last_prune = today
    try:
        with _session_scope() as session:
            bind = session.get_bind()
            prune_engine = bind if isinstance(bind, Engine) else bind.engine
        prune_activity(prune_engine, settings.activity_retention_days, Path(settings.archive_dir))
    except Exception:
        logger.exception("Activity-log retention failed; it will be retried tomorrow.")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if settings.app_env == "production":
        if (
            len(settings.session_secret.encode("utf-8")) < 32
            or "change-me" in settings.session_secret
        ):
            raise RuntimeError(
                "Production mode requires a strong SESSION_SECRET in the host config."
            )
        with _session_scope() as operational_session:
            if development_admin_was_seeded(operational_session):
                raise RuntimeError(
                    "Production mode cannot use a database with the development Admin bootstrap. "
                    "Create a clean production database and run create-admin."
                )
            admins = admin_usernames(operational_session)
            if len(admins) != 1:
                raise RuntimeError(
                    f"Production mode requires exactly one Admin account; found {len(admins)}."
                )
        # A temporary Admin password is allowed at startup: PasswordChangeRequired limits that
        # signed-in account to /account/password until it chooses a permanent password.
    await run_in_threadpool(_prune_activity_log)
    scheduler = asyncio.create_task(_scheduler_loop())
    try:
        yield
    finally:
        scheduler.cancel()
        with suppress(asyncio.CancelledError):
            await scheduler


def _seconds_until_next_run(hour: int = 2) -> float:
    now = local_now()
    next_run = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if next_run <= now:
        next_run = next_run + timedelta(days=1)
    return (next_run - now).total_seconds()


async def _scheduler_loop() -> None:
    """Run daily maintenance shortly after 02:00 local time."""
    while True:
        await asyncio.sleep(_seconds_until_next_run())
        await run_in_threadpool(_scheduled_maintenance)


def _scheduled_maintenance() -> None:
    """Daily backup plus a health reassessment of active projects."""
    from app import cli
    from app.models import Project
    from app.services import health as health_service

    try:
        cli.create_backup("scheduled")
    except Exception:
        logger.exception("Scheduled backup failed.")
    try:
        from app.services.notifications import prune_read_notifications

        with write_intent(), _session_scope() as session:
            prune_read_notifications(session)
            projects = session.scalars(
                select(Project).where(Project.archived_at.is_(None), Project.status == "active")
            ).all()
            for project in projects:
                health_service.assess_health(
                    session, None, None, project, trigger_source="scheduled"
                )
            session.commit()
    except Exception:
        logger.exception("Scheduled health refresh failed.")


app = FastAPI(
    title="Daily Tracker",
    version="1.0.0",
    lifespan=lifespan,
    # Swagger UI would load from a public CDN, so only the OpenAPI JSON document is served.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.state.limiter = limiter
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="dt_session",
    same_site="lax",
    https_only=settings.app_env == "production",
    max_age=60 * 60 * 12,
)


@app.middleware("http")
async def request_controls(request: Request, call_next: RequestResponseEndpoint) -> Response:
    if request.url.path.startswith("/static/"):
        response = await call_next(request)
        if response.status_code == 200:
            if "v" in request.query_params:
                response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
            elif request.url.path.startswith("/static/vendor/fonts/"):
                response.headers.setdefault("Cache-Control", "public, max-age=2592000")
        return response
    request_id = str(uuid4())
    request.state.request_id = request_id
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    try:
        set_write_intent(request.method not in SAFE_METHODS)
        if _last_prune != local_today() and not request.url.path.startswith("/static/"):
            await run_in_threadpool(_prune_activity_log)
        started = perf_counter()
        response = await _controlled_response(request, call_next, request_id)
        elapsed_ms = (perf_counter() - started) * 1000
        logger.info(
            "http_request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=round(elapsed_ms, 1),
        )
        if should_log_request(request.method, request.url.path, response.status_code, elapsed_ms):
            if response.status_code < 400 and elapsed_ms < SLOW_REQUEST_LOG_MS:
                _queue_request_log(
                    response,
                    _request_log_snapshot(request),
                    response.status_code,
                    elapsed_ms,
                )
            else:
                logged = await run_in_threadpool(
                    _log_request, request, response.status_code, elapsed_ms
                )
                if not logged:
                    response.headers["X-Activity-Log-Error"] = "1"
                    response.set_cookie("dt_activity_log_error", "1", max_age=60, samesite="lax")
        return response
    finally:
        structlog.contextvars.clear_contextvars()


def _request_log_snapshot(request: Request) -> Any:
    """Capture the request fields needed for activity logging after the response is sent."""
    return SimpleNamespace(
        state=SimpleNamespace(
            request_id=getattr(request.state, "request_id", None),
            audit_actor=getattr(request.state, "audit_actor", (None, None, None)),
        ),
        method=request.method,
        url=SimpleNamespace(path=request.url.path, query=request.url.query),
        client=request.client,
        headers={"user-agent": request.headers.get("user-agent", "")},
    )


def _queue_request_log(
    response: Response, log_request: Any, status_code: int, elapsed_ms: float
) -> None:
    """Run successful request logging after the response is sent."""
    existing = response.background

    async def _run() -> None:
        if existing is not None:
            await existing()
        await run_in_threadpool(_log_request, log_request, status_code, elapsed_ms)

    response.background = BackgroundTask(_run)


def _log_request(request: Request, status_code: int, elapsed_ms: float) -> bool:
    actor_id, actor_name, actor_role = getattr(request.state, "audit_actor", (None, None, None))
    for attempt in range(3):
        try:
            with write_intent(), _session_scope() as session:
                session.add(
                    RequestLog(
                        occurred_at=utc_now(),
                        request_id=request.state.request_id,
                        actor_user_id=actor_id,
                        actor_name=actor_name,
                        actor_role=actor_role,
                        method=request.method[:10],
                        path=request.url.path[:500],
                        query_string=redact_query_string(request.url.query),
                        status_code=status_code,
                        duration_ms=round(elapsed_ms),
                        client_ip=request.client.host if request.client else None,
                        user_agent=request.headers.get("user-agent", "")[:200] or None,
                    )
                )
                session.commit()
            return True
        except OperationalError:
            if attempt < 2:
                sleep(0.05 * (attempt + 1))
                continue
            logger.exception(
                "Failed to write the request log request_id=%s", request.state.request_id
            )
            break
        except Exception:
            logger.exception(
                "Failed to write the request log request_id=%s", request.state.request_id
            )
            break
    return False


async def _controlled_response(
    request: Request, call_next: RequestResponseEndpoint, request_id: str
) -> Response:
    content_length = request.headers.get("content-length")
    if (
        content_length
        and content_length.isdigit()
        and int(content_length) > settings.max_request_bytes
    ):
        return JSONResponse(
            status_code=413,
            content={
                "error": {
                    "code": "request_too_large",
                    "message": "Request too large.",
                    "request_id": request_id,
                }
            },
        )
    if request.headers.get("transfer-encoding", "").lower() == "chunked":
        received = 0
        orig_receive = request.receive

        async def _bounded_receive() -> Any:
            nonlocal received
            message = await orig_receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > settings.max_request_bytes:
                    raise ValueError("request_too_large")
            return message

        request._receive = _bounded_receive
    if settings.allowed_client_networks and request.client:
        try:
            client_ip = ipaddress.ip_address(request.client.host)
            allowed = any(
                client_ip in ipaddress.ip_network(network.strip(), strict=False)
                for network in settings.allowed_client_networks.split(",")
                if network.strip()
            )
        except ValueError:
            allowed = False
        if not allowed:
            return _error_response(
                request, 403, "client_not_allowed", ERROR_MESSAGES["client_not_allowed"]
            )
    try:
        response = await call_next(request)
    except Exception:
        logger.exception(
            "Unhandled request error request_id=%s path=%s", request_id, request.url.path
        )
        response = JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": ERROR_MESSAGES["internal_error"],
                    "request_id": request_id,
                }
            },
        )
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; "
        "font-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; "
        "form-action 'self'"
    )
    if settings.app_env == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if not request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    *,
    field: str | None = None,
    details: list[FieldError] | None = None,
    extra: dict[str, Any] | None = None,
) -> Response:
    request_id = getattr(request.state, "request_id", None)
    resolution = (extra or {}).get("resolution")
    if not resolution:
        resolution = {
            "admin_required": ADMIN_ACCESS_HELP,
            "role_required": ROLE_ACCESS_HELP,
            "project_out_of_scope": SCOPE_ACCESS_HELP,
            "entry_out_of_scope": SCOPE_ACCESS_HELP,
            "self_review_forbidden": "Ask a different authorized reviewer to review this entry.",
            "entry_not_editable": "Ask the entry owner to make the change.",
            "client_not_allowed": (
                "Connect from an approved network or ask the Admin which network to use."
            ),
            "sign_in_required": "Sign in at /login.",
            "session_ended": "Sign in again at /login.",
            "password_change_required": "Change your password at /account/password.",
        }.get(code)
    if not resolution and status_code == 403 and code not in {"csrf_missing", "csrf_invalid"}:
        resolution = ROLE_ACCESS_HELP
    if wants_html(request):
        shell: dict[str, Any] = {}
        try:
            with _session_scope() as session:
                actor = current_actor(request, session)
                if actor is not None:
                    access = build_access(request, session, actor)
                    shell = {
                        "actor": actor,
                        "access": access,
                        "nav": navigation(access),
                        "unread_notification_count": unread_count(session, actor.id),
                        "password_change_required": bool(
                            actor.credential and actor.credential.must_change_password
                        ),
                    }
                return render(
                    request,
                    "error.html",
                    {
                        "title": TITLES.get(status_code, "Error"),
                        "message": message,
                        "code": code,
                        "details": details or [],
                        "request_id": request_id,
                        "icon": (
                            "exclamation-octagon" if status_code >= 500 else "exclamation-triangle"
                        ),
                        "resolution": resolution,
                        **shell,
                    },
                    status_code=status_code,
                )
        except Exception:
            logger.exception("Could not build signed-in shell for error page")
        return render(
            request,
            "error.html",
            {
                "title": TITLES.get(status_code, "Error"),
                "message": message,
                "code": code,
                "details": details or [],
                "request_id": request_id,
                "icon": "exclamation-octagon" if status_code >= 500 else "exclamation-triangle",
                "resolution": resolution,
            },
            status_code=status_code,
        )
    return JSONResponse(
        status_code=status_code,
        content=DomainError(
            code,
            message,
            field=field,
            details=details,
            extra={**(extra or {}), **({"resolution": resolution} if resolution else {})},
        ).as_dict(request_id),
    )


def _is_page_request(request: Request) -> bool:
    return not request.url.path.startswith("/api/") and (
        wants_html(request) or request.method == "GET"
    )


@app.exception_handler(SignInRequired)
async def sign_in_required(request: Request, error: SignInRequired) -> Response:
    reason = error.reason
    if reason == "sign_in_required" and request.cookies.get("dt_signed_in"):
        reason = "session_expired"
    if _is_page_request(request):
        target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        notice = {"session_ended": "session_ended", "session_expired": "expired"}.get(reason)
        query = f"next={quote(target, safe='')}" + (f"&reason={notice}" if notice else "")
        login_url = f"/login?{query}"
        if request.headers.get("hx-request") == "true":
            return Response(status_code=204, headers={"HX-Redirect": login_url})
        response = RedirectResponse(login_url, status_code=303)
        if reason == "session_expired":
            response.delete_cookie("dt_signed_in")
        return response
    return _error_response(request, 401, reason, ERROR_MESSAGES[reason])


@app.exception_handler(PasswordChangeRequired)
async def password_change_required(request: Request, _: PasswordChangeRequired) -> Response:
    if _is_page_request(request):
        if request.headers.get("hx-request") == "true":
            return Response(status_code=204, headers={"HX-Redirect": "/account/password"})
        return RedirectResponse("/account/password", status_code=303)
    return _error_response(
        request, 403, "password_change_required", ERROR_MESSAGES["password_change_required"]
    )


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exceeded(request: Request, _exc: RateLimitExceeded) -> Response:
    return _error_response(
        request,
        429,
        "rate_limit_exceeded",
        "Too many requests. Please wait a minute and try again.",
    )


@app.exception_handler(DomainError)
async def domain_error(request: Request, error: DomainError) -> Response:
    extra = error.extra
    if error.status_code == 403 and error.code == "forbidden":
        extra = {"resolution": SCOPE_ACCESS_HELP, **extra}
    return _error_response(
        request,
        error.status_code,
        error.code,
        error.message,
        field=error.field,
        details=error.details,
        extra=extra,
    )


@app.exception_handler(HTTPException)
async def http_error(request: Request, error: HTTPException) -> Response:
    detail: dict[str, Any] = error.detail if isinstance(error.detail, dict) else {}
    code = str(
        detail.get("code")
        or {404: "not_found", 405: "method_not_allowed"}.get(error.status_code, "error")
    )
    if code in {"sign_in_required", "session_ended"} and _is_page_request(request):
        return RedirectResponse("/login", status_code=303)
    message = str(
        detail.get("message")
        or ERROR_MESSAGES.get(code)
        or (error.detail if isinstance(error.detail, str) else "Request failed.")
    )
    extra = {key: value for key, value in detail.items() if key not in {"code", "message"}}
    return _error_response(request, error.status_code, code, message, extra=extra)


@app.exception_handler(StarletteHTTPException)
async def starlette_http_error(request: Request, error: StarletteHTTPException) -> Response:
    """The router raises Starlette's HTTPException for unknown paths, so render it like the rest."""
    return await http_error(
        request, HTTPException(status_code=error.status_code, detail=error.detail)
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError) -> Response:
    errors = error.errors()
    if errors and all(str(item.get("loc", ("",))[0]) == "path" for item in errors):
        # A non-numeric or malformed path segment is a missing page, not invalid input.
        return _error_response(request, 404, "not_found", ERROR_MESSAGES["not_found"])
    details = [
        FieldError(
            "validation_error",
            (
                "This address is not valid."
                if item.get("type") in {"int_parsing", "int_type", "float_parsing"}
                else str(item.get("msg", "Invalid value"))
            ),
            ".".join(str(part) for part in item.get("loc", ()) if part not in ("body", "query")),
        )
        for item in error.errors()
    ]
    return _error_response(
        request,
        422,
        "validation_error",
        "Some values are not valid.",
        field=details[0].field if details else None,
        details=details,
    )


def _is_audit_insert_error(error: DBAPIError) -> bool:
    statement = (error.statement or "").lstrip().lower()
    return statement.startswith("insert into audit_events")


async def _not_saved(request: Request, error: DBAPIError) -> Response:
    """The database rejected the write and the transaction was rolled back: nothing was saved."""
    logger.error(
        "Write not saved request_id=%s: %s",
        getattr(request.state, "request_id", None),
        error.orig,
    )
    if request.url.path == "/admin/backups":
        return _error_response(
            request,
            503,
            "backup_record_not_saved",
            "The backup's audit record was not saved; a backup file may have been created.",
            extra={"resolution": "Check the backup list before trying again."},
        )
    message = (
        "The change and its audit record were not saved."
        if _is_audit_insert_error(error)
        else "The change was not saved because the database was busy or unavailable."
    )
    if wants_html(request) and request.method == "POST":
        form = await request.form()
        fields = [(key, value) for key, value in form.multi_items() if isinstance(value, str)]
        # Never echo passwords back into a page; those forms are re-entered by the user.
        if any("password" in key for key, _ in fields):
            fields = []
        return render(
            request,
            "audit_retry.html",
            {
                "message": message,
                "retry_action": str(request.url.path)
                + (f"?{request.url.query}" if request.url.query else ""),
                "retry_fields": fields,
                "request_id": getattr(request.state, "request_id", None),
            },
            status_code=503,
        )
    return _error_response(
        request,
        503,
        "not_saved",
        message,
        extra={"resolution": "Nothing was saved. Try again."},
    )


@app.exception_handler(IntegrityError)
async def integrity_error(request: Request, error: IntegrityError) -> Response:
    if _is_audit_insert_error(error):
        return await _not_saved(request, error)
    logger.warning(
        "Integrity error request_id=%s: %s", getattr(request.state, "request_id", None), error.orig
    )
    return _error_response(request, 409, "integrity_error", ERROR_MESSAGES["integrity_error"])


@app.exception_handler(DBAPIError)
async def database_error(request: Request, error: DBAPIError) -> Response:
    if request.method not in SAFE_METHODS:
        return await _not_saved(request, error)
    logger.exception("Database error request_id=%s", getattr(request.state, "request_id", None))
    return _error_response(request, 500, "internal_error", ERROR_MESSAGES["internal_error"])


@app.exception_handler(Exception)
async def unhandled_error(request: Request, error: Exception) -> Response:
    logger.exception(
        "Unhandled application error request_id=%s path=%s",
        getattr(request.state, "request_id", "unavailable"),
        request.url.path,
        exc_info=error,
    )
    return _error_response(request, 500, "internal_error", ERROR_MESSAGES["internal_error"])


if settings.app_env != "production":

    @app.get("/__coverage/templates", include_in_schema=False)
    def _coverage_templates() -> JSONResponse:
        return JSONResponse({"templates": rendered_templates()})


app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")
for module in (
    auth,
    dashboard,
    entries,
    followups,
    leaves,
    search,
    projects,
    raid,
    admin,
    comments,
    notifications,
):
    app.include_router(module.router)
app.include_router(api_router)


@app.get("/api/openapi.json", include_in_schema=False)
def openapi_schema(_ctx: Annotated[PageContext, Depends(page_context)]) -> JSONResponse:
    return JSONResponse(app.openapi())


@lru_cache(maxsize=1)
def _alembic_head() -> str | None:
    alembic_cfg = Config(str(ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(ROOT / "alembic"))
    return ScriptDirectory.from_config(alembic_cfg).get_current_head()


@app.get("/health", name="health", include_in_schema=False)
def health() -> JSONResponse:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            current = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one_or_none()
        migrated = current == _alembic_head()
        enabled = foreign_keys_enabled()
        status = "ok" if migrated and enabled else "not_ready"
        return JSONResponse(
            status_code=200 if status == "ok" else 503,
            content={"status": status},
        )
    except Exception:
        logger.exception("Health check failed")
        return JSONResponse(status_code=503, content={"status": "not_ready"})


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> RedirectResponse:
    return RedirectResponse("/static/favicon.svg", status_code=302)

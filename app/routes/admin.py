from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from app.auth import service as accounts
from app.config import get_settings
from app.domain.errors import DomainError, check_version
from app.models import (
    AuditEvent,
    DailyEntry,
    NonWorkingDay,
    PasswordResetRequest,
    Permission,
    Project,
    ProjectHealthHistory,
    ProjectProgressSnapshot,
    ProjectRequest,
    ProjectWorkEntry,
    RequestLog,
    Role,
    RolePermission,
    RoleRequest,
    Team,
    TestMetricEntry,
    User,
    UserTeamAssignment,
)
from app.permissions.catalog import (
    PERMISSIONS,
    PRIVILEGED_ROLE,
    ROLE_NAMES,
    SCOPE_RANK,
)
from app.routes.common import (
    PageContext,
    checkbox,
    error_context,
    flash,
    form_context,
    form_dict,
    page_context,
    parse_date,
    redirect,
    render,
    safe_page_int,
)
from app.schemas.common import parse
from app.services import admin as admin_service
from app.services import app_settings
from app.services.audit import record
from app.services.lookups import LOOKUP_MODELS
from app.services.search import Page
from app.utils.timeutil import display_zone, local_today, utc_now

router = APIRouter()


def _crumbs(*items: tuple[str, str | None]) -> list[tuple[str, str | None]]:
    return [("Administration", "/admin"), *items]


@router.get("/admin", name="admin")
def admin_index(ctx: PageContext = Depends(page_context)) -> Response:
    codes = (
        "admin.users",
        "admin.roles",
        "admin.lookups",
        "admin.settings",
        "admin.backup",
    )
    if not any(ctx.access.can(code) for code in codes):
        ctx.access.require("admin.users")
    pending_users = (
        ctx.session.scalar(
            select(func.count()).where(User.is_system.is_(False), User.account_status == "pending")
        )
        or 0
    )
    pending_resets = (
        ctx.session.scalar(select(func.count()).where(PasswordResetRequest.status == "pending"))
        or 0
    )
    pending_project_requests = (
        ctx.session.scalar(select(func.count()).where(ProjectRequest.status == "pending")) or 0
    )
    pending_role_requests = (
        ctx.session.scalar(select(func.count()).where(RoleRequest.status == "pending")) or 0
    )
    return render(
        ctx,
        "admin/index.html",
        {
            "pending_users": int(pending_users),
            "pending_resets": int(pending_resets),
            "pending_project_requests": int(pending_project_requests),
            "pending_role_requests": int(pending_role_requests),
            "breadcrumbs": [("Administration", None)],
        },
    )


# --- users ----------------------------------------------------------------------------------

USER_STATUS_FILTERS = ("pending", "active", "deactivated", "rejected")


def _active_team_names(ctx: PageContext, user_ids: list[int] | None = None) -> dict[int, list[str]]:
    stmt = (
        select(UserTeamAssignment.user_id, Team.name)
        .join(Team, Team.id == UserTeamAssignment.team_id)
        .where(UserTeamAssignment.end_date.is_(None))
        .order_by(UserTeamAssignment.is_primary.desc(), Team.name)
    )
    if user_ids is not None:
        stmt = stmt.where(UserTeamAssignment.user_id.in_(user_ids))
    mapping: dict[int, list[str]] = {}
    for uid, team_name in ctx.session.execute(stmt).all():
        mapping.setdefault(uid, []).append(team_name)
    return mapping


def _user_page(
    ctx: PageContext,
    form: dict[str, Any],
    user: User | None,
    errors: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    user_teams = _active_team_names(ctx, [user.id]).get(user.id, []) if user else []
    return render(
        ctx,
        "admin/user_form.html",
        {
            "form": form,
            "user": user,
            "user_teams": user_teams,
            "role_options": admin_service.assignable_role_options(ctx.session),
            "is_admin_account": user is not None
            and any(role.code == PRIVILEGED_ROLE for role in user.roles),
            "is_self": user is not None and user.id == ctx.actor.id,
            "locked": bool(user and user.credential and accounts.is_locked(user.credential)),
            "breadcrumbs": _crumbs(
                ("Users", "/admin/users"), (user.display_name if user else "New user", None)
            ),
            **(errors or {}),
        },
        status_code=status_code,
    )


def _user_form(user: User) -> dict[str, Any]:
    return {
        "display_name": user.display_name,
        "email": user.email or "",
        "role_code": next((role.code for role in user.roles), ""),
        "standard_daily_hours": (
            f"{user.standard_daily_hours_min / 60:g}"
            if user.standard_daily_hours_min is not None
            else ""
        ),
        "version": user.version,
    }


def _load_user(ctx: PageContext, user_id: int) -> User:
    ctx.access.require("admin.users")
    user = ctx.session.get(User, user_id)
    if user is None or user.is_system:
        raise DomainError("not_found", "User not found.", status_code=404)
    return user


@router.get("/admin/users", name="admin_users")
def admin_users(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("admin.users")
    status = ctx.request.query_params.get("status", "")
    q = ctx.request.query_params.get("q", "").strip()
    statement = (
        select(User)
        .options(selectinload(User.roles), selectinload(User.credential))
        .where(User.is_system.is_(False))
    )
    if status in USER_STATUS_FILTERS:
        statement = statement.where(User.account_status == status)
    if q:
        pattern = f"%{q}%"
        statement = statement.where(
            or_(
                User.display_name.ilike(pattern),
                User.email.ilike(pattern),
                User.username.ilike(pattern),
            )
        )
    users = ctx.session.scalars(
        statement.order_by((User.account_status != "pending"), User.display_name)
    ).all()
    team_names = _active_team_names(ctx)
    pending_resets = ctx.session.scalars(
        select(PasswordResetRequest)
        .options(selectinload(PasswordResetRequest.user))
        .where(PasswordResetRequest.status == "pending")
        .order_by(PasswordResetRequest.requested_at.asc())
    ).all()
    counts: dict[str, int] = {
        status_key: count
        for status_key, count in ctx.session.execute(
            select(User.account_status, func.count())
            .where(User.is_system.is_(False))
            .group_by(User.account_status)
        ).all()
    }
    return render(
        ctx,
        "admin/users.html",
        {
            "users": users,
            "team_names": team_names,
            "pending_resets": pending_resets,
            "status": status,
            "q": q,
            "statuses": USER_STATUS_FILTERS,
            "counts": counts,
            "role_names": ROLE_NAMES,
            "is_locked": lambda user: bool(user.credential and accounts.is_locked(user.credential)),
            "breadcrumbs": _crumbs(("Users", None)),
        },
    )


@router.post("/admin/password-resets/{request_id}/approve", name="admin_password_reset_approve")
def admin_password_reset_approve(
    request_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    ctx.access.require("admin.users")
    reset_req = ctx.session.get(PasswordResetRequest, request_id)
    if reset_req is None:
        raise DomainError("not_found", "Password reset request not found.", status_code=404)
    if reset_req.status != "pending":
        flash(ctx.request, "That password reset request has already been handled.", "warning")
        return redirect("/admin/users")
    password = accounts.issue_temporary_password(
        ctx.session, ctx.request, ctx.actor, reset_req.user
    )
    reset_req.status = "approved"
    reset_req.reviewed_by_id = ctx.actor.id
    reset_req.reviewed_at = utc_now()
    ctx.session.commit()
    return _temporary_password_page(ctx, reset_req.user, password)


@router.post("/admin/password-resets/{request_id}/reject", name="admin_password_reset_reject")
def admin_password_reset_reject(
    request_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    ctx.access.require("admin.users")
    reset_req = ctx.session.get(PasswordResetRequest, request_id)
    if reset_req is None:
        raise DomainError("not_found", "Password reset request not found.", status_code=404)
    if reset_req.status == "pending":
        reset_req.status = "rejected"
        reset_req.reviewed_by_id = ctx.actor.id
        reset_req.reviewed_at = utc_now()
        record(
            ctx.session,
            ctx.request,
            actor=ctx.actor,
            entity_type="user",
            entity_id=reset_req.user_id,
            action="password_reset_rejected",
        )
        ctx.session.commit()
        flash(ctx.request, f"Password reset request for {reset_req.user.display_name} rejected.")
    return redirect("/admin/users")


@router.get("/admin/users/new", name="admin_user_new")
def admin_user_new(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("admin.users")
    return _user_page(ctx, {"role_code": "engineer"}, None)


@router.get("/admin/users/{user_id}", name="admin_user_edit")
def admin_user_edit(user_id: int, ctx: PageContext = Depends(page_context)) -> Response:
    user = _load_user(ctx, user_id)
    return _user_page(ctx, _user_form(user), user)


def _temporary_password_page(ctx: PageContext, user: User, password: str) -> Response:
    return render(
        ctx,
        "temp_password.html",
        {
            "user": user,
            "password": password,
            "breadcrumbs": _crumbs(("Users", "/admin/users"), (user.display_name, None)),
        },
    )


@router.post("/admin/users", name="admin_user_create")
@router.post("/admin/users/{user_id}", name="admin_user_update")
async def admin_user_save(
    ctx: PageContext = Depends(form_context), user_id: int | None = None
) -> Response:
    ctx.access.require("admin.users")
    user = _load_user(ctx, user_id) if user_id else None
    form = form_dict(await ctx.request.form())
    try:
        saved = admin_service.save_user(
            ctx.session, ctx.request, ctx.actor, parse(admin_service.UserInput, form), user
        )
        password = (
            accounts.issue_temporary_password(ctx.session, ctx.request, ctx.actor, saved)
            if user is None
            else None
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _user_page(ctx, form, user, error_context(error), error.status_code)
    if password is not None:
        return _temporary_password_page(ctx, saved, password)
    flash(ctx.request, "User saved.")
    return redirect(f"/admin/users/{saved.id}")


@router.post("/admin/users/{user_id}/status", name="admin_user_status")
async def admin_user_status(user_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    user = _load_user(ctx, user_id)
    form = form_dict(await ctx.request.form())
    action = str(form.get("action", ""))
    try:
        admin_service.change_status(
            ctx.session,
            ctx.request,
            ctx.actor,
            user,
            action,
            role_code=str(form.get("role_code") or "") or None,
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _user_page(ctx, _user_form(user), user, error_context(error), error.status_code)
    flash(ctx.request, f"{user.display_name}: account {user.account_status}.")
    return redirect(f"/admin/users/{user.id}")


@router.post("/admin/users/{user_id}/role", name="admin_user_role")
async def admin_user_role(user_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    user = _load_user(ctx, user_id)
    form = form_dict(await ctx.request.form())
    try:
        check_version(user.version, int(form["version"]) if form.get("version") else None)
        admin_service.set_role(
            ctx.session, ctx.request, ctx.actor, user, str(form.get("role_code", ""))
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _user_page(ctx, _user_form(user), user, error_context(error), error.status_code)
    flash(ctx.request, f"{user.display_name} is now {user.job_title}.")
    return redirect(f"/admin/users/{user.id}")


@router.post("/admin/users/{user_id}/unlock", name="admin_user_unlock")
async def admin_user_unlock(user_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    user = _load_user(ctx, user_id)
    accounts.unlock(ctx.session, ctx.request, ctx.actor, user)
    ctx.session.commit()
    flash(ctx.request, f"{user.display_name} can sign in again.")
    return redirect(f"/admin/users/{user.id}")


@router.post("/admin/users/{user_id}/temporary-password", name="admin_user_password")
async def admin_user_password(user_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    user = _load_user(ctx, user_id)
    if user.id == ctx.actor.id:
        return _user_page(
            ctx,
            _user_form(user),
            user,
            error_context(
                DomainError(
                    "self_protected",
                    "Use Change password for your own account.",
                    status_code=409,
                )
            ),
            409,
        )
    password = accounts.issue_temporary_password(ctx.session, ctx.request, ctx.actor, user)
    ctx.session.commit()
    return _temporary_password_page(ctx, user, password)


# --- roles ----------------------------------------------------------------------------------


@router.get("/admin/roles", name="admin_roles")
def admin_roles(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("admin.roles")
    roles = ctx.session.scalars(select(Role).order_by(Role.id)).all()
    grants = {
        (role_id, code): scope
        for role_id, code, scope in ctx.session.execute(
            select(RolePermission.role_id, Permission.code, RolePermission.scope).join(
                Permission, Permission.id == RolePermission.permission_id
            )
        ).all()
    }
    role_requests = ctx.session.scalars(
        select(RoleRequest)
        .options(selectinload(RoleRequest.requested_by), selectinload(RoleRequest.reviewed_by))
        .order_by((RoleRequest.status != "pending"), RoleRequest.created_at.desc())
    ).all()
    default_role_id = next(
        (role.id for role in roles if role.code == "engineer"),
        roles[0].id if roles else 0,
    )
    scope_descriptions = {
        "own": "Only records created by or assigned to the user.",
        "project": "Records inside projects the user is assigned to.",
        "team": "Records belonging to teams the user leads or manages.",
        "all": "All records across the entire organization.",
    }
    return render(
        ctx,
        "admin/roles.html",
        {
            "roles": roles,
            "default_role_id": default_role_id,
            "permissions": PERMISSIONS,
            "grants": grants,
            "scopes": list(SCOPE_RANK),
            "scope_descriptions": scope_descriptions,
            "privileged": PRIVILEGED_ROLE,
            "role_requests": role_requests,
            "breadcrumbs": _crumbs(("Roles and permissions", None)),
        },
    )


@router.post("/admin/role-requests/{request_id}/approve", name="admin_role_request_approve")
async def admin_role_request_approve(
    request_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    ctx.access.require("admin.roles")
    role_request = ctx.session.get(RoleRequest, request_id)
    if role_request is None:
        raise DomainError("not_found", "Role request not found.", status_code=404)
    form = form_dict(await ctx.request.form())
    try:
        role = admin_service.approve_role_request(
            ctx.session, ctx.request, ctx.actor, role_request, form.get("review_notes")
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "danger")
        return redirect("/admin/roles")
    flash(ctx.request, f"Role '{role.name}' approved and created.")
    return redirect("/admin/roles")


@router.post("/admin/role-requests/{request_id}/reject", name="admin_role_request_reject")
async def admin_role_request_reject(
    request_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    ctx.access.require("admin.roles")
    role_request = ctx.session.get(RoleRequest, request_id)
    if role_request is None:
        raise DomainError("not_found", "Role request not found.", status_code=404)
    form = form_dict(await ctx.request.form())
    try:
        admin_service.reject_role_request(
            ctx.session, ctx.request, ctx.actor, role_request, form.get("review_notes")
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "danger")
        return redirect("/admin/roles")
    flash(ctx.request, f"Role request '{role_request.name}' rejected.")
    return redirect("/admin/roles")


def _role_request_page(
    ctx: PageContext,
    form: dict[str, Any] | None = None,
    errors: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    statement = select(RoleRequest).options(
        selectinload(RoleRequest.requested_by), selectinload(RoleRequest.reviewed_by)
    )
    if not ctx.access.can("admin.roles"):
        statement = statement.where(RoleRequest.requested_by_id == ctx.actor.id)
    requests = list(ctx.session.scalars(statement.order_by(RoleRequest.created_at.desc())).all())
    view = ctx.request.query_params.get("view", "all")
    if view == "pending":
        requests = [item for item in requests if item.status == "pending"]
    elif view == "resolved":
        requests = [item for item in requests if item.status != "pending"]
    return render(
        ctx,
        "role_request.html",
        {
            "view": view,
            "form": form or {},
            "permissions": {
                code: desc for code, (desc, admin_only) in PERMISSIONS.items() if not admin_only
            },
            "scopes": list(SCOPE_RANK),
            "role_requests": requests,
            "breadcrumbs": [("Request New Role", None)],
            **(errors or {}),
        },
        status_code=status_code,
    )


@router.get("/roles/request", name="role_request_form")
def role_request_form(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("role.request")
    return _role_request_page(ctx)


@router.post("/roles/request", name="role_request_submit")
async def role_request_submit(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("role.request")
    form = form_dict(await ctx.request.form())
    grants = {
        code: str(form[f"scope_{code}"])
        for code, (_, admin_only) in PERMISSIONS.items()
        if not admin_only and form.get(f"scope_{code}")
    }
    try:
        role_request = admin_service.create_role_request(
            ctx.session,
            ctx.request,
            ctx.actor,
            name=str(form.get("name", "")),
            code=str(form.get("code", "")) or None,
            description=str(form.get("description", "")) or None,
            grants=grants,
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _role_request_page(
            ctx, form, errors=error_context(error), status_code=error.status_code
        )
    flash(ctx.request, f"Role request '{role_request.name}' submitted for Admin approval.")
    return redirect("/roles/request")


@router.post("/admin/roles/{role_id}", name="admin_role_update")
async def admin_role_update(role_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("admin.roles")
    role = ctx.session.get(Role, role_id)
    if role is None:
        raise DomainError("not_found", "Role not found.", status_code=404)
    form = form_dict(await ctx.request.form())
    grants = {code: str(form[f"scope_{code}"]) for code in PERMISSIONS if form.get(f"scope_{code}")}
    admin_service.set_role_grants(ctx.session, ctx.request, ctx.actor, role, grants)
    ctx.session.commit()
    flash(ctx.request, f"Permissions for {role.name} saved.")
    return redirect("/admin/roles")


# --- lookups --------------------------------------------------------------------------------


LOOKUP_META: dict[str, dict[str, str]] = {
    "activity-types": {
        "title": "Activity types",
        "where_used": (
            "Shown in the Activity type dropdown on New/Edit Daily Entry work rows "
            "and in Activity Search filters."
        ),
        "tip": (
            "When 'Testing' is checked, choosing that activity automatically opens "
            "the Test metrics panel on the Daily Entry form."
        ),
        "usage_help": "Number of project work rows currently referencing this activity type.",
    },
    "testing-categories": {
        "title": "Testing categories",
        "where_used": (
            "Shown inside the Test metrics panel (UI, API, Integration, etc.), "
            "Activity Search, and dashboard/project test charts."
        ),
        "tip": ("Keep labels short so they fit cleanly in charts and mobile test-metrics tables."),
        "usage_help": "Number of test-metric rows currently referencing this category.",
    },
    "job-functions": {
        "title": "Job functions",
        "where_used": ("Shown in the Role / Job function dropdown on each Daily Entry."),
        "tip": (
            "Job functions record the capacity role performed that day — they are "
            "independent from a user's login permission Role in Users / Roles."
        ),
        "usage_help": "Number of daily entries currently saved with this job function label.",
    },
}


def _lookup_usage_counts(ctx: PageContext, table: str, items: list[Any]) -> dict[int, int]:
    if table == "activity-types":
        return {
            int(item_id): int(count)
            for item_id, count in ctx.session.execute(
                select(ProjectWorkEntry.activity_type_id, func.count()).group_by(
                    ProjectWorkEntry.activity_type_id
                )
            ).all()
        }
    if table == "testing-categories":
        return {
            int(item_id): int(count)
            for item_id, count in ctx.session.execute(
                select(TestMetricEntry.testing_category_id, func.count()).group_by(
                    TestMetricEntry.testing_category_id
                )
            ).all()
        }
    by_label = {
        str(label): int(count)
        for label, count in ctx.session.execute(
            select(DailyEntry.job_function, func.count()).group_by(DailyEntry.job_function)
        ).all()
    }
    return {int(item.id): by_label.get(str(item.label), 0) for item in items}


def _lookup_page(
    ctx: PageContext, table: str, child: dict[str, Any] | None = None, status_code: int = 200
) -> Response:
    model = LOOKUP_MODELS[table]
    all_items = list(
        ctx.session.scalars(select(model).order_by(model.sort_order, model.label)).all()
    )
    show = ctx.request.query_params.get("show", "all")
    if show not in {"active", "inactive", "all"}:
        show = "all"
    q = ctx.request.query_params.get("q", "").strip()
    needle = q.lower()
    items = [
        item
        for item in all_items
        if (
            show == "all"
            or (show == "active" and item.is_active)
            or (show == "inactive" and not item.is_active)
        )
        and (
            not needle
            or needle in str(item.code).lower()
            or needle in str(item.label).lower()
            or needle in str(item.description or "").lower()
        )
    ]
    active_count = sum(1 for item in all_items if item.is_active)
    meta = LOOKUP_META[table]
    return render(
        ctx,
        "admin/lookups.html",
        {
            "table": table,
            "meta": meta,
            "lookup_meta": LOOKUP_META,
            "items": items,
            "total_items": len(all_items),
            "active_count": active_count,
            "inactive_count": len(all_items) - active_count,
            "show": show,
            "q": q,
            "usage_counts": _lookup_usage_counts(ctx, table, all_items),
            "tables": LOOKUP_MODELS,
            "child": child or {},
            "has_testing": table == "activity-types",
            "breadcrumbs": _crumbs(
                ("Lookup values", "/admin/lookups/activity-types"), (meta["title"], None)
            ),
        },
        status_code=status_code,
    )


@router.get("/admin/lookups")
def lookups_index() -> Response:
    return redirect("/admin/lookups/activity-types")


@router.get("/admin/lookups/{table}", name="admin_lookups")
def admin_lookups(table: str, ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("admin.lookups")
    if table not in LOOKUP_MODELS:
        raise DomainError("not_found", "Unknown lookup table.", status_code=404)
    return _lookup_page(ctx, table)


@router.post("/admin/lookups/{table}", name="admin_lookup_create")
@router.post("/admin/lookups/{table}/{item_id}", name="admin_lookup_update")
async def admin_lookup_save(
    table: str, ctx: PageContext = Depends(form_context), item_id: int | None = None
) -> Response:
    ctx.access.require("admin.lookups")
    if table not in LOOKUP_MODELS:
        raise DomainError("not_found", "Unknown lookup table.", status_code=404)
    model = LOOKUP_MODELS[table]
    item = ctx.session.get(model, item_id) if item_id else None
    form = form_dict(await ctx.request.form())
    form["is_active"] = checkbox(form, "is_active")
    form["is_testing"] = checkbox(form, "is_testing")
    try:
        admin_service.save_lookup(
            ctx.session, ctx.request, ctx.actor, model, parse(admin_service.LookupInput, form), item
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _lookup_page(
            ctx,
            table,
            {"item_id": item_id, "form": form, **error_context(error)},
            error.status_code,
        )
    flash(ctx.request, "Lookup value saved.")
    return redirect(f"/admin/lookups/{table}")


# --- settings -------------------------------------------------------------------------------


@router.get("/admin/settings", name="admin_settings")
def admin_settings(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("admin.settings")
    return _settings_page(ctx)


def _settings_page(
    ctx: PageContext,
    errors: dict[str, Any] | None = None,
    form: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    values = app_settings.load(ctx.session).values
    return render(
        ctx,
        "admin/settings.html",
        {
            "specs": app_settings.SPECS,
            "spec_groups": app_settings.grouped_specs(),
            "group_descriptions": app_settings.GROUP_DESCRIPTIONS,
            "values": values,
            "form": form or {},
            "breadcrumbs": _crumbs(("Application settings", None)),
            **(errors or {}),
        },
        status_code=status_code,
    )


@router.post("/admin/settings", name="admin_settings_save")
async def admin_settings_save(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("admin.settings")
    form_data = await ctx.request.form()
    form: dict[str, Any] = form_dict(form_data)
    current = app_settings.load(ctx.session).values
    changed = 0
    try:
        for key, spec in app_settings.SPECS.items():
            if spec.kind == "boolean":
                raw = "true" if checkbox(form, key) else "false"
            elif spec.kind in {"list", "status_list"}:
                if key not in form_data and f"_has_{key}" not in form_data:
                    continue
                selected = [str(v) for v in form_data.getlist(key)]
                form[key] = selected
                raw = ",".join(selected)
            elif key in form:
                raw = str(form[key])
            else:
                continue
            if spec.kind in {"list", "status_list"}:
                compare = ",".join(str(v) for v in current[key])
            elif spec.kind == "boolean":
                compare = "true" if current[key] else "false"
            else:
                compare = str(current[key])
            if raw.strip() == compare:
                continue
            previous, new = app_settings.update(ctx.session, ctx.actor, key, raw)
            if previous != new:
                changed += 1
                record(
                    ctx.session,
                    ctx.request,
                    actor=ctx.actor,
                    entity_type="app_setting",
                    entity_id=None,
                    action="settings_change",
                    previous_values={key: previous},
                    new_values={key: new},
                )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _settings_page(ctx, error_context(error), form, error.status_code)
    flash(ctx.request, f"{changed} setting(s) updated." if changed else "No changes.")
    return redirect("/admin/settings")


@router.get("/admin/calendar", name="admin_calendar")
def admin_calendar(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("admin.settings")
    return _calendar_page(ctx)


def _calendar_page(
    ctx: PageContext,
    errors: dict[str, Any] | None = None,
    form: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    days = ctx.session.scalars(
        select(NonWorkingDay).order_by(NonWorkingDay.work_date, NonWorkingDay.label)
    ).all()
    return render(
        ctx,
        "admin/calendar.html",
        {
            "days": days,
            "today": local_today(),
            "form": form or {},
            "breadcrumbs": _crumbs(("Work calendar", None)),
            **(errors or {}),
        },
        status_code=status_code,
    )


@router.post("/admin/calendar", name="admin_calendar_create")
async def admin_calendar_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("admin.settings")
    form = form_dict(await ctx.request.form())
    work_date = parse_date(form.get("work_date"))
    holiday_label = " ".join(str(form.get("label", "")).split())
    try:
        if work_date is None:
            raise DomainError("calendar_date_required", "Choose a valid date.", field="work_date")
        if not holiday_label:
            raise DomainError("calendar_label_required", "Enter a holiday name.", field="label")
        if len(holiday_label) > 120:
            raise DomainError(
                "calendar_label_too_long", "Use at most 120 characters.", field="label"
            )
        if (
            ctx.session.scalar(select(NonWorkingDay.id).where(NonWorkingDay.work_date == work_date))
            is not None
        ):
            raise DomainError(
                "calendar_date_exists", "A holiday is already set for this date.", field="work_date"
            )
        item = NonWorkingDay(work_date=work_date, label=holiday_label)
        ctx.session.add(item)
        ctx.session.flush()
        record(
            ctx.session,
            ctx.request,
            actor=ctx.actor,
            entity_type="non_working_day",
            entity_id=item.id,
            action="calendar_day_create",
            new_values={"work_date": work_date.isoformat(), "label": holiday_label},
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _calendar_page(ctx, error_context(error), form, error.status_code)
    flash(ctx.request, f"{holiday_label} added to the shared work calendar.")
    return redirect("/admin/calendar")


@router.post("/admin/calendar/{day_id}/delete", name="admin_calendar_delete")
def admin_calendar_delete(day_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("admin.settings")
    item = ctx.session.get(NonWorkingDay, day_id)
    if item is None:
        raise DomainError(
            "calendar_day_not_found", "That calendar date no longer exists.", status_code=404
        )
    previous = {"work_date": item.work_date.isoformat(), "label": item.label}
    ctx.session.delete(item)
    record(
        ctx.session,
        ctx.request,
        actor=ctx.actor,
        entity_type="non_working_day",
        entity_id=item.id,
        action="calendar_day_delete",
        previous_values=previous,
    )
    ctx.session.commit()
    flash(ctx.request, f"{item.label} removed from the shared work calendar.")
    return redirect("/admin/calendar")


# --- backups --------------------------------------------------------------------------------


@router.get("/admin/backups", name="admin_backups")
def admin_backups(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("admin.backup")
    directory = Path(get_settings().backup_dir)
    files = (
        sorted(directory.glob("*.db"), key=lambda path: path.stat().st_mtime, reverse=True)
        if directory.exists()
        else []
    )
    backups = [
        {
            "name": f.name,
            "size": f.stat().st_size,
            "modified": datetime.fromtimestamp(f.stat().st_mtime, tz=display_zone()),
        }
        for f in files[:50]
    ]
    return render(
        ctx,
        "admin/backups.html",
        {"backups": backups, "directory": directory, "breadcrumbs": _crumbs(("Backups", None))},
    )


@router.post("/admin/backups", name="admin_backup_create")
async def admin_backup_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("admin.backup")
    from app.cli import create_backup

    ctx.session.rollback()
    destination = create_backup()
    record(
        ctx.session,
        ctx.request,
        actor=ctx.actor,
        entity_type="database",
        entity_id=None,
        action="backup",
        new_values={"file": destination.name},
    )
    ctx.session.commit()
    flash(ctx.request, f"Backup created: {destination.name}")
    return redirect("/admin/backups")


# --- capacity (managers) --------------------------------------------------------------------


@router.get("/capacity", name="capacity")
def capacity_page(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("capacity.manage")
    users = ctx.session.scalars(
        select(User)
        .where(
            User.is_active.is_(True),
            User.is_system.is_(False),
            ctx.access.user_condition("capacity.manage"),
        )
        .order_by(User.display_name)
    ).all()
    standard = app_settings.load(ctx.session).standard_workday_hours
    return render(
        ctx,
        "capacity.html",
        {"users": users, "standard": standard, "breadcrumbs": [("Team capacity", None)]},
    )


@router.post("/capacity/{user_id}", name="capacity_update")
async def capacity_update(user_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("capacity.manage")
    allowed = ctx.session.scalar(
        select(User.id).where(User.id == user_id, ctx.access.user_condition("capacity.manage"))
    )
    user = ctx.session.get(User, user_id) if allowed else None
    if user is None:
        raise DomainError("forbidden", "This user is outside your scope.", status_code=403)
    form = form_dict(await ctx.request.form())
    raw = str(form.get("standard_daily_hours") or "").strip()
    try:
        if raw == "":
            minutes = None
        else:
            parsed = Decimal(raw)
            if not parsed.is_finite():
                raise InvalidOperation("non-finite")
            minutes = int(parsed * 60)
    except (ValueError, InvalidOperation) as error:
        raise DomainError("invalid_number", "Enter hours as a number.") from error
    if minutes is not None and not 30 <= minutes <= 1440:
        raise DomainError("invalid_number", "Hours must be at least 0.5 and at most 24.")
    previous = user.standard_daily_hours_min
    user.standard_daily_hours_min = minutes
    user.version += 1
    record(
        ctx.session,
        ctx.request,
        actor=ctx.actor,
        entity_type="user",
        entity_id=user.id,
        action="update",
        previous_values={"standard_daily_hours_min": previous},
        new_values={"standard_daily_hours_min": minutes},
    )
    ctx.session.commit()
    flash(ctx.request, f"Standard hours updated for {user.display_name}.")
    return redirect("/capacity")


# --- audit ----------------------------------------------------------------------------------


@router.get("/audit", name="audit")
def audit_page(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("audit.view")
    params = ctx.request.query_params
    tab = "requests" if params.get("tab") == "requests" else "changes"
    model: Any = RequestLog if tab == "requests" else AuditEvent
    statement = select(model).where(ctx.access.audit_condition(model.actor_user_id))
    errors: dict[str, Any] = {}
    try:
        start = parse_date(params.get("start_date"))
        end = parse_date(params.get("end_date"))
        if start and end and start > end:
            raise DomainError("reverse_date_range", "The start date must be on or before the end.")
    except DomainError as error:
        errors = error_context(error)
        start = end = None
    if tab == "changes":
        entity_type = params.get("entity_type") or ""
        entity_id = params.get("entity_id", "")
        if entity_type == "project" and entity_id.isdigit():
            # A project filter also matches its progress snapshots and health history.
            project_id = int(entity_id)
            snapshot_ids = select(ProjectProgressSnapshot.id).where(
                ProjectProgressSnapshot.project_id == project_id
            )
            health_ids = select(ProjectHealthHistory.id).where(
                ProjectHealthHistory.project_id == project_id
            )
            statement = statement.where(
                or_(
                    and_(AuditEvent.entity_type == "project", AuditEvent.entity_id == project_id),
                    and_(
                        AuditEvent.entity_type == "progress_snapshot",
                        AuditEvent.entity_id.in_(snapshot_ids),
                    ),
                    and_(
                        AuditEvent.entity_type == "project_health",
                        AuditEvent.entity_id.in_(health_ids),
                    ),
                )
            )
        else:
            if entity_type:
                statement = statement.where(AuditEvent.entity_type == entity_type)
            if entity_id.isdigit():
                statement = statement.where(AuditEvent.entity_id == int(entity_id))
        if params.get("action"):
            statement = statement.where(AuditEvent.action == params["action"])
    else:
        if params.get("path"):
            statement = statement.where(RequestLog.path.contains(params["path"]))
        if params.get("status", "").isdigit():
            statement = statement.where(RequestLog.status_code == int(params["status"]))
    if params.get("actor_id", "").isdigit():
        statement = statement.where(model.actor_user_id == int(params["actor_id"]))
    zone = display_zone()
    if start:
        statement = statement.where(model.occurred_at >= datetime.combine(start, time.min, zone))
    if end:
        statement = statement.where(
            model.occurred_at < datetime.combine(end + timedelta(days=1), time.min, zone)
        )
    page_number = safe_page_int(params.get("page"))
    total = ctx.session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    logs = ctx.session.scalars(
        statement.order_by(model.occurred_at.desc(), model.id.desc())
        .limit(50)
        .offset((page_number - 1) * 50)
    ).all()
    if tab == "changes":
        audit_scope_filter = ctx.access.audit_condition(AuditEvent.actor_user_id)
        entity_types = ctx.session.scalars(
            select(AuditEvent.entity_type)
            .where(audit_scope_filter)
            .distinct()
            .order_by(AuditEvent.entity_type)
        ).all()
        actions = ctx.session.scalars(
            select(AuditEvent.action)
            .where(audit_scope_filter)
            .distinct()
            .order_by(AuditEvent.action)
        ).all()
    else:
        entity_types = []
        actions = []
    user_stmt = select(User).where(User.is_system.is_(False))
    if ctx.access.scope("audit.view") != "all":
        user_stmt = user_stmt.where(ctx.access.user_condition("audit.view"))

    def query(**overrides: Any) -> dict[str, Any]:
        values = dict(params)
        values.update(overrides)
        return {key: value for key, value in values.items() if value not in ("", None)}

    return render(
        ctx,
        "audit.html",
        {
            "tab": tab,
            "page": Page(list(logs), int(total), page_number, 50),
            "params": query,
            "query": dict(params),
            "entity_types": entity_types,
            "actions": actions,
            "users": {u.id: u.display_name for u in ctx.session.scalars(user_stmt).all()},
            "projects": {
                p.id: p.code
                for p in ctx.session.scalars(select(Project).order_by(Project.code)).all()
            },
            "breadcrumbs": [("Audit History", None)],
            **errors,
        },
    )


@router.get("/admin/teams", name="admin_teams")
async def admin_teams(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("admin.users")
    teams = list(ctx.session.scalars(select(Team).order_by(Team.name)).all())
    users = list(ctx.session.scalars(select(User).order_by(User.display_name)).all())
    missing_supervisor = [
        team
        for team in teams
        if team.is_active and (team.lead_user_id is None or team.manager_user_id is None)
    ]
    member_counts = {
        int(team_id): int(count)
        for team_id, count in ctx.session.execute(
            select(UserTeamAssignment.team_id, func.count())
            .where(UserTeamAssignment.end_date.is_(None))
            .group_by(UserTeamAssignment.team_id)
        ).all()
    }
    return render(
        ctx,
        "admin/teams.html",
        {
            "teams": teams,
            "users": users,
            "member_counts": member_counts,
            "missing_supervisor": missing_supervisor,
            "breadcrumbs": [("Administration", "/admin"), ("Teams", None)],
        },
    )


@router.post("/admin/teams", name="admin_team_create")
async def admin_team_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("admin.users")
    form = form_dict(await ctx.request.form())
    name = str(form.get("name") or "").strip()
    code = str(form.get("code") or "").strip().upper()
    if not name or not code:
        flash(ctx.request, "Team name and code are required.", "error")
        return redirect("/admin/teams")
    existing = ctx.session.scalar(select(Team).where((Team.name == name) | (Team.code == code)))
    if existing is not None:
        flash(ctx.request, "A team with that name or code already exists.", "error")
        return redirect("/admin/teams")
    manager_user_id = (
        int(form["manager_user_id"]) if str(form.get("manager_user_id") or "").isdigit() else None
    )
    lead_user_id = (
        int(form["lead_user_id"]) if str(form.get("lead_user_id") or "").isdigit() else None
    )
    ctx.session.add(
        Team(
            name=name[:120],
            code=code[:40],
            manager_user_id=manager_user_id,
            lead_user_id=lead_user_id,
            is_active=True,
        )
    )
    ctx.session.commit()
    flash(ctx.request, f"Team {name} created.")
    return redirect("/admin/teams")


@router.post("/admin/teams/{team_id}/edit", name="admin_team_edit")
async def admin_team_edit(team_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("admin.users")
    team = ctx.session.get(Team, team_id)
    if team is None:
        raise DomainError("not_found", "Team not found.", status_code=404)
    form = form_dict(await ctx.request.form())
    name = str(form.get("name") or "").strip()
    if name:
        team.name = name[:120]
    team.manager_user_id = (
        int(form["manager_user_id"]) if str(form.get("manager_user_id") or "").isdigit() else None
    )
    if "lead_user_id" in form:
        team.lead_user_id = (
            int(form["lead_user_id"]) if str(form.get("lead_user_id") or "").isdigit() else None
        )
    team.is_active = str(form.get("is_active") or "") in {"1", "true", "on", "yes"}
    ctx.session.commit()
    flash(ctx.request, f"Team {team.name} updated.")
    return redirect("/admin/teams")

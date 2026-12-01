"""Administration services: users, teams, role grants, lookups (spec §8 Administrator)."""

import re
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth import service as accounts
from app.domain.errors import DomainError, check_version
from app.models import (
    ActivityType,
    Permission,
    Role,
    RolePermission,
    RoleRequest,
    Team,
    User,
    UserTeamAssignment,
)
from app.permissions.catalog import (
    DEFAULT_ROLE,
    PERMISSIONS,
    PRIVILEGED_ROLE,
    SCOPE_RANK,
)
from app.services import notifications
from app.services.audit import capture, record
from app.utils.timeutil import utc_now

USER_FIELDS = (
    "display_name",
    "email",
    "job_title",
    "standard_daily_hours_min",
    "account_status",
)


class UserInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    display_name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    role_code: str | None = None
    standard_daily_hours: Decimal | None = Field(default=None, ge=0, le=24)
    team_id: int | None = None
    version: int | None = None


class TeamInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    lead_user_id: int | None = None
    manager_user_id: int | None = None
    is_active: bool = True
    version: int | None = None


class LookupInput(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    code: str = Field(min_length=1, max_length=48, pattern=r"^[a-z0-9_]+$")
    label: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    sort_order: int = Field(default=0, ge=0, le=10000)
    is_active: bool = True
    is_testing: bool = False
    version: int | None = None


def assignable_role_options(session: Session) -> list[tuple[str, str]]:
    """Return all non-Admin roles (system + approved custom roles) for user assignment."""
    roles = session.scalars(
        select(Role).where(Role.code != PRIVILEGED_ROLE).order_by(Role.id)
    ).all()
    return [(role.code, role.name) for role in roles]


def _resolve_assignable_role(session: Session, role_code: str) -> Role:
    if role_code == PRIVILEGED_ROLE:
        raise DomainError(
            "admin_role_reserved",
            "The Admin role can't be assigned. There is one Admin account.",
            field="role_code",
        )
    role = session.scalar(select(Role).where(Role.code == role_code))
    if role is None:
        raise DomainError(
            "invalid_role",
            "Choose a valid non-Admin role.",
            field="role_code",
        )
    return role


def save_user(
    session: Session,
    request: Request | None,
    actor: User,
    data: UserInput,
    user: User | None = None,
) -> User:
    """Create an active account (the caller issues its temporary password) or edit a profile."""
    email = accounts.normalize_email(data.email or "")
    is_admin_account = user is not None and any(r.code == PRIVILEGED_ROLE for r in user.roles)
    if (email or not is_admin_account) and (problem := accounts.email_problem(email)):
        raise DomainError("email_domain", problem, field="email")
    email_clash = select(User.id).where(func.lower(User.email) == email)
    if user is not None:
        email_clash = email_clash.where(User.id != user.id)
    if email and session.scalar(email_clash) is not None:
        raise DomainError(
            "email_taken",
            "Another account already uses this email.",
            field="email",
            status_code=409,
        )
    before = capture(user, USER_FIELDS) if user else None
    if user is None:
        role_code = data.role_code or DEFAULT_ROLE
        role = _resolve_assignable_role(session, role_code)
        user = User(
            username=accounts.unique_username(session, email),
            display_name=data.display_name,
            email=email,
            job_title=role.name,
            account_status="active",
            is_active=True,
            roles=[role],
            version=1,
        )
        session.add(user)
    else:
        if user.is_system:
            raise DomainError("system_user", "System users cannot be edited.", status_code=409)
        check_version(user.version, data.version)
        user.version += 1
        user.display_name = data.display_name
        user.email = email or None
    user.standard_daily_hours_min = (
        int(data.standard_daily_hours * 60) if data.standard_daily_hours is not None else None
    )
    session.flush()
    if data.team_id is not None:
        add_member(session, request, actor, data.team_id, user.id, date.today(), primary=True)
    elif before is None:
        accounts.join_default_team(session, user)
        session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        action="update" if before else "create",
        previous_values=before,
        new_values={
            **capture(user, USER_FIELDS),
            "roles": sorted(role.code for role in user.roles),
        },
    )
    return user


STATUS_CHANGES: dict[str, tuple[set[str], str]] = {
    "activate": ({"pending"}, "active"),
    "reject": ({"pending"}, "rejected"),
    "deactivate": ({"active"}, "deactivated"),
    "reactivate": ({"deactivated", "rejected"}, "active"),
}


def change_status(
    session: Session,
    request: Request | None,
    actor: User,
    user: User,
    action: str,
    role_code: str | None = None,
) -> None:
    if action not in STATUS_CHANGES:
        raise DomainError("invalid_action", "Choose a valid account action.")
    allowed_from, new_status = STATUS_CHANGES[action]
    if user.id == actor.id:
        raise DomainError(
            "self_protected",
            "You can't change the status of your own account.",
            status_code=409,
        )
    if user.account_status not in allowed_from:
        raise DomainError(
            "invalid_status_change",
            f"A {user.account_status} account can't be changed with '{action}'.",
            status_code=409,
        )
    previous = user.account_status
    if action == "activate" and role_code:
        set_role(session, request, actor, user, role_code)
    user.account_status = new_status
    user.is_active = new_status == "active"
    if new_status == "active":
        accounts.join_default_team(session, user)
        user.requested_role = None
    elif user.credential is not None:
        user.credential.session_version += 1
    user.version += 1
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="user",
        entity_id=user.id,
        action=action,
        previous_values={"account_status": previous},
        new_values={"account_status": new_status},
    )


def set_role(
    session: Session, request: Request | None, actor: User, user: User, role_code: str
) -> None:
    role = _resolve_assignable_role(session, role_code)
    if user.id == actor.id:
        raise DomainError(
            "self_protected", "You can't change your own role.", field="role_code", status_code=409
        )
    if any(r.code == PRIVILEGED_ROLE for r in user.roles):
        raise DomainError(
            "admin_role_fixed",
            "The Admin account's role can't be changed.",
            field="role_code",
            status_code=409,
        )
    previous = sorted(r.code for r in user.roles)
    user.roles = [role]
    user.job_title = role.name
    user.version += 1
    session.flush()
    if previous != [role_code]:
        record(
            session,
            request,
            actor=actor,
            entity_type="user",
            entity_id=user.id,
            action="role_change",
            previous_values={"roles": previous},
            new_values={"roles": [role_code]},
        )


def save_team(
    session: Session,
    request: Request | None,
    actor: User,
    data: TeamInput,
    team: Team | None = None,
) -> Team:
    clash = select(Team.id).where(func.lower(Team.code) == data.code.lower())
    if team is not None:
        clash = clash.where(Team.id != team.id)
    if session.scalar(clash) is not None:
        raise DomainError(
            "duplicate_code", "That team code is taken.", field="code", status_code=409
        )
    fields = ("code", "name", "description", "lead_user_id", "manager_user_id", "is_active")
    before = capture(team, fields) if team else None
    if team is None:
        team = Team(version=1)
        session.add(team)
    else:
        check_version(team.version, data.version)
        team.version += 1
    for name in fields:
        setattr(team, name, getattr(data, name))
    team.code = data.code.upper()
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="team",
        entity_id=team.id,
        action="update" if before else "create",
        previous_values=before,
        new_values=capture(team, fields),
    )
    return team


def add_member(
    session: Session,
    request: Request | None,
    actor: User,
    team_id: int,
    user_id: int,
    start: date,
    *,
    primary: bool = False,
) -> None:
    team = session.get(Team, team_id)
    user = session.get(User, user_id)
    if team is None or user is None:
        raise DomainError("not_found", "Team or user not found.", status_code=404)
    existing = session.scalar(
        select(UserTeamAssignment).where(
            UserTeamAssignment.team_id == team_id,
            UserTeamAssignment.user_id == user_id,
            UserTeamAssignment.end_date.is_(None),
        )
    )
    if existing is not None:
        return
    if primary:
        for other in session.scalars(
            select(UserTeamAssignment).where(
                UserTeamAssignment.user_id == user_id, UserTeamAssignment.end_date.is_(None)
            )
        ):
            other.is_primary = False
    session.add(
        UserTeamAssignment(team_id=team_id, user_id=user_id, start_date=start, is_primary=primary)
    )
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="team_membership",
        entity_id=team_id,
        action="assignment_change",
        new_values={"user_id": user_id, "start_date": start},
    )


def end_member(
    session: Session, request: Request | None, actor: User, membership_id: int, end: date
) -> None:
    membership = session.get(UserTeamAssignment, membership_id)
    if membership is None:
        raise DomainError("not_found", "Membership not found.", status_code=404)
    if end < membership.start_date:
        raise DomainError("invalid_date", "End date is before the membership start.")
    membership.end_date = end
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="team_membership",
        entity_id=membership.team_id,
        action="assignment_change",
        new_values={"user_id": membership.user_id, "end_date": end},
    )


def set_role_grants(
    session: Session, request: Request | None, actor: User, role: Role, grants: dict[str, str]
) -> None:
    if role.code == PRIVILEGED_ROLE:
        raise DomainError("admin_role_fixed", "Admin grants cannot be changed.", status_code=409)
    permissions = {p.code: p for p in session.scalars(select(Permission)).all()}
    for code, scope in grants.items():
        if code not in permissions or scope not in SCOPE_RANK:
            raise DomainError("invalid_grant", f"Invalid grant {code}:{scope}.")
        if permissions[code].requires_admin:
            raise DomainError(
                "privileged_permission",
                f"{code} is reserved for the Admin role.",
            )
    before = {
        code: scope
        for code, scope in session.execute(
            select(Permission.code, RolePermission.scope)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == role.id)
        ).all()
    }
    session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for code, scope in grants.items():
        session.add(
            RolePermission(role_id=role.id, permission_id=permissions[code].id, scope=scope)
        )
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="role",
        entity_id=role.id,
        action="settings_change",
        previous_values={"grants": before},
        new_values={"grants": grants},
    )


def save_lookup(
    session: Session,
    request: Request | None,
    actor: User,
    model: type[Any],
    data: LookupInput,
    item: Any = None,
) -> Any:
    clash = select(model.id).where(model.code == data.code)
    if item is not None:
        clash = clash.where(model.id != item.id)
    if session.scalar(clash) is not None:
        raise DomainError(
            "duplicate_code", "That code already exists.", field="code", status_code=409
        )
    fields = ["code", "label", "description", "sort_order", "is_active"]
    if model is ActivityType:
        fields.append("is_testing")
    before = capture(item, fields) if item else None
    if item is None:
        item = model(version=1)
        session.add(item)
    else:
        check_version(item.version, data.version)
        if item.code != data.code:
            raise DomainError("code_immutable", "Codes cannot change once created.", field="code")
        item.version += 1
    for name in fields:
        setattr(item, name, getattr(data, name))
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type=model.__tablename__,
        entity_id=item.id,
        action="update" if before else "create",
        previous_values=before,
        new_values=capture(item, fields),
    )
    return item


def _slugify_role_code(name: str, explicit_code: str | None = None) -> str:
    raw = (explicit_code or name).strip().lower()
    code = re.sub(r"[^a-z0-9_]+", "_", raw).strip("_")[:32]
    if not code or not re.match(r"^[a-z][a-z0-9_]*$", code):
        raise DomainError(
            "invalid_role_code",
            "Role code must start with a letter and contain only lowercase letters, numbers, "
            "or underscores.",
            field="code",
        )
    return code


def _validate_role_grants(session: Session, grants: dict[str, str]) -> dict[str, str]:
    permissions = {p.code: p for p in session.scalars(select(Permission)).all()}
    cleaned: dict[str, str] = {}
    for code, scope in grants.items():
        if not scope:
            continue
        if code not in permissions or scope not in SCOPE_RANK:
            raise DomainError("invalid_grant", f"Invalid grant {code}:{scope}.")
        if permissions[code].requires_admin or PERMISSIONS.get(code, ("", False))[1]:
            raise DomainError("privileged_permission", f"{code} is reserved for the Admin role.")
        cleaned[code] = scope
    if not cleaned:
        raise DomainError(
            "permissions_required",
            "Select at least one permission for the new role.",
            field="permissions",
        )
    return cleaned


def create_role_request(
    session: Session,
    request: Request | None,
    actor: User,
    *,
    name: str,
    code: str | None,
    description: str | None,
    grants: dict[str, str],
) -> RoleRequest:
    clean_name = " ".join(name.split())
    if not clean_name or len(clean_name) > 80:
        raise DomainError("invalid_role_name", "Enter a role name (1–80 characters).", field="name")
    role_code = _slugify_role_code(clean_name, code)
    if session.scalar(select(Role.id).where(func.lower(Role.code) == role_code)) is not None:
        raise DomainError(
            "duplicate_code", "A role with this code already exists.", field="code", status_code=409
        )
    if (
        session.scalar(
            select(RoleRequest.id).where(
                func.lower(RoleRequest.code) == role_code, RoleRequest.status == "pending"
            )
        )
        is not None
    ):
        raise DomainError(
            "duplicate_request",
            "A pending role request with this code already exists.",
            field="code",
            status_code=409,
        )
    cleaned_grants = _validate_role_grants(session, grants)
    role_request = RoleRequest(
        code=role_code,
        name=clean_name,
        description=(description or "").strip()[:500] or None,
        requested_permissions=cleaned_grants,
        status="pending",
        requested_by_id=actor.id,
    )
    session.add(role_request)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="role_request",
        entity_id=role_request.id,
        action="role_request_create",
        new_values={"code": role_code, "name": clean_name, "grants": cleaned_grants},
    )
    notifications.notify_role_request(session, actor, role_request, outcome="requested")
    return role_request


def approve_role_request(
    session: Session,
    request: Request | None,
    actor: User,
    role_request: RoleRequest,
    review_notes: str | None = None,
) -> Role:
    if role_request.status != "pending":
        raise DomainError(
            "already_reviewed", "This role request has already been reviewed.", status_code=409
        )
    if (
        session.scalar(select(Role.id).where(func.lower(Role.code) == role_request.code.lower()))
        is not None
    ):
        raise DomainError(
            "duplicate_code", "A role with this code already exists.", status_code=409
        )
    role = Role(
        code=role_request.code,
        name=role_request.name,
        description=role_request.description,
        is_system=False,
    )
    session.add(role)
    session.flush()
    permissions = {p.code: p for p in session.scalars(select(Permission)).all()}
    for code, scope in role_request.requested_permissions.items():
        permission = permissions.get(code)
        if permission is not None and not permission.requires_admin and scope in SCOPE_RANK:
            session.add(RolePermission(role_id=role.id, permission_id=permission.id, scope=scope))
    role_request.status = "approved"
    role_request.reviewed_by_id = actor.id
    role_request.reviewed_at = utc_now()
    role_request.review_notes = (review_notes or "").strip()[:500] or None
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="role_request",
        entity_id=role_request.id,
        action="role_request_approve",
        new_values={"role_id": role.id, "code": role.code, "name": role.name},
    )
    notifications.notify_role_request(session, actor, role_request, outcome="approved")
    return role


def reject_role_request(
    session: Session,
    request: Request | None,
    actor: User,
    role_request: RoleRequest,
    review_notes: str | None = None,
) -> None:
    if role_request.status != "pending":
        raise DomainError(
            "already_reviewed", "This role request has already been reviewed.", status_code=409
        )
    role_request.status = "rejected"
    role_request.reviewed_by_id = actor.id
    role_request.reviewed_at = utc_now()
    role_request.review_notes = (review_notes or "").strip()[:500] or None
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="role_request",
        entity_id=role_request.id,
        action="role_request_reject",
        new_values={"code": role_request.code, "review_notes": role_request.review_notes},
    )
    notifications.notify_role_request(session, actor, role_request, outcome="rejected")

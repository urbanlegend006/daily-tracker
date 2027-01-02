"""Centralised authorization. Route and template code asks `Access` — never role names."""

import hmac
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy import ColumnElement, exists, false, or_, select, true
from sqlalchemy.orm import Session

from app.auth.service import is_locked
from app.config import get_settings
from app.models import (
    DailyEntry,
    Permission,
    Project,
    ProjectAssignment,
    ProjectWorkEntry,
    Role,
    RolePermission,
    Team,
    User,
    UserTeamAssignment,
    user_roles,
)
from app.permissions.catalog import (
    ADMIN_ACCESS_HELP,
    PERMISSIONS,
    PRIVILEGED_ROLE,
    ROLE_ACCESS_HELP,
    SCOPE_RANK,
)
from app.utils.timeutil import local_today, utc_now

SESSION_USER = "user_id"
SESSION_VERSION = "session_version"


def current_actor(request: Request, session: Session) -> User:
    """The signed-in user. Ends idle, expired, or revoked sessions."""
    user_id = request.session.get(SESSION_USER)
    if not isinstance(user_id, int):
        raise HTTPException(status_code=401, detail={"code": "sign_in_required"})
    now = utc_now()

    def timestamp(key: str) -> datetime | None:
        value = request.session.get(key)
        if not isinstance(value, str):
            return None
        try:
            result = datetime.fromisoformat(value)
        except ValueError:
            return None
        return result.replace(tzinfo=UTC) if result.tzinfo is None else result

    started = timestamp("session_started_at")
    last_activity = timestamp("session_last_activity_at")
    settings = get_settings()
    if (
        started is None
        or last_activity is None
        or now - started >= timedelta(hours=12)
        or now - last_activity >= timedelta(minutes=settings.session_idle_timeout_minutes)
    ):
        request.session.clear()
        raise HTTPException(status_code=401, detail={"code": "session_expired"})
    if request.url.path != "/notifications/badge" and (
        last_activity is None or now - last_activity >= timedelta(seconds=60)
    ):
        request.session["session_last_activity_at"] = now.isoformat()
    user = session.get(User, user_id)
    credential = user.credential if user is not None else None
    if (
        user is None
        or credential is None
        or user.is_system
        or not user.is_active
        or user.account_status != "active"
        or request.session.get(SESSION_VERSION) != credential.session_version
        or is_locked(credential)
    ):
        request.session.clear()
        raise HTTPException(status_code=401, detail={"code": "session_ended"})
    return user


async def require_csrf(request: Request) -> None:
    expected = request.session.get("csrf_token")
    supplied = request.headers.get("x-csrf-token")
    if supplied is None:
        form = await request.form()
        token = form.get("csrf_token")
        supplied = token if isinstance(token, str) else None
    if supplied is None:
        raise HTTPException(status_code=403, detail={"code": "csrf_missing"})
    if not isinstance(expected, str) or not hmac.compare_digest(expected, supplied):
        raise HTTPException(status_code=403, detail={"code": "csrf_invalid"})


@dataclass
class Access:
    actor: User
    session: Session
    scopes: dict[str, str]
    _team_ids: set[int] | None = field(default=None, repr=False)
    _project_ids: set[int] | None = field(default=None, repr=False)

    # --- permission checks -------------------------------------------------------------
    def can(self, code: str) -> bool:
        return code in self.scopes

    def scope(self, code: str) -> str | None:
        return self.scopes.get(code)

    def require(self, code: str) -> str:
        scope = self.scopes.get(code)
        if scope is not None:
            return scope
        description, admin_only = PERMISSIONS.get(code, (code, False))
        if admin_only:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "admin_required",
                    "message": f'Only the Admin can do this: "{description}".',
                    "resolution": ADMIN_ACCESS_HELP,
                },
            )
        granting = self.session.scalars(
            select(Role.name)
            .join(RolePermission, RolePermission.role_id == Role.id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(Permission.code == code, Role.code != PRIVILEGED_ROLE)
            .order_by(Role.id)
        ).all()
        current = ", ".join(role.name for role in self.actor.roles) or "no role"
        allowed = f" Roles that can: {', '.join(granting)}." if granting else ""
        raise HTTPException(
            status_code=403,
            detail={
                "code": "role_required",
                "message": f'Your role ({current}) does not include "{description}".{allowed}',
                "resolution": ROLE_ACCESS_HELP,
            },
        )

    @property
    def is_admin(self) -> bool:
        return any(role.code == PRIVILEGED_ROLE for role in self.actor.roles)

    # --- scope helpers -----------------------------------------------------------------
    @property
    def team_ids(self) -> set[int]:
        if self._team_ids is None:
            today = local_today()
            ids = set(
                self.session.scalars(
                    select(UserTeamAssignment.team_id).where(
                        UserTeamAssignment.user_id == self.actor.id,
                        UserTeamAssignment.start_date <= today,
                        or_(
                            UserTeamAssignment.end_date.is_(None),
                            UserTeamAssignment.end_date >= today,
                        ),
                    )
                ).all()
            )
            ids.update(
                self.session.scalars(
                    select(Team.id).where(
                        or_(
                            Team.lead_user_id == self.actor.id,
                            Team.manager_user_id == self.actor.id,
                        )
                    )
                ).all()
            )
            self._team_ids = ids
        return self._team_ids

    @property
    def project_ids(self) -> set[int]:
        """Projects the actor leads as Automation Lead or is currently assigned to."""
        if self._project_ids is None:
            actor_id = self.actor.id
            today = local_today()
            ids = set(
                self.session.scalars(
                    select(Project.id).where(Project.engineering_lead_id == actor_id)
                ).all()
            )
            ids.update(
                self.session.scalars(
                    select(ProjectAssignment.project_id).where(
                        ProjectAssignment.user_id == actor_id,
                        ProjectAssignment.is_active.is_(True),
                        ProjectAssignment.start_date <= today,
                        or_(
                            ProjectAssignment.end_date.is_(None),
                            ProjectAssignment.end_date >= today,
                        ),
                    )
                ).all()
            )
            self._project_ids = ids
        return self._project_ids

    def team_member_ids(self) -> set[int]:
        if not self.team_ids:
            return {self.actor.id}
        today = local_today()
        members = set(
            self.session.scalars(
                select(UserTeamAssignment.user_id).where(
                    UserTeamAssignment.team_id.in_(self.team_ids),
                    UserTeamAssignment.start_date <= today,
                    or_(
                        UserTeamAssignment.end_date.is_(None),
                        UserTeamAssignment.end_date >= today,
                    ),
                )
            ).all()
        )
        return members | {self.actor.id}

    def entry_condition(self, code: str = "entry.view") -> ColumnElement[bool]:
        scope = self.scopes.get(code)
        own = DailyEntry.user_id == self.actor.id
        if scope is None:
            return false()
        if scope == "all":
            return true()
        if scope == "team":
            return or_(own, DailyEntry.team_id.in_(self.team_ids or {-1}))
        if scope == "project":
            return or_(
                own,
                exists().where(
                    ProjectWorkEntry.daily_entry_id == DailyEntry.id,
                    ProjectWorkEntry.project_id.in_(self.project_ids or {-1}),
                ),
            )
        return own

    def can_on_entry(self, code: str, entry: DailyEntry) -> bool:
        scope = self.scopes.get(code)
        if scope is None:
            return False
        if scope == "all" or entry.user_id == self.actor.id:
            return True
        if scope == "team":
            return entry.team_id in self.team_ids
        if scope == "project":
            return any(work.project_id in self.project_ids for work in entry.works)
        return False

    def project_condition(self, code: str = "project.view") -> ColumnElement[bool]:
        scope = self.scopes.get(code)
        if scope is None:
            return false()
        if scope == "all":
            return true()
        return Project.id.in_(self.project_ids or {-1})

    def can_on_project(self, code: str, project_id: int) -> bool:
        scope = self.scopes.get(code)
        if scope is None:
            return False
        return scope == "all" or project_id in self.project_ids

    def require_on_project(self, code: str, project_id: int) -> None:
        self.require(code)
        if not self.can_on_project(code, project_id):
            raise HTTPException(status_code=403, detail={"code": "project_out_of_scope"})

    def can_on_owned(self, code: str, project_id: int, owner_ids: set[int | None]) -> bool:
        """Own-scope grants apply to records the actor created or owns."""
        scope = self.scopes.get(code)
        if scope is None:
            return False
        if scope == "own":
            return self.actor.id in owner_ids
        return self.can_on_project(code, project_id) or self.actor.id in owner_ids

    def audit_condition(self, column: Any) -> ColumnElement[bool]:
        """Filter on an audit-database actor id column (`AuditEvent`/`RequestLog`)."""
        scope = self.scopes.get("audit.view")
        if scope is None:
            return false()
        if scope == "all":
            return true()
        condition: ColumnElement[bool] = column.in_(self.team_member_ids())
        return condition

    def user_condition(self, code: str = "entry.view") -> ColumnElement[bool]:
        scope = self.scopes.get(code)
        if scope == "all":
            return true()
        if scope == "team":
            return User.id.in_(self.team_member_ids())
        return User.id == self.actor.id


def build_access(request: Request, session: Session, actor: User) -> Access:
    cached = getattr(request.state, "access", None)
    if isinstance(cached, Access) and cached.actor.id == actor.id and cached.session is session:
        return cached
    rows = session.execute(
        select(Permission.code, RolePermission.scope, Permission.requires_admin, Role.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(Role, Role.id == RolePermission.role_id)
        .join(user_roles, user_roles.c.role_id == Role.id)
        .where(user_roles.c.user_id == actor.id)
    ).all()
    scopes: dict[str, str] = {}
    for code, scope, requires_admin, role_code in rows:
        if requires_admin and role_code != PRIVILEGED_ROLE:
            continue
        if code not in scopes or SCOPE_RANK[scope] > SCOPE_RANK[scopes[code]]:
            scopes[code] = scope
    access = Access(actor=actor, session=session, scopes=scopes)
    request.state.access = access
    request.state.audit_actor = (actor.id, actor.display_name, actor.job_title)
    return access

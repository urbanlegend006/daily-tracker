"""Versioned JSON API. Uses the same services and permission checks as the HTML pages."""

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from app.calculations.capacity import ratio_pct
from app.calculations.overdue import is_overdue_at, is_overdue_date
from app.calculations.rates import metric_rates
from app.domain.choices import TERMINAL
from app.domain.errors import DomainError
from app.models import (
    AuditEvent,
    DailyEntry,
    FailureFollowUp,
    Permission,
    Project,
    ProjectAssignment,
    ProjectDeliverable,
    ProjectHealthHistory,
    ProjectMilestone,
    ProjectPhase,
    ProjectProgressSnapshot,
    ProjectWorkEntry,
    Role,
    RolePermission,
    Team,
    User,
)
from app.routes.common import PageContext, form_context, page_context
from app.routes.entries import _team_for
from app.routes.raid import KIND_META, TERMINAL_KEY
from app.schemas import api as out
from app.schemas.common import parse
from app.schemas.entries import COUNT_FIELDS, parse_entry
from app.schemas.projects import (
    AssignmentInput,
    DeliverableInput,
    MilestoneInput,
    PhaseInput,
    ProjectInput,
)
from app.schemas.raid import FollowUpInput
from app.services import app_settings, exports, raid
from app.services import dashboard as dashboard_service
from app.services import health as health_service
from app.services import progress as progress_service
from app.services import projects as project_service
from app.services.audit import record
from app.services.daily_entries import load_entry, save_entry
from app.services.entry_transitions import transition_entry
from app.services.followups import CLOSED_STATUSES, save_followup
from app.services.search import ActivityFilters, search_entries
from app.utils.timeutil import local_today, utc_now

router = APIRouter(prefix="/api/v1", tags=["api-v1"])


def _page(items: list[Any], total: int, page: int, size: int) -> dict[str, Any]:
    return {"items": items, "page": page, "page_size": size, "total": total}


def _paginate(ctx: PageContext, statement: Any, page: int, size: int, order: Any) -> dict[str, Any]:
    total = ctx.session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    items = ctx.session.scalars(statement.order_by(*order).limit(size).offset((page - 1) * size))
    return _page(list(items.unique().all()), int(total), page, size)


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(round(value, 2))


def _entry_out(entry: DailyEntry) -> out.EntryOut:
    data = out.EntryOut.model_validate(entry)
    data.capacity_utilization_pct = _float(
        ratio_pct(entry.calc_productive_min, entry.calc_available_min)
    )
    data.project_allocation_utilization_pct = _float(
        ratio_pct(entry.calc_project_min, entry.calc_available_min)
    )
    for work in data.works:
        for metric in work.metrics:
            metric.rates = {
                key: _float(value)
                for key, value in metric_rates(
                    {name: getattr(metric, name) for name in COUNT_FIELDS}
                ).items()
            }
    return data


Pg = Query(1, ge=1)
Size = Query(25, ge=1, le=200)


# --- identity / organisation --------------------------------------------------------------


@router.get("/users", response_model=out.PageOut[out.UserOut])
def list_users(
    ctx: PageContext = Depends(page_context),
    page: int = Pg,
    page_size: int = Size,
    active: bool | None = None,
) -> dict[str, Any]:
    statement = (
        select(User)
        .options(selectinload(User.roles))
        .where(User.is_system.is_(False), ctx.access.user_condition())
    )
    if active is not None:
        statement = statement.where(User.is_active.is_(active))
    return _paginate(ctx, statement, page, page_size, [User.display_name])


@router.get("/users/{user_id}", response_model=out.UserOut)
def get_user(user_id: int, ctx: PageContext = Depends(page_context)) -> User:
    user = ctx.session.get(User, user_id)
    if user is None or user.is_system:
        raise DomainError("not_found", "User not found.", status_code=404)
    allowed = ctx.session.scalar(
        select(User.id).where(User.id == user_id, ctx.access.user_condition())
    )
    if allowed is None:
        raise DomainError("forbidden", "This user is outside your scope.", status_code=403)
    return user


@router.get("/teams", response_model=list[out.TeamOut])
def list_teams(ctx: PageContext = Depends(page_context)) -> list[Team]:
    statement = select(Team).order_by(Team.name)
    if ctx.access.scope("entry.view") != "all":
        team_ids = ctx.access.team_ids
        statement = statement.where(Team.id.in_(team_ids) if team_ids else Team.id == -1)
    return list(ctx.session.scalars(statement).all())


@router.get("/roles", response_model=list[out.RoleDetailOut])
def list_roles(ctx: PageContext = Depends(page_context)) -> list[dict[str, Any]]:
    if not (ctx.access.can("admin.roles") or ctx.access.can("role.request")):
        ctx.access.require("role.request")
    result = []
    for role in ctx.session.scalars(select(Role).order_by(Role.id)).all():
        grants = ctx.session.execute(
            select(Permission.code, RolePermission.scope)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .where(RolePermission.role_id == role.id)
            .order_by(Permission.code)
        ).all()
        result.append(
            {
                "id": role.id,
                "code": role.code,
                "name": role.name,
                "grants": [{"permission": c, "scope": s} for c, s in grants],
            }
        )
    return result


# --- projects -----------------------------------------------------------------------------

PROJECT_SORTS = {
    "code": Project.code,
    "name": Project.name,
    "status": Project.status,
    "health": Project.current_health,
    "start_date": Project.start_date,
}


@router.get("/projects", response_model=out.PageOut[out.ProjectOut])
def list_projects(
    ctx: PageContext = Depends(page_context),
    page: int = Pg,
    page_size: int = Size,
    status_: str | None = Query(None, alias="status"),
    health: str | None = None,
    sort: str = "code",
) -> dict[str, Any]:
    ctx.access.require("project.view")
    statement = select(Project).where(ctx.access.project_condition())
    if status_:
        statement = statement.where(Project.status == status_)
    if health:
        statement = statement.where(Project.current_health == health)
    column = PROJECT_SORTS.get(sort.lstrip("-"), Project.code)
    return _paginate(
        ctx, statement, page, page_size, [column.desc() if sort.startswith("-") else column.asc()]
    )


def _project(ctx: PageContext, project_id: int, permission: str = "project.view") -> Project:
    project = project_service.get_project(ctx.session, project_id)
    ctx.access.require_on_project(permission, project.id)
    return project


@router.get("/projects/{project_id}", response_model=out.ProjectOut)
def get_project(project_id: int, ctx: PageContext = Depends(page_context)) -> Project:
    return _project(ctx, project_id)


@router.post("/projects", response_model=out.ProjectOut, status_code=201)
def create_project(
    body: dict[str, Any], response: Response, ctx: PageContext = Depends(form_context)
) -> Project:
    ctx.access.require("project.onboard")
    project = project_service.save_project(
        ctx.session,
        ctx.request,
        ctx.actor,
        parse(ProjectInput, body),
        create_default_phases=bool(body.get("create_default_phases", True)),
    )
    ctx.session.commit()
    response.headers["Location"] = f"/api/v1/projects/{project.id}"
    return project


@router.put("/projects/{project_id}", response_model=out.ProjectOut)
def update_project(
    project_id: int, body: dict[str, Any], ctx: PageContext = Depends(form_context)
) -> Project:
    project = _project(ctx, project_id, "project.onboard")
    project_service.save_project(
        ctx.session, ctx.request, ctx.actor, parse(ProjectInput, body), project=project
    )
    ctx.session.commit()
    return project


# --- progress and health ------------------------------------------------------------------


@router.get(
    "/projects/{project_id}/snapshots", response_model=list[out.SnapshotOut], name="api_snapshots"
)
def list_snapshots(project_id: int, ctx: PageContext = Depends(page_context)) -> list[Any]:
    _project(ctx, project_id)
    return list(
        ctx.session.scalars(
            select(ProjectProgressSnapshot)
            .where(ProjectProgressSnapshot.project_id == project_id)
            .order_by(ProjectProgressSnapshot.snapshot_date, ProjectProgressSnapshot.id)
        ).all()
    )


@router.post("/projects/{project_id}/snapshot", response_model=out.SnapshotOut, status_code=201)
def create_snapshot(
    project_id: int, body: out.SnapshotIn, ctx: PageContext = Depends(form_context)
) -> Any:
    project = _project(ctx, project_id, "progress.update")
    snapshot = progress_service.create_snapshot(
        ctx.session,
        ctx.request,
        ctx.actor,
        project,
        snapshot_date=body.snapshot_date,
        manual_values={k: int(v * 100) for k, v in body.manual_values_pct.items()},
        accomplishments=body.accomplishments,
        work_pending=body.work_pending,
        next_steps=body.next_steps,
    )
    ctx.session.commit()
    return snapshot


@router.post(
    "/projects/{project_id}/progress-override", response_model=out.SnapshotOut, status_code=201
)
def override_progress(
    project_id: int, body: out.OverrideIn, ctx: PageContext = Depends(form_context)
) -> Any:
    ctx.access.require("progress.override")
    project = project_service.get_project(ctx.session, project_id)
    if body.value_pct is None:
        raise DomainError("override_value_invalid", "value_pct is required.", field="value_pct")
    snapshot = progress_service.override_progress(
        ctx.session,
        ctx.request,
        ctx.actor,
        project,
        value_pct=Decimal(str(body.value_pct)),
        reason=body.reason,
        review_date=body.until,
    )
    ctx.session.commit()
    return snapshot


def _health_out(item: ProjectHealthHistory) -> dict[str, Any]:
    data = out.HealthOut.model_validate(item).model_dump(mode="json")
    data["rules"] = health_service.rules_of(item)
    return data


@router.get("/projects/{project_id}/health-history")
def health_history(project_id: int, ctx: PageContext = Depends(page_context)) -> list[Any]:
    _project(ctx, project_id)
    return [
        _health_out(item)
        for item in ctx.session.scalars(
            select(ProjectHealthHistory)
            .where(ProjectHealthHistory.project_id == project_id)
            .order_by(ProjectHealthHistory.id)
        ).all()
    ]


@router.post("/projects/{project_id}/health/recalculate", status_code=201)
def recalculate_health(project_id: int, ctx: PageContext = Depends(form_context)) -> Any:
    project = _project(ctx, project_id, "health.update")
    history = health_service.assess_health(ctx.session, ctx.request, ctx.actor, project)
    ctx.session.commit()
    return _health_out(history)


@router.post("/projects/{project_id}/health-override", status_code=201)
def override_health(
    project_id: int, body: out.OverrideIn, ctx: PageContext = Depends(form_context)
) -> Any:
    ctx.access.require("health.override")
    project = project_service.get_project(ctx.session, project_id)
    history = health_service.override_health(
        ctx.session,
        ctx.request,
        ctx.actor,
        project,
        health=body.health or "",
        reason=body.reason,
        expires_on=body.until,
    )
    ctx.session.commit()
    return _health_out(history)


CHILDREN: dict[str, tuple[Any, Any, str, Any]] = {
    "assignments": (ProjectAssignment, AssignmentInput, "assignment.manage", out.AssignmentOut),
    "phases": (ProjectPhase, PhaseInput, "plan.manage", out.PhaseOut),
    "milestones": (ProjectMilestone, MilestoneInput, "plan.manage", out.MilestoneOut),
    "deliverables": (ProjectDeliverable, DeliverableInput, "plan.manage", out.DeliverableOut),
}


def _save_child(
    ctx: PageContext, project: Project, kind: str, body: dict[str, Any], item: Any = None
) -> Any:
    _, schema, _, _ = CHILDREN[kind]
    data = parse(schema, body)
    if kind == "assignments":
        return project_service.save_assignment(
            ctx.session, ctx.request, ctx.actor, project, data, assignment=item
        ).assignment
    if kind == "phases":
        return project_service.save_phase(
            ctx.session, ctx.request, ctx.actor, project, data, phase=item
        )
    if kind == "milestones":
        return project_service.save_milestone(
            ctx.session, ctx.request, ctx.actor, project, data, milestone=item
        )[0]
    return project_service.save_deliverable(
        ctx.session, ctx.request, ctx.actor, project, data, deliverable=item
    )


@router.get("/projects/{project_id}/{kind}")
def list_children(
    project_id: int, kind: str, ctx: PageContext = Depends(page_context)
) -> list[dict[str, Any]]:
    if kind not in CHILDREN:
        raise DomainError("not_found", "Unknown resource.", status_code=404)
    _project(ctx, project_id)
    model, _, _, schema = CHILDREN[kind]
    items = ctx.session.scalars(
        select(model).where(model.project_id == project_id).order_by(model.id)
    ).all()
    return [schema.model_validate(item).model_dump(mode="json") for item in items]


@router.post("/projects/{project_id}/{kind}", status_code=201)
def create_child(
    project_id: int, kind: str, body: dict[str, Any], ctx: PageContext = Depends(form_context)
) -> dict[str, Any]:
    if kind not in CHILDREN:
        raise DomainError("not_found", "Unknown resource.", status_code=404)
    _, _, permission, schema = CHILDREN[kind]
    project = _project(ctx, project_id, permission)
    item = _save_child(ctx, project, kind, body)
    ctx.session.commit()
    result: dict[str, Any] = schema.model_validate(item).model_dump(mode="json")
    return result


@router.put("/projects/{project_id}/{kind}/{item_id}")
def update_child(
    project_id: int,
    kind: str,
    item_id: int,
    body: dict[str, Any],
    ctx: PageContext = Depends(form_context),
) -> dict[str, Any]:
    if kind not in CHILDREN:
        raise DomainError("not_found", "Unknown resource.", status_code=404)
    model, _, permission, schema = CHILDREN[kind]
    project = _project(ctx, project_id, permission)
    item = ctx.session.get(model, item_id)
    if item is None or item.project_id != project.id:
        raise DomainError("not_found", "Item not found.", status_code=404)
    _save_child(ctx, project, kind, body, item)
    ctx.session.commit()
    result: dict[str, Any] = schema.model_validate(item).model_dump(mode="json")
    return result


# --- daily entries ------------------------------------------------------------------------


@router.get("/daily-entries", response_model=out.PageOut[out.EntryOut])
def list_entries(ctx: PageContext = Depends(page_context)) -> dict[str, Any]:
    ctx.access.require("entry.view")
    filters = ActivityFilters.from_params(ctx.request.query_params)
    result = search_entries(ctx.session, filters, ctx.access)
    return _page([_entry_out(e) for e in result.items], result.total, result.page, result.page_size)


@router.get("/search/activity", response_model=out.PageOut[out.EntryOut])
def search_activity(ctx: PageContext = Depends(page_context)) -> dict[str, Any]:
    return list_entries(ctx)


@router.get("/daily-entries/{entry_id}", response_model=out.EntryOut)
def get_entry(entry_id: int, ctx: PageContext = Depends(page_context)) -> out.EntryOut:
    entry = load_entry(ctx.session, entry_id)
    if not ctx.access.can_on_entry("entry.view", entry):
        raise DomainError("forbidden", "You cannot view this entry.", status_code=403)
    return _entry_out(entry)


@router.post("/daily-entries", response_model=out.EntryOut, status_code=201)
def create_entry(
    body: dict[str, Any],
    response: Response,
    submit: bool = False,
    ctx: PageContext = Depends(form_context),
) -> out.EntryOut:
    ctx.access.require("entry.create")
    if submit:
        ctx.access.require("entry.submit")
    payload = parse_entry(body)
    team = _team_for(ctx.session, ctx.actor)
    result = save_entry(ctx.session, ctx.request, ctx.actor, team.id, payload, submit=submit)
    ctx.session.commit()
    response.headers["Location"] = f"/api/v1/daily-entries/{result.entry.id}"
    response.headers["X-Warnings"] = str(len(result.warnings))
    return _entry_out(load_entry(ctx.session, result.entry.id))


@router.put("/daily-entries/{entry_id}", response_model=out.EntryOut)
def update_entry(
    entry_id: int,
    body: dict[str, Any],
    submit: bool = False,
    ctx: PageContext = Depends(form_context),
) -> out.EntryOut:
    ctx.access.require("entry.edit")
    if submit:
        ctx.access.require("entry.submit")
    entry = load_entry(ctx.session, entry_id)
    can_edit = ctx.access.can_on_entry("entry.edit", entry)
    if not can_edit:
        raise DomainError("forbidden", "You cannot edit this entry.", status_code=403)
    save_entry(
        ctx.session,
        ctx.request,
        ctx.actor,
        entry.team_id,
        parse_entry(body),
        submit=submit,
        entry=entry,
        allow_non_owner=can_edit,
    )
    ctx.session.commit()
    return _entry_out(load_entry(ctx.session, entry_id))


@router.post("/daily-entries/{entry_id}/transitions", response_model=out.EntryOut)
def entry_transition(
    entry_id: int, body: out.TransitionIn, ctx: PageContext = Depends(form_context)
) -> out.EntryOut:
    entry = load_entry(ctx.session, entry_id)
    if body.version is not None and body.version != entry.version:
        raise DomainError("conflict", "The entry changed; reload and retry.", status_code=409)
    transition_entry(
        ctx.session,
        ctx.request,
        ctx.access,
        entry,
        action=body.action,
        reason=body.comment,
        confirmed_work_ids=set(body.confirmed_work_ids),
    )
    ctx.session.commit()
    return _entry_out(load_entry(ctx.session, entry_id))


@router.get("/daily-entries/{entry_id}/work-entries", response_model=list[out.WorkOut])
def entry_works(entry_id: int, ctx: PageContext = Depends(page_context)) -> list[out.WorkOut]:
    return get_entry(entry_id, ctx).works


@router.get("/work-entries/{work_id}/metrics", response_model=list[out.MetricOut])
def work_metrics(work_id: int, ctx: PageContext = Depends(page_context)) -> list[out.MetricOut]:
    work = ctx.session.get(ProjectWorkEntry, work_id)
    if work is None:
        raise DomainError("not_found", "Work entry not found.", status_code=404)
    entry = get_entry(work.daily_entry_id, ctx)
    return next(item.metrics for item in entry.works if item.id == work_id)


# --- follow-ups ---------------------------------------------------------------------------


def _followup_out(item: FailureFollowUp) -> out.FollowUpOut:
    data = out.FollowUpOut.model_validate(item)
    data.is_overdue = is_overdue_at("followup", item.review_status, item.due_at, utc_now())
    return data


@router.get("/follow-ups", response_model=out.PageOut[out.FollowUpOut])
def list_followups(
    ctx: PageContext = Depends(page_context),
    page: int = Pg,
    page_size: int = Size,
    review_status: str | None = None,
    overdue: bool | None = None,
) -> dict[str, Any]:
    owners = or_(
        FailureFollowUp.review_owner_id == ctx.actor.id,
        FailureFollowUp.action_owner_id == ctx.actor.id,
        FailureFollowUp.created_by_id == ctx.actor.id,
    )
    statement = (
        select(FailureFollowUp)
        .outerjoin(DailyEntry, DailyEntry.id == FailureFollowUp.daily_entry_id)
        .join(Project, Project.id == FailureFollowUp.project_id)
        .where(
            FailureFollowUp.archived_at.is_(None),
            or_(
                owners,
                and_(
                    DailyEntry.id.is_not(None),
                    DailyEntry.archived_at.is_(None),
                    ctx.access.entry_condition(),
                ),
                and_(
                    FailureFollowUp.daily_entry_id.is_(None),
                    ctx.access.project_condition(),
                ),
            ),
        )
    )
    if review_status:
        statement = statement.where(FailureFollowUp.review_status == review_status)
    if overdue:
        statement = statement.where(
            FailureFollowUp.due_at < utc_now(),
            FailureFollowUp.review_status.not_in(TERMINAL["followup"]),
        )
    result = _paginate(ctx, statement, page, page_size, [FailureFollowUp.due_at])
    result["items"] = [_followup_out(item) for item in result["items"]]
    return result


@router.post("/follow-ups", response_model=out.FollowUpOut, status_code=201)
def create_followup(body: dict[str, Any], ctx: PageContext = Depends(form_context)) -> Any:
    ctx.access.require("followup.create")
    data = parse(FollowUpInput, body)
    if data.work_entry_id is not None:
        work = ctx.session.get(ProjectWorkEntry, data.work_entry_id)
        if work is None:
            raise DomainError(
                "work_not_found", "The project-work entry no longer exists.", status_code=404
            )
        if not ctx.access.can_on_entry("followup.create", work.daily_entry):
            raise DomainError(
                "forbidden", "You cannot add follow-ups to this entry.", status_code=403
            )
    elif data.daily_entry_id is not None:
        entry = ctx.session.get(DailyEntry, data.daily_entry_id)
        if entry is None or entry.archived_at is not None:
            raise DomainError(
                "entry_not_found", "Choose a valid daily entry.", field="daily_entry_id"
            )
        if not ctx.access.can_on_entry("followup.create", entry):
            raise DomainError(
                "forbidden", "You cannot add follow-ups to this entry.", status_code=403
            )
    else:
        if not data.project_id:
            raise DomainError("project_not_found", "Choose an open project.", field="project_id")
        if not ctx.access.can_on_project("project.view", data.project_id):
            raise DomainError(
                "forbidden",
                "You cannot add follow-ups to this project.",
                field="project_id",
                status_code=403,
            )
    if data.review_status in CLOSED_STATUSES:
        ctx.access.require("followup.review")
    item = save_followup(ctx.session, ctx.request, ctx.actor, data)
    ctx.session.commit()
    return _followup_out(item)


@router.put("/follow-ups/{followup_id}", response_model=out.FollowUpOut)
def update_followup(
    followup_id: int, body: dict[str, Any], ctx: PageContext = Depends(form_context)
) -> Any:
    ctx.access.require("followup.update")
    item = ctx.session.get(FailureFollowUp, followup_id)
    if item is None:
        raise DomainError("not_found", "Follow-up not found.", status_code=404)
    owners = {item.created_by_id, item.review_owner_id, item.action_owner_id}
    if ctx.access.scope("followup.update") == "own":
        can_edit = ctx.actor.id in owners
    elif item.daily_entry is not None and ctx.access.can_on_entry(
        "followup.update", item.daily_entry
    ):
        can_edit = True
    else:
        can_edit = ctx.actor.id in owners or ctx.access.can_on_project(
            "project.view", item.project_id
        )
    if not can_edit:
        raise DomainError("forbidden", "You cannot edit this follow-up.", status_code=403)
    if item.work_entry_id is not None:
        body["work_entry_id"] = item.work_entry_id
    if "project_id" not in body or not body.get("project_id"):
        body["project_id"] = item.project_id
    data = parse(FollowUpInput, body)
    if data.review_status in CLOSED_STATUSES and data.review_status != item.review_status:
        ctx.access.require("followup.review")
    save_followup(ctx.session, ctx.request, ctx.actor, data, followup=item)
    ctx.session.commit()
    return _followup_out(item)


# --- RAID ---------------------------------------------------------------------------------


def _raid_out(kind: str, item: Any) -> out.RaidOut:
    due = getattr(item, KIND_META[kind]["due"])
    return out.RaidOut(
        id=item.id,
        project_id=item.project_id,
        status=item.status,
        owner_id=item.owner_id,
        title=getattr(item, "title", None),
        description=getattr(item, "description", None),
        severity=getattr(item, "severity", None),
        priority=getattr(item, "priority", None),
        risk_score=getattr(item, "risk_score", None),
        due=due,
        is_overdue=is_overdue_date(TERMINAL_KEY[kind], item.status, due, local_today()),
        version=item.version,
    )


@router.get("/raid/{kind}", response_model=out.PageOut[out.RaidOut])
def list_raid(
    kind: str,
    ctx: PageContext = Depends(page_context),
    page: int = Pg,
    page_size: int = Size,
    project_id: int | None = None,
    status_: str | None = Query(None, alias="status"),
) -> dict[str, Any]:
    if kind not in KIND_META:
        raise DomainError("not_found", "Unknown resource.", status_code=404)
    model = KIND_META[kind]["model"]
    statement = (
        select(model)
        .join(Project, Project.id == model.project_id)
        .where(model.archived_at.is_(None), ctx.access.project_condition())
    )
    if project_id:
        statement = statement.where(model.project_id == project_id)
    if status_:
        statement = statement.where(model.status == status_)
    result = _paginate(ctx, statement, page, page_size, [model.id])
    result["items"] = [_raid_out(kind, item) for item in result["items"]]
    return result


@router.post("/raid/{kind}", response_model=out.RaidOut, status_code=201)
def create_raid(
    kind: str, body: dict[str, Any], ctx: PageContext = Depends(form_context)
) -> out.RaidOut:
    if kind not in KIND_META:
        raise DomainError("not_found", "Unknown resource.", status_code=404)
    meta = KIND_META[kind]
    data = parse(meta["schema"], body)
    ctx.access.require_on_project("raid.create", data.project_id)
    item = meta["save"](ctx.session, ctx.request, ctx.actor, data)
    ctx.session.commit()
    return _raid_out(kind, item)


@router.put("/raid/{kind}/{item_id}", response_model=out.RaidOut)
def update_raid(
    kind: str, item_id: int, body: dict[str, Any], ctx: PageContext = Depends(form_context)
) -> out.RaidOut:
    if kind not in KIND_META:
        raise DomainError("not_found", "Unknown resource.", status_code=404)
    meta = KIND_META[kind]
    item = ctx.session.get(meta["model"], item_id)
    if item is None:
        raise DomainError("not_found", "Item not found.", status_code=404)
    if not ctx.access.can_on_owned("raid.manage", item.project_id, raid.owners_of(item)):
        raise DomainError("forbidden", "You cannot edit this item.", status_code=403)
    body["project_id"] = item.project_id
    meta["save"](ctx.session, ctx.request, ctx.actor, parse(meta["schema"], body), item)
    ctx.session.commit()
    return _raid_out(kind, item)


# --- dashboards, exports, settings, audit -------------------------------------------------


@router.get("/dashboards/personal")
def personal_dashboard(ctx: PageContext = Depends(page_context)) -> dict[str, Any]:
    data = dashboard_service.personal(ctx.session, ctx.access)
    entry = data["entry"]
    return {
        "date": data["today"].isoformat(),
        "entry_id": entry.id if entry else None,
        "entry_status": entry.status if entry else None,
        "recorded_min": entry.calc_total_recorded_min if entry else 0,
        "available_min": entry.calc_available_min if entry else None,
        "capacity_utilization_pct": _float(data["utilization"]),
        "projects_today": data["projects_today"],
        "pending_followups": len(data["pending_followups"]),
        "overdue_actions": len(data["overdue_actions"]),
        "missing_dates": [day.isoformat() for day in data["missing_days"]],
        "summary": data["summary"],
    }


@router.get("/dashboards/team")
def team_dashboard(ctx: PageContext = Depends(page_context)) -> dict[str, Any]:
    filters = dashboard_service.TeamFilters.from_params(ctx.request.query_params, ctx.session)
    data = dashboard_service.team(ctx.session, ctx.access, filters)
    return {
        "start": filters.start.isoformat(),
        "end": filters.end.isoformat(),
        "summary": data["summary"],
        "team_capacity_utilization_pct": _float(data["utilization"]),
        "members": len(data["members"]),
        "missing": [
            {"user_id": r["user"].id, "dates": [d.isoformat() for d in r["days"]]}
            for r in data["missing_rows"]
        ],
        "over_capacity_entry_ids": [e.id for e in data["over"]],
        "under_capacity_entry_ids": [e.id for e in data["under"]],
        "tests": data["tests"],
        "pass_rate_pct": _float(data["pass_rate"]),
        "failure_rate_pct": _float(data["failure_rate"]),
        "projects_by_health": data["health_counts"],
        "at_risk_project_ids": [p.id for p in data["at_risk"]],
        "charts": data["charts"],
    }


@router.get("/exports/{dataset}")
def export_dataset(dataset: str, ctx: PageContext = Depends(page_context)) -> StreamingResponse:
    filters = ActivityFilters.from_params(ctx.request.query_params)
    return StreamingResponse(
        exports.export(ctx.session, ctx.access, dataset, filters),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{dataset}.csv"'},
    )


@router.get("/settings")
def get_settings_values(ctx: PageContext = Depends(page_context)) -> dict[str, Any]:
    ctx.access.require("admin.settings")
    return app_settings.load(ctx.session).values


@router.put("/settings/{key}")
def put_setting(
    key: str, body: out.SettingIn, ctx: PageContext = Depends(form_context)
) -> dict[str, Any]:
    ctx.access.require("admin.settings")
    previous, new = app_settings.update(ctx.session, ctx.actor, key, body.value)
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
    return {"key": key, "value": new}


@router.get("/audit-logs", response_model=out.PageOut[out.AuditOut])
def audit_logs(
    ctx: PageContext = Depends(page_context),
    page: int = Pg,
    page_size: int = Size,
    entity_type: str | None = None,
    entity_id: int | None = None,
) -> dict[str, Any]:
    ctx.access.require("audit.view")
    statement = select(AuditEvent).where(ctx.access.audit_condition(AuditEvent.actor_user_id))
    if entity_type:
        statement = statement.where(AuditEvent.entity_type == entity_type)
    if entity_id is not None:
        statement = statement.where(AuditEvent.entity_id == entity_id)
    audit_session = ctx.session
    total = audit_session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    items = audit_session.scalars(
        statement.order_by(AuditEvent.id.desc()).limit(page_size).offset((page - 1) * page_size)
    ).all()
    return _page(list(items), int(total), page, page_size)

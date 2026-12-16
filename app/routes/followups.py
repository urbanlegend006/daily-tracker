from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from app.domain.choices import TERMINAL
from app.domain.errors import DomainError
from app.models import DailyEntry, FailureFollowUp, Project, ProjectWorkEntry, TestMetricEntry, User
from app.routes.common import (
    PageContext,
    consume_form_token,
    error_context,
    flash,
    form_context,
    form_dict,
    issue_form_token,
    page_context,
    redirect,
    render,
    safe_page_int,
)
from app.schemas.common import parse
from app.schemas.raid import FollowUpInput
from app.services import raid
from app.services.audit import record
from app.services.comments_history import list_comments, list_history
from app.services.followups import CLOSED_STATUSES, save_followup
from app.services.project_visibility import active_visible_projects
from app.services.search import Page
from app.utils.timeutil import local_today, utc_now

router = APIRouter()
PAGE_SIZE = 25


def _users(ctx: PageContext) -> list[User]:
    return list(
        ctx.session.scalars(
            select(User)
            .where(User.is_active.is_(True), User.is_system.is_(False))
            .order_by(User.display_name)
        ).all()
    )


def _can_edit(ctx: PageContext, followup: FailureFollowUp) -> bool:
    owners = {followup.created_by_id, followup.review_owner_id, followup.action_owner_id}
    if ctx.access.scope("followup.update") == "own":
        return ctx.actor.id in owners
    if followup.daily_entry is not None and ctx.access.can_on_entry(
        "followup.update", followup.daily_entry
    ):
        return True
    return ctx.access.can_on_project("project.view", followup.project_id) or (
        ctx.access.can("followup.update") and ctx.actor.id in owners
    )


@router.get("/followups", name="followups")
def followups_page(ctx: PageContext = Depends(page_context)) -> Response:
    params = ctx.request.query_params
    now = utc_now()
    mine = params.get("mine") == "yes"
    status = params.get("review_status") or None
    overdue = params.get("overdue") == "yes"
    project_id = params.get("project_id")
    page_number = safe_page_int(params.get("page"))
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
    if mine:
        statement = statement.where(owners)
    if status:
        statement = statement.where(FailureFollowUp.review_status == status)
    if overdue:
        statement = statement.where(
            and_(
                FailureFollowUp.due_at < now,
                FailureFollowUp.review_status.not_in(TERMINAL["followup"]),
            )
        )
    if project_id and project_id.isdigit():
        statement = statement.where(FailureFollowUp.project_id == int(project_id))
    total = ctx.session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    items = ctx.session.scalars(
        statement.options(
            selectinload(FailureFollowUp.project),
            selectinload(FailureFollowUp.review_owner),
            selectinload(FailureFollowUp.daily_entry).selectinload(DailyEntry.user),
        )
        .order_by(FailureFollowUp.due_at)
        .limit(PAGE_SIZE)
        .offset((page_number - 1) * PAGE_SIZE)
    ).all()

    def query(**overrides: Any) -> dict[str, Any]:
        values = {
            "mine": "yes" if mine else "",
            "review_status": status or "",
            "overdue": "yes" if overdue else "",
            "project_id": project_id or "",
            "page": page_number,
        }
        values.update(overrides)
        return {key: value for key, value in values.items() if value not in ("", None)}

    projects = ctx.session.scalars(
        select(Project)
        .where(Project.archived_at.is_(None), ctx.access.project_condition())
        .order_by(Project.code)
    ).all()
    entry_ids = [item.daily_entry_id for item in items if item.daily_entry_id is not None]
    visible_entry_ids = (
        set(
            ctx.session.scalars(
                select(DailyEntry.id).where(
                    DailyEntry.id.in_(entry_ids),
                    DailyEntry.archived_at.is_(None),
                    ctx.access.entry_condition(),
                )
            ).all()
        )
        if entry_ids
        else set()
    )
    return render(
        ctx,
        "followups.html",
        {
            "page": Page(list(items), int(total), page_number, PAGE_SIZE),
            "params": query,
            "query": dict(params),
            "projects": projects,
            "visible_project_ids": {project.id for project in projects},
            "visible_entry_ids": visible_entry_ids,
            "breadcrumbs": [("Follow-ups", None)],
        },
    )


def _project_context_lists(
    ctx: PageContext, project_id: int | None, entry_id: int | None = None
) -> tuple[list[DailyEntry], list[ProjectWorkEntry]]:
    entry_stmt = (
        select(DailyEntry)
        .options(selectinload(DailyEntry.user))
        .where(DailyEntry.archived_at.is_(None), ctx.access.entry_condition())
    )
    work_stmt = (
        select(ProjectWorkEntry)
        .options(selectinload(ProjectWorkEntry.project))
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(DailyEntry.archived_at.is_(None), ctx.access.entry_condition())
    )
    if project_id:
        entry_stmt = entry_stmt.where(
            DailyEntry.id.in_(
                select(ProjectWorkEntry.daily_entry_id).where(
                    ProjectWorkEntry.project_id == project_id
                )
            )
        )
        work_stmt = work_stmt.where(ProjectWorkEntry.project_id == project_id)
    if entry_id:
        work_stmt = work_stmt.where(ProjectWorkEntry.daily_entry_id == entry_id)
    entries = list(
        ctx.session.scalars(
            entry_stmt.order_by(DailyEntry.work_date.desc(), DailyEntry.id.desc()).limit(100)
        ).all()
    )
    works = list(
        ctx.session.scalars(work_stmt.order_by(ProjectWorkEntry.id.desc()).limit(100)).all()
    )
    return entries, works


def _form_page(
    ctx: PageContext,
    *,
    form: dict[str, Any],
    followup: FailureFollowUp | None,
    work: ProjectWorkEntry | None,
    metric: TestMetricEntry | None,
    errors: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    projects = list(
        ctx.session.scalars(
            select(Project).where(*active_visible_projects(ctx.access)).order_by(Project.code)
        ).all()
    )
    raw_pid = form.get("project_id") or (followup.project_id if followup else None)
    selected_pid = int(raw_pid) if raw_pid and str(raw_pid).isdigit() else None
    raw_entry = form.get("daily_entry_id") or (followup.daily_entry_id if followup else None)
    selected_entry = int(raw_entry) if raw_entry and str(raw_entry).isdigit() else None
    entries, works = _project_context_lists(ctx, selected_pid, selected_entry)
    return render(
        ctx,
        "followup_form.html",
        {
            "form": form,
            "followup": followup,
            "work": work,
            "metric": metric,
            "projects": projects,
            "entries": entries,
            "works": works,
            "users": _users(ctx),
            "can_close": ctx.access.can("followup.review"),
            "can_raid": ctx.access.can("raid.create"),
            "can_comment": ctx.access.can("comment.create"),
            "linked_actions": raid.linked_actions(ctx.session, kind="followup", item_id=followup.id)
            if followup
            else [],
            "item_comments": list_comments(ctx.session, "followup", followup.id)
            if followup
            else [],
            "history": list_history(ctx.session, "failure_followup", followup.id)
            if followup
            else [],
            "form_token": issue_form_token(ctx.session, ctx.actor, "followup")
            if not followup
            else "",
            "breadcrumbs": [
                ("Follow-ups", "/followups"),
                (f"Follow-up #{followup.id}" if followup else "New follow-up", None),
            ],
            **(errors or {}),
        },
        status_code=status_code,
    )


@router.get("/followups/partials/project-context", name="followup_project_context")
def followup_project_context(ctx: PageContext = Depends(page_context)) -> Response:
    raw_pid = ctx.request.query_params.get("project_id", "")
    project_id = int(raw_pid) if raw_pid.isdigit() else None
    raw_entry = ctx.request.query_params.get("daily_entry_id", "")
    entry_id = int(raw_entry) if raw_entry.isdigit() else None
    raw_work = ctx.request.query_params.get("work_entry_id", "")
    work_id = int(raw_work) if raw_work.isdigit() else None
    entries, works = _project_context_lists(ctx, project_id, entry_id)
    return render(
        ctx,
        "partials/followup_project_context.html",
        {
            "entries": entries,
            "works": works,
            "form": {"daily_entry_id": entry_id, "work_entry_id": work_id},
            "field_errors": {},
        },
    )


@router.get("/followups/new", name="followup_new")
def followup_new(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("followup.create")
    params = ctx.request.query_params
    metric_id = params.get("metric_id", "")
    work_id = params.get("work_entry_id", "")
    entry_id = params.get("daily_entry_id", "")
    project_id = params.get("project_id", "")

    metric = ctx.session.get(TestMetricEntry, int(metric_id)) if metric_id.isdigit() else None
    work = (
        metric.work_entry
        if metric is not None
        else (ctx.session.get(ProjectWorkEntry, int(work_id)) if work_id.isdigit() else None)
    )
    if work is not None:
        project = work.project
        form: dict[str, Any] = {
            "project_id": project.id,
            "daily_entry_id": work.daily_entry_id,
            "work_entry_id": work.id,
            "metric_id": metric.id if metric else "",
            "affected_tests": (metric.failed or "") if metric else "",
            "review_owner_id": project.engineering_lead_id or ctx.actor.id,
            "action_owner_id": work.daily_entry.user_id,
            "target_review_date": work.daily_entry.work_date.isoformat(),
            "review_status": "open",
            "priority": "medium",
        }
        return _form_page(ctx, form=form, followup=None, work=work, metric=metric)

    selected_project = ctx.session.get(Project, int(project_id)) if project_id.isdigit() else None
    form = {
        "project_id": selected_project.id if selected_project else "",
        "daily_entry_id": int(entry_id) if entry_id.isdigit() else "",
        "work_entry_id": "",
        "metric_id": "",
        "affected_tests": "",
        "review_owner_id": (selected_project.engineering_lead_id if selected_project else None)
        or ctx.actor.id,
        "action_owner_id": ctx.actor.id,
        "target_review_date": local_today().isoformat(),
        "review_status": "open",
        "priority": "medium",
    }
    return _form_page(ctx, form=form, followup=None, work=None, metric=None)


@router.post("/followups", name="followup_create")
async def followup_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("followup.create")
    raw = await ctx.request.form()
    form = form_dict(raw)
    work_id = str(form.get("work_entry_id") or "").strip()
    work = ctx.session.get(ProjectWorkEntry, int(work_id)) if work_id.isdigit() else None
    metric = (
        ctx.session.get(TestMetricEntry, int(form["metric_id"]))
        if str(form.get("metric_id") or "").isdigit()
        else None
    )
    try:
        consume_form_token(ctx.session, ctx.actor, raw.get("form_token"), "followup")
        if str(form.get("affected_tests") or "").strip() == "":
            form["affected_tests"] = "0"
        data = parse(FollowUpInput, form)
        if work is not None and not ctx.access.can_on_entry("followup.create", work.daily_entry):
            raise DomainError(
                "forbidden", "You cannot add follow-ups to this entry.", status_code=403
            )
        if work is None and data.daily_entry_id is not None:
            target_entry = ctx.session.get(DailyEntry, data.daily_entry_id)
            if target_entry is not None and not ctx.access.can_on_entry(
                "followup.create", target_entry
            ):
                raise DomainError(
                    "forbidden", "You cannot add follow-ups to this entry.", status_code=403
                )
        if (
            work is None
            and data.daily_entry_id is None
            and data.project_id is not None
            and not ctx.access.can_on_project("project.view", data.project_id)
        ):
            raise DomainError(
                "forbidden",
                "You cannot add follow-ups to this project.",
                field="project_id",
                status_code=403,
            )
        if data.review_status in CLOSED_STATUSES:
            ctx.access.require("followup.review")
        followup = save_followup(ctx.session, ctx.request, ctx.actor, data)
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        if error.code == "duplicate_submission":
            flash(ctx.request, error.message, "warning")
            return redirect(f"/entries/{work.daily_entry_id}" if work else "/followups")
        return _form_page(
            ctx,
            form=form,
            followup=None,
            work=work,
            metric=metric,
            errors=error_context(error),
            status_code=error.status_code,
        )
    flash(ctx.request, "Follow-up created.")
    return redirect(f"/followups/{followup.id}")


def _load(ctx: PageContext, followup_id: int) -> FailureFollowUp:
    followup = ctx.session.get(FailureFollowUp, followup_id)
    if followup is None:
        raise DomainError("not_found", "Follow-up not found.", status_code=404)
    owners = {followup.created_by_id, followup.review_owner_id, followup.action_owner_id}
    can_view = (
        ctx.actor.id in owners
        or (
            followup.daily_entry is not None
            and ctx.access.can_on_entry("entry.view", followup.daily_entry)
        )
        or ctx.access.can_on_project("project.view", followup.project_id)
    )
    if not can_view:
        raise DomainError("forbidden", "You cannot view this follow-up.", status_code=403)
    return followup


def _values(followup: FailureFollowUp) -> dict[str, Any]:
    names = (
        "project_id",
        "daily_entry_id",
        "work_entry_id",
        "metric_id",
        "failure_summary",
        "affected_tests",
        "failure_category",
        "root_cause_status",
        "review_status",
        "review_owner_id",
        "action_owner_id",
        "target_review_date",
        "priority",
        "resolution",
        "reference_link",
        "comments",
        "version",
    )
    values: dict[str, Any] = {name: getattr(followup, name) for name in names}
    return values


@router.get("/followups/{followup_id}", name="followup_detail")
def followup_detail(followup_id: int, ctx: PageContext = Depends(page_context)) -> Response:
    followup = _load(ctx, followup_id)
    if not _can_edit(ctx, followup):
        return render(
            ctx,
            "followup_view.html",
            {
                "followup": followup,
                "can_view_entry": (
                    followup.daily_entry is not None
                    and ctx.access.can_on_entry("entry.view", followup.daily_entry)
                ),
                "can_comment": ctx.access.can("comment.create"),
                "item_comments": list_comments(ctx.session, "followup", followup.id),
                "history": list_history(ctx.session, "failure_followup", followup.id),
                "breadcrumbs": [("Follow-ups", "/followups"), (f"Follow-up #{followup.id}", None)],
            },
        )
    return _form_page(
        ctx,
        form=_values(followup),
        followup=followup,
        work=followup.work_entry,
        metric=followup.metric,
    )


@router.post("/followups/{followup_id}", name="followup_update")
async def followup_update(followup_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    followup = _load(ctx, followup_id)
    if not _can_edit(ctx, followup):
        raise DomainError("forbidden", "You cannot edit this follow-up.", status_code=403)
    form = form_dict(await ctx.request.form())
    if followup.work_entry_id is not None:
        form["work_entry_id"] = followup.work_entry_id
    if "project_id" not in form or not form.get("project_id"):
        form["project_id"] = followup.project_id
    try:
        if str(form.get("affected_tests") or "").strip() == "":
            form["affected_tests"] = "0"
        data = parse(FollowUpInput, form)
        if data.review_status in CLOSED_STATUSES and followup.review_status != data.review_status:
            ctx.access.require("followup.review")
        save_followup(ctx.session, ctx.request, ctx.actor, data, followup=followup)
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _form_page(
            ctx,
            form=form,
            followup=followup,
            work=followup.work_entry,
            metric=followup.metric,
            errors=error_context(error),
            status_code=error.status_code,
        )
    flash(ctx.request, "Follow-up updated.")
    return redirect(f"/followups/{followup_id}")


@router.post("/followups/{followup_id}/phase", name="followup_phase")
async def followup_phase(followup_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    followup = _load(ctx, followup_id)
    if not _can_edit(ctx, followup):
        raise DomainError("forbidden", "You cannot update this follow-up.", status_code=403)
    form = form_dict(await ctx.request.form())
    next_status = str(form.get("review_status") or "").strip()
    if next_status in CLOSED_STATUSES:
        ctx.access.require("followup.review")
    payload = _values(followup)
    payload["review_status"] = next_status
    if form.get("resolution"):
        payload["resolution"] = str(form["resolution"])
    try:
        data = parse(FollowUpInput, payload)
        save_followup(ctx.session, ctx.request, ctx.actor, data, followup=followup)
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "warning")
        return redirect(f"/followups/{followup_id}")
    flash(ctx.request, f"Review status updated to {next_status.replace('_', ' ')}.")
    return redirect(f"/followups/{followup_id}")


@router.post("/followups/{followup_id}/archive", name="followup_archive")
async def followup_archive(followup_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    followup = _load(ctx, followup_id)
    ctx.access.require("followup.review")
    followup.archived_at = utc_now()
    followup.version += 1
    record(
        ctx.session,
        ctx.request,
        actor=ctx.actor,
        entity_type="failure_followup",
        entity_id=followup.id,
        action="archive",
    )
    ctx.session.commit()
    flash(ctx.request, "Follow-up archived.")
    return redirect("/followups")

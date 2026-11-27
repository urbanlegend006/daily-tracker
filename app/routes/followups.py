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
)
from app.schemas.common import parse
from app.schemas.raid import FollowUpInput
from app.services import app_settings
from app.services.audit import record
from app.services.followups import CLOSED_STATUSES, save_followup
from app.services.search import Page
from app.utils.timeutil import utc_now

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
    return ctx.access.can_on_entry("followup.update", followup.daily_entry) or (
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
    page_number = max(1, int(params.get("page", "1") or 1))
    owners = or_(
        FailureFollowUp.review_owner_id == ctx.actor.id,
        FailureFollowUp.action_owner_id == ctx.actor.id,
        FailureFollowUp.created_by_id == ctx.actor.id,
    )
    statement = (
        select(FailureFollowUp)
        .join(DailyEntry, DailyEntry.id == FailureFollowUp.daily_entry_id)
        .where(FailureFollowUp.archived_at.is_(None), or_(owners, ctx.access.entry_condition()))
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

    projects = ctx.session.scalars(select(Project).order_by(Project.code)).all()
    return render(
        ctx,
        "followups.html",
        {
            "page": Page(list(items), int(total), page_number, PAGE_SIZE),
            "params": query,
            "query": dict(params),
            "projects": projects,
            "breadcrumbs": [("Follow-ups", None)],
        },
    )


def _form_page(
    ctx: PageContext,
    *,
    form: dict[str, Any],
    followup: FailureFollowUp | None,
    work: ProjectWorkEntry,
    metric: TestMetricEntry | None,
    errors: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    return render(
        ctx,
        "followup_form.html",
        {
            "form": form,
            "followup": followup,
            "work": work,
            "metric": metric,
            "users": _users(ctx),
            "can_close": ctx.access.can("followup.review"),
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


@router.get("/followups/new", name="followup_new")
def followup_new(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("followup.create")
    metric_id = ctx.request.query_params.get("metric_id", "")
    metric = ctx.session.get(TestMetricEntry, int(metric_id)) if metric_id.isdigit() else None
    if metric is None:
        raise DomainError("not_found", "Metric group not found.", status_code=404)
    work = metric.work_entry
    if not ctx.access.can_on_entry("followup.create", work.daily_entry):
        raise DomainError("forbidden", "You cannot add follow-ups to this entry.", status_code=403)
    project = work.project
    settings = app_settings.load(ctx.session)
    form = {
        "work_entry_id": work.id,
        "metric_id": metric.id,
        "affected_tests": metric.failed or 1,
        "review_owner_id": project.validation_lead_id,
        "action_owner_id": work.daily_entry.user_id,
        "target_review_date": work.daily_entry.work_date.isoformat(),
        "target_review_time": settings.end_of_day.strftime("%H:%M"),
        "review_status": "pending_validation_lead_review",
        "priority": "medium",
    }
    return _form_page(ctx, form=form, followup=None, work=work, metric=metric)


@router.post("/followups", name="followup_create")
async def followup_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("followup.create")
    raw = await ctx.request.form()
    form = form_dict(raw)
    work = ctx.session.get(ProjectWorkEntry, int(form.get("work_entry_id") or 0))
    if work is None:
        raise DomainError("not_found", "Project work not found.", status_code=404)
    if not ctx.access.can_on_entry("followup.create", work.daily_entry):
        raise DomainError("forbidden", "You cannot add follow-ups to this entry.", status_code=403)
    metric = (
        ctx.session.get(TestMetricEntry, int(form["metric_id"]))
        if str(form.get("metric_id") or "").isdigit()
        else None
    )
    try:
        consume_form_token(ctx.session, ctx.actor, raw.get("form_token"), "followup")
        data = parse(FollowUpInput, form)
        if data.review_status in CLOSED_STATUSES:
            ctx.access.require("followup.review")
        followup = save_followup(ctx.session, ctx.request, ctx.actor, data)
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        if error.code == "duplicate_submission":
            flash(ctx.request, error.message, "warning")
            return redirect(f"/entries/{work.daily_entry_id}")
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
    if ctx.actor.id not in owners and not ctx.access.can_on_entry(
        "entry.view", followup.daily_entry
    ):
        raise DomainError("forbidden", "You cannot view this follow-up.", status_code=403)
    return followup


def _values(followup: FailureFollowUp) -> dict[str, Any]:
    names = (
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
    values["target_review_time"] = followup.target_review_time.strftime("%H:%M")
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
    form["work_entry_id"] = followup.work_entry_id
    try:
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

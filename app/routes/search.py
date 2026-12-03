from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select

from app.calculations.capacity import ratio_pct
from app.calculations.rates import metric_rates
from app.domain.choices import AUTOMATION_JOB_FUNCTIONS
from app.domain.errors import DomainError
from app.models import (
    Project,
    ProjectPhase,
    Team,
    User,
)
from app.routes.common import PageContext, error_context, page_context, render
from app.schemas.entries import COUNT_FIELDS
from app.services import exports
from app.services.lookups import active_activity_types, active_testing_categories
from app.services.search import ActivityFilters, Page, followups_by_entry, search_entries
from app.utils.timeutil import local_today

router = APIRouter()


def _options(ctx: PageContext) -> dict[str, Any]:
    session = ctx.session
    team_statement = select(Team).order_by(Team.name)
    if ctx.access.scope("entry.view") != "all":
        team_ids = ctx.access.team_ids
        team_statement = team_statement.where(Team.id.in_(team_ids) if team_ids else Team.id == -1)
    return {
        "users": session.scalars(
            select(User)
            .where(User.is_system.is_(False), ctx.access.user_condition())
            .order_by(User.display_name)
        ).all(),
        "teams": session.scalars(team_statement).all(),
        "projects": session.scalars(
            select(Project)
            .where(Project.archived_at.is_(None), ctx.access.project_condition())
            .order_by(Project.code)
        ).all(),
        "phases": session.scalars(
            select(ProjectPhase)
            .join(Project, Project.id == ProjectPhase.project_id)
            .where(Project.archived_at.is_(None), ctx.access.project_condition())
            .order_by(ProjectPhase.project_id, ProjectPhase.sequence)
        ).all(),
        "activity_types": active_activity_types(session),
        "categories": active_testing_categories(session),
        "job_functions": AUTOMATION_JOB_FUNCTIONS,
    }


@router.get("/search/activity", name="activity_search")
def activity_search(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("entry.view")
    raw_params = dict(ctx.request.query_params)
    errors: dict[str, Any] = {}
    try:
        filters = ActivityFilters.from_params(ctx.request.query_params)
    except DomainError as error:
        errors = error_context(error)
        filters = ActivityFilters()
        page = Page([], 0, 1, filters.page_size)
        details: dict[Any, Any] = {}
        followups: dict[Any, Any] = {}
    else:
        page = search_entries(ctx.session, filters, ctx.access)
        entry_ids = [entry.id for entry in page.items]
        details = {
            entry.id: {
                "utilization": ratio_pct(entry.calc_productive_min, entry.calc_available_min),
                "allocation": ratio_pct(entry.calc_project_min, entry.calc_available_min),
                "rates": {
                    metric.id: metric_rates({name: getattr(metric, name) for name in COUNT_FIELDS})
                    for work in entry.works
                    for metric in work.metrics
                },
                "tests": {
                    key: sum(
                        getattr(metric, key) for work in entry.works for metric in work.metrics
                    )
                    for key in ("executed", "passed", "failed", "blocked", "skipped")
                },
            }
            for entry in page.items
        }
        followups = followups_by_entry(ctx.session, entry_ids)
    context = {
        "filters": filters,
        "page": page,
        "params": filters.as_params,
        "details": details,
        "followups": followups,
        "query": raw_params,
        "can_export": ctx.access.can("report.export") and not errors,
        "breadcrumbs": [("Activity Search", None)],
        **errors,
    }
    if ctx.request.headers.get("hx-request") == "true":
        return render(ctx, "partials/activity_results.html", context)
    return render(ctx, "activity_search.html", {**context, **_options(ctx)})


@router.get("/reports", name="reports")
def reports_page(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("report.view")
    params = dict(ctx.request.query_params)
    today = local_today()
    params.setdefault("start_date", today.replace(day=1).isoformat())
    params.setdefault("end_date", today.isoformat())
    errors: dict[str, Any] = {}
    try:
        ActivityFilters.from_params(params)
    except DomainError as error:
        errors = error_context(error)
    return render(
        ctx,
        "reports.html",
        {
            "datasets": exports.DATASETS,
            "query": params,
            "can_export": ctx.access.can("report.export"),
            "breadcrumbs": [("Reports", None)],
            **_options(ctx),
            **errors,
        },
    )


@router.get("/reports/export/{dataset}.csv", name="report_export")
def report_export(dataset: str, ctx: PageContext = Depends(page_context)) -> Response:
    filters = ActivityFilters.from_params(ctx.request.query_params)
    chunks = exports.export(ctx.session, ctx.access, dataset, filters)
    stamp = local_today().isoformat()
    return StreamingResponse(
        chunks,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{dataset}_{stamp}.csv"'},
    )

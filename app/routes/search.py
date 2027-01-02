from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select

from app.calculations.capacity import ratio_pct
from app.calculations.rates import metric_rates
from app.domain import choices
from app.domain.choices import AUTOMATION_JOB_FUNCTIONS
from app.domain.errors import DomainError
from app.models import (
    Project,
    ProjectPhase,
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
    return {
        "users": session.scalars(
            select(User)
            .where(User.is_system.is_(False), ctx.access.user_condition())
            .order_by(User.display_name)
        ).all(),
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


_CHIP_FIELDS: tuple[tuple[str, str], ...] = (
    ("q", "Search"),
    ("start_date", "From"),
    ("end_date", "To"),
    ("work_date", "Date"),
    ("user_id", "Engineer"),
    ("job_function", "Role"),
    ("project_id", "Project"),
    ("phase_id", "Phase"),
    ("activity_type_id", "Activity"),
    ("entry_status", "Status"),
    ("work_status", "Work status"),
    ("testing_category_id", "Category"),
    ("execution_type", "Execution"),
    ("review_status", "Follow-up"),
    ("has_risk", "Risk present"),
    ("has_blocker", "Blocker present"),
    ("overdue_followup", "Overdue follow-up"),
)


def _active_search_chips(
    params: dict[str, str], options: dict[str, Any]
) -> list[tuple[str, str, str]]:
    user_names = {str(user.id): user.display_name for user in options["users"]}
    project_names = {str(p.id): f"{p.code} — {p.name}" for p in options["projects"]}
    phase_names = {str(ph.id): f"{ph.project.code} — {ph.name}" for ph in options["phases"]}
    activity_names = {str(a.id): a.label for a in options["activity_types"]}
    category_names = {str(c.id): c.label for c in options["categories"]}
    lookups: dict[str, dict[str, str]] = {
        "user_id": user_names,
        "project_id": project_names,
        "phase_id": phase_names,
        "activity_type_id": activity_names,
        "testing_category_id": category_names,
        "entry_status": {code: text for code, text in choices.ENTRY_STATUSES},
        "work_status": {code: text for code, text in choices.WORK_STATUSES},
        "execution_type": {code: text for code, text in choices.EXECUTION_TYPES},
        "review_status": {code: text for code, text in choices.FOLLOWUP_REVIEW_STATUSES},
    }
    chips: list[tuple[str, str, str]] = []
    for key, label in _CHIP_FIELDS:
        value = params.get(key)
        if not value:
            continue
        if key in {"has_risk", "has_blocker", "overdue_followup"}:
            display = "Yes" if value == "yes" else "No"
        else:
            display = lookups.get(key, {}).get(value, value)
        chips.append((key, label, display))
    return chips


@router.get("/search/activity", name="activity_search")
def activity_search(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("entry.view")
    raw_params = dict(ctx.request.query_params)
    options = _options(ctx)
    errors: dict[str, Any] = {}
    selected_entry = None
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
        raw_selected = raw_params.get("selected_entry", "")
        if raw_selected.isdigit():
            wanted = int(raw_selected)
            selected_entry = next(
                (entry for entry in page.items if entry.id == wanted),
                None,
            )
    params_map = filters.as_params() if not errors else {}
    context = {
        "filters": filters,
        "page": page,
        "params": filters.as_params,
        "details": details,
        "followups": followups,
        "query": raw_params,
        "selected_entry": selected_entry,
        "active_chips": _active_search_chips(params_map, options) if not errors else [],
        "can_export": ctx.access.can("report.export"),
        "filters_valid": not errors,
        "breadcrumbs": [("Activity Search", None)],
        **errors,
    }
    if ctx.request.headers.get("hx-request") == "true":
        return render(ctx, "partials/activity_results.html", context)
    return render(ctx, "activity_search.html", {**context, **options})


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
            "filter_support": exports.DATASET_FILTER_SUPPORT,
            "query": params,
            "can_export": ctx.access.can("report.export"),
            "filters_valid": not errors,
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

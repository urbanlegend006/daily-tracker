from datetime import timedelta
from urllib.parse import urlencode

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import DailyEntry, Project, User
from app.routes.common import (
    PageContext,
    error_context,
    flash,
    form_context,
    page_context,
    redirect,
    render,
)
from app.services import dashboard

router = APIRouter()


@router.get("/", name="dashboard")
def dashboard_page(ctx: PageContext = Depends(page_context)) -> Response:
    try:
        personal_filters = dashboard.PersonalFilters.from_params(
            ctx.request.query_params, ctx.session
        )
        personal = dashboard.personal(ctx.session, ctx.access, personal_filters)
        personal_error: DomainError | None = None
    except DomainError as error:
        personal_error = error
        personal_filters = dashboard.PersonalFilters.from_params({}, ctx.session)
        personal = dashboard.personal(ctx.session, ctx.access, personal_filters)
    context: dict[str, object] = {
        "personal": personal,
        "team": None,
        "is_admin": ctx.access.is_admin,
        "query": dict(ctx.request.query_params),
        "personal_filter_error": personal_error is not None,
        "team_filter_error": False,
    }
    if personal_error is not None:
        context.update(error_context(personal_error))
    if ctx.access.can("dashboard.team"):
        try:
            filters = dashboard.TeamFilters.from_params(ctx.request.query_params, ctx.session)
            context["team"] = dashboard.team(ctx.session, ctx.access, filters)
        except DomainError as error:
            context.update(error_context(error))
            context["team_filter_error"] = True
            filters = dashboard.TeamFilters(
                start=personal["today"] - timedelta(days=6),
                end=personal["today"],
            )
            context["team"] = dashboard.team(ctx.session, ctx.access, filters)
        user_query = select(User).where(User.is_active.is_(True), User.is_system.is_(False))
        if ctx.access.scope("dashboard.team") != "all":
            user_query = user_query.where(ctx.access.user_condition("dashboard.team"))
        context["users"] = ctx.session.scalars(user_query.order_by(User.display_name)).all()
        context["projects"] = ctx.session.scalars(
            select(Project)
            .where(Project.archived_at.is_(None), ctx.access.project_condition("project.view"))
            .order_by(Project.code)
        ).all()
    can_review = ctx.access.can("entry.review")
    team_payload = context["team"] if isinstance(context["team"], dict) else None
    context["personal_actions"] = dashboard.build_next_actions(
        personal, team_payload, scope="personal", can_review=can_review
    )
    context["team_actions"] = (
        dashboard.build_next_actions(personal, team_payload, scope="team", can_review=can_review)
        if team_payload is not None
        else []
    )
    if ctx.request.headers.get("hx-request") == "true" and context["team"] is not None:
        return render(ctx, "partials/team_dashboard.html", context)
    return render(ctx, "dashboard.html", context)


_TEAM_REDIRECT_KEYS = (
    "personal_period",
    "personal_start_date",
    "personal_end_date",
    "team_period",
    "work_date",
    "start_date",
    "end_date",
    "user_id",
    "project_id",
    "health",
)


def _team_redirect_url(form: object) -> str:
    """Build a local team-dashboard redirect preserving allowlisted filters."""
    params: list[tuple[str, str]] = [("team_tab", "1")]
    get = getattr(form, "get", None)
    if callable(get):
        for key in _TEAM_REDIRECT_KEYS:
            value = get(key)
            if isinstance(value, str) and value.strip():
                params.append((key, value.strip()))
    return f"/?{urlencode(params)}#team-heading"


@router.post("/dashboard/team/bulk-review", name="bulk_review_entries")
async def bulk_review_entries(ctx: PageContext = Depends(form_context)) -> Response:
    from app.services.entry_transitions import transition_entry

    ctx.access.require("entry.review")
    form = await ctx.request.form()
    raw_ids = form.getlist("entry_ids")
    entry_ids = [int(value) for value in raw_ids if isinstance(value, str) and value.isdigit()]
    if not entry_ids:
        flash(ctx.request, "Select at least one submitted entry to mark reviewed.", "error")
        return redirect(_team_redirect_url(form))
    entries = list(
        ctx.session.scalars(
            select(DailyEntry).where(
                DailyEntry.id.in_(entry_ids),
                DailyEntry.archived_at.is_(None),
                DailyEntry.status == "submitted",
            )
        ).all()
    )
    reviewed_count = 0
    skipped_count = 0
    for entry in entries:
        try:
            transition_entry(
                ctx.session,
                ctx.request,
                ctx.access,
                entry,
                action="review",
            )
            reviewed_count += 1
        except DomainError:
            skipped_count += 1
    ctx.session.commit()
    noun = "entry" if reviewed_count == 1 else "entries"
    message = f"Marked {reviewed_count} submitted {noun} as reviewed."
    if skipped_count:
        message += f" Skipped {skipped_count} requiring individual review."
    flash(ctx.request, message)
    return redirect(_team_redirect_url(form))


@router.get("/capacity/forecast", name="capacity_forecast")
def capacity_forecast(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("dashboard.team")
    projects = list(
        ctx.session.scalars(
            select(Project)
            .where(Project.archived_at.is_(None), Project.status == "active")
            .order_by(Project.planned_end_date, Project.code)
        ).all()
    )
    return render(
        ctx,
        "capacity_forecast.html",
        {
            "projects": projects,
            "breadcrumbs": [("Roadmap & Capacity Forecast", None)],
        },
    )

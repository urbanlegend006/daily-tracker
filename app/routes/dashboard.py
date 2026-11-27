from datetime import timedelta

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import Project, Team, User
from app.routes.common import PageContext, error_context, page_context, render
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
        "query": dict(ctx.request.query_params),
    }
    if personal_error is not None:
        context.update(error_context(personal_error))
    if ctx.access.can("dashboard.team"):
        try:
            filters = dashboard.TeamFilters.from_params(ctx.request.query_params, ctx.session)
            context["team"] = dashboard.team(ctx.session, ctx.access, filters)
        except DomainError as error:
            context.update(error_context(error))
            filters = dashboard.TeamFilters(
                start=personal["today"] - timedelta(days=29),
                end=personal["today"],
            )
            context["team"] = dashboard.team(ctx.session, ctx.access, filters)
        team_query = select(Team).where(Team.is_active.is_(True))
        if ctx.access.scope("dashboard.team") == "team":
            team_query = team_query.where(Team.id.in_(ctx.access.team_ids or {-1}))
        context["teams"] = ctx.session.scalars(team_query.order_by(Team.name)).all()
        user_query = select(User).where(User.is_active.is_(True), User.is_system.is_(False))
        if ctx.access.scope("dashboard.team") != "all":
            user_query = user_query.where(ctx.access.user_condition("dashboard.team"))
        context["users"] = ctx.session.scalars(user_query.order_by(User.display_name)).all()
        context["projects"] = ctx.session.scalars(
            select(Project)
            .where(Project.archived_at.is_(None), ctx.access.project_condition("project.view"))
            .order_by(Project.code)
        ).all()
    if ctx.request.headers.get("hx-request") == "true" and context["team"] is not None:
        return render(ctx, "partials/team_dashboard.html", context)
    return render(ctx, "dashboard.html", context)

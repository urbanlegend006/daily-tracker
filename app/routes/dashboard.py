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
    personal = dashboard.personal(ctx.session, ctx.access)
    context: dict[str, object] = {"personal": personal, "team": None}
    if ctx.access.can("dashboard.team"):
        try:
            filters = dashboard.TeamFilters.from_params(ctx.request.query_params, ctx.session)
            context["team"] = dashboard.team(ctx.session, ctx.access, filters)
        except DomainError as error:
            context.update(error_context(error))
            filters = dashboard.TeamFilters(start=personal["today"], end=personal["today"])
            context["team"] = dashboard.team(ctx.session, ctx.access, filters)
        context["teams"] = ctx.session.scalars(
            select(Team).where(Team.is_active.is_(True)).order_by(Team.name)
        ).all()
        context["users"] = ctx.session.scalars(
            select(User)
            .where(User.is_active.is_(True), User.is_system.is_(False))
            .order_by(User.display_name)
        ).all()
        context["projects"] = ctx.session.scalars(
            select(Project).where(Project.archived_at.is_(None)).order_by(Project.code)
        ).all()
        context["query"] = dict(ctx.request.query_params)
    if ctx.request.headers.get("hx-request") == "true" and context["team"] is not None:
        return render(ctx, "partials/team_dashboard.html", context)
    return render(ctx, "dashboard.html", context)

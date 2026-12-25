"""Leave Tracker routes: personal leave plans + Admin/Manager consolidated view."""

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import LeavePlan, NonWorkingDay
from app.routes.common import (
    PageContext,
    error_context,
    flash,
    form_context,
    form_dict,
    page_context,
    parse_date,
    redirect,
    render,
)
from app.services import app_settings
from app.services import leaves as leave_service
from app.utils.timeutil import local_today

router = APIRouter()


def _personal_page(
    ctx: PageContext,
    *,
    form: dict[str, Any] | None = None,
    errors: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    today = local_today()
    cfg = app_settings.load(ctx.session)
    plans = list(
        ctx.session.scalars(
            select(LeavePlan)
            .where(LeavePlan.user_id == ctx.actor.id)
            .order_by(LeavePlan.start_date.desc(), LeavePlan.id.desc())
        ).all()
    )
    holidays = list(
        ctx.session.scalars(
            select(NonWorkingDay).order_by(NonWorkingDay.work_date, NonWorkingDay.label)
        ).all()
    )
    holiday_set = {h.work_date for h in holidays}
    horizon_start = today - timedelta(days=today.weekday())
    horizon_days = [horizon_start + timedelta(days=offset) for offset in range(42)]
    plan_rows = [
        {
            "plan": p,
            "days": leave_service.working_leave_days(
                p.start_date, p.end_date, p.day_portion, cfg.working_weekdays, holiday_set
            ),
        }
        for p in plans
    ]
    return render(
        ctx,
        "leaves.html",
        {
            "plan_rows": plan_rows,
            "horizon_days": horizon_days,
            "holidays": holidays,
            "today": today,
            "leave_types": leave_service.LEAVE_TYPES,
            "leave_portions": leave_service.LEAVE_PORTIONS,
            "form": form
            or {
                "start_date": today.isoformat(),
                "end_date": today.isoformat(),
                "leave_type": "planned_leave",
                "day_portion": "full",
            },
            "breadcrumbs": [("Leave Tracker", None)],
            **(errors or {}),
        },
        status_code=status_code,
    )


@router.get("/leaves", name="leaves_index")
def leaves_index(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("leave.manage_own")
    return _personal_page(ctx)


@router.post("/leaves", name="leaves_create")
async def leaves_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("leave.manage_own")
    form = form_dict(await ctx.request.form())
    try:
        leave_service.save_leave_plan(
            ctx.session,
            ctx.request,
            ctx.actor,
            start_date=parse_date(form.get("start_date")),
            end_date=parse_date(form.get("end_date")),
            leave_type=str(form.get("leave_type") or ""),
            day_portion=str(form.get("day_portion") or "full"),
            notes=form.get("notes"),
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _personal_page(
            ctx, form=form, errors=error_context(error), status_code=error.status_code
        )
    flash(ctx.request, "Leave plan saved.")
    return redirect("/leaves")


@router.post("/leaves/{leave_id}/delete", name="leaves_delete")
async def leaves_delete(leave_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("leave.manage_own")
    try:
        leave_service.delete_leave_plan(
            ctx.session,
            ctx.request,
            ctx.actor,
            leave_id,
            is_admin=ctx.access.is_admin,
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "error")
        return redirect("/leaves")
    flash(ctx.request, "Leave plan removed.")
    return redirect("/leaves")


@router.get("/leaves/team", name="leaves_team")
def leaves_team(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("leave.view_team")
    params = ctx.request.query_params
    view = "month" if params.get("view") == "month" else "week"
    anchor = parse_date(params.get("anchor")) or local_today()
    team_id_raw = params.get("team_id") or ""
    user_id_raw = params.get("user_id") or ""
    team_id = int(team_id_raw) if team_id_raw.isdigit() else None
    user_id = int(user_id_raw) if user_id_raw.isdigit() else None
    leave_type = params.get("leave_type") or None

    data = leave_service.team_leave_matrix(
        ctx.session,
        view=view,
        anchor=anchor,
        team_id=team_id,
        user_id=user_id,
        leave_type=leave_type,
    )
    month_leading_dates = []
    month_trailing_dates = []
    if view == "month":
        leading = data["start"].weekday()
        month_leading_dates = [
            data["start"] - timedelta(days=offset) for offset in range(leading, 0, -1)
        ]
        trailing = (7 - ((leading + len(data["days"])) % 7)) % 7
        month_trailing_dates = [
            data["end"] + timedelta(days=offset) for offset in range(1, trailing + 1)
        ]
    return render(
        ctx,
        "leaves_team.html",
        {
            "matrix": data,
            "month_leading_dates": month_leading_dates,
            "month_trailing_dates": month_trailing_dates,
            "today": local_today(),
            "leave_types": leave_service.LEAVE_TYPES,
            "query": {
                "view": data["view"],
                "anchor": anchor.isoformat(),
                "team_id": team_id_raw,
                "user_id": user_id_raw,
                "leave_type": leave_type or "",
            },
            "breadcrumbs": [("Leave Tracker", "/leaves"), ("Team Leave Calendar", None)],
        },
    )

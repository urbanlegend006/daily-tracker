"""Leave Tracker service: self-service leave plans and Admin/Manager consolidated views."""

import calendar
from datetime import date, timedelta
from typing import Any

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.errors import DomainError
from app.models import LeavePlan, NonWorkingDay, Role, Team, User, UserTeamAssignment
from app.services import app_settings
from app.services.audit import record

LEAVE_TYPES: tuple[tuple[str, str], ...] = (
    ("planned_leave", "Planned leave"),
    ("pto", "Paid time off (PTO)"),
    ("sick", "Sick / medical leave"),
    ("optional_holiday", "Optional / floating holiday"),
    ("other", "Other"),
)
LEAVE_TYPE_CODES = frozenset(code for code, _ in LEAVE_TYPES)

LEAVE_PORTIONS: tuple[tuple[str, str], ...] = (
    ("full", "Full day"),
    ("half_am", "Half day (Morning)"),
    ("half_pm", "Half day (Afternoon)"),
)
LEAVE_PORTION_CODES = frozenset(code for code, _ in LEAVE_PORTIONS)


def holiday_dates(session: Session, start: date, end: date) -> dict[date, str]:
    rows = session.execute(
        select(NonWorkingDay.work_date, NonWorkingDay.label).where(
            NonWorkingDay.work_date >= start,
            NonWorkingDay.work_date <= end,
        )
    ).all()
    return {work_date: label_text for work_date, label_text in rows}


def working_leave_days(
    start_date: date,
    end_date: date,
    day_portion: str,
    working_weekdays: list[int] | tuple[int, ...],
    holidays: set[date] | dict[date, str],
) -> float:
    """Count net working days in [start_date, end_date], scaled by 0.5 for half-day leaves."""
    if end_date < start_date:
        return 0.0
    weekday_set = set(working_weekdays)
    days = 0
    cursor = start_date
    while cursor <= end_date:
        if cursor.weekday() in weekday_set and cursor not in holidays:
            days += 1
        cursor += timedelta(days=1)
    factor = 1.0 if day_portion == "full" else 0.5
    return days * factor


def save_leave_plan(
    session: Session,
    request: Request | None,
    actor: User,
    *,
    start_date: date | None,
    end_date: date | None,
    leave_type: str,
    day_portion: str,
    notes: str | None,
) -> LeavePlan:
    if start_date is None:
        raise DomainError("leave_start_required", "Choose a start date.", field="start_date")
    if end_date is None:
        raise DomainError("leave_end_required", "Choose an end date.", field="end_date")
    if end_date < start_date:
        raise DomainError(
            "leave_reverse_dates",
            "End date must be on or after the start date.",
            field="end_date",
        )
    if leave_type not in LEAVE_TYPE_CODES:
        raise DomainError("leave_type_invalid", "Choose a valid leave type.", field="leave_type")
    if day_portion not in LEAVE_PORTION_CODES:
        raise DomainError(
            "leave_portion_invalid", "Choose a valid day portion.", field="day_portion"
        )
    clean_notes = " ".join((notes or "").split()) or None
    if clean_notes and len(clean_notes) > 500:
        raise DomainError(
            "leave_notes_too_long", "Use at most 500 characters for notes.", field="notes"
        )

    overlap_stmt = select(LeavePlan).where(
        LeavePlan.user_id == actor.id,
        LeavePlan.start_date <= end_date,
        LeavePlan.end_date >= start_date,
    )
    if session.scalar(overlap_stmt) is not None:
        raise DomainError(
            "leave_overlap",
            "You already have a planned leave overlapping these dates.",
            field="start_date",
            status_code=409,
        )

    item = LeavePlan(
        user_id=actor.id,
        start_date=start_date,
        end_date=end_date,
        leave_type=leave_type,
        day_portion=day_portion,
        notes=clean_notes,
        created_by_id=actor.id,
    )
    session.add(item)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="leave_plan",
        entity_id=item.id,
        action="leave_plan_create",
        new_values={
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "leave_type": leave_type,
            "day_portion": day_portion,
        },
    )
    return item


def delete_leave_plan(
    session: Session,
    request: Request | None,
    actor: User,
    leave_id: int,
    *,
    is_admin: bool = False,
) -> None:
    item = session.get(LeavePlan, leave_id)
    if item is None:
        raise DomainError("leave_not_found", "Leave plan not found.", status_code=404)
    if item.user_id != actor.id and not is_admin:
        raise DomainError("forbidden", "You can only delete your own leave plans.", status_code=403)
    previous = {
        "user_id": item.user_id,
        "start_date": item.start_date.isoformat(),
        "end_date": item.end_date.isoformat(),
        "leave_type": item.leave_type,
    }
    session.delete(item)
    record(
        session,
        request,
        actor=actor,
        entity_type="leave_plan",
        entity_id=leave_id,
        action="leave_plan_delete",
        previous_values=previous,
    )


def team_leave_matrix(
    session: Session,
    *,
    view: str,
    anchor: date,
    team_id: int | None = None,
    user_id: int | None = None,
    leave_type: str | None = None,
) -> dict[str, Any]:
    """Build consolidated week or month leave matrix across active employees."""
    if view == "month":
        start = anchor.replace(day=1)
        last_day = calendar.monthrange(anchor.year, anchor.month)[1]
        end = anchor.replace(day=last_day)
        prev_anchor = (start - timedelta(days=1)).replace(day=1)
        next_anchor = end + timedelta(days=1)
        period_label = start.strftime("%B %Y")
    else:
        view = "week"
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=6)
        prev_anchor = start - timedelta(days=7)
        next_anchor = start + timedelta(days=7)
        period_label = f"{start.strftime('%d %b')} – {end.strftime('%d %b %Y')}"

    days: list[date] = []
    cursor = start
    while cursor <= end:
        days.append(cursor)
        cursor += timedelta(days=1)

    cfg = app_settings.load(session)
    working_weekdays = set(cfg.working_weekdays)
    holidays = holiday_dates(session, start, end)

    user_stmt = select(User).where(
        User.is_active.is_(True),
        User.is_system.is_(False),
        ~User.roles.any(Role.code == "admin"),
    )
    if team_id:
        user_stmt = user_stmt.join(
            UserTeamAssignment,
            (UserTeamAssignment.user_id == User.id)
            & (UserTeamAssignment.team_id == team_id)
            & (UserTeamAssignment.end_date.is_(None)),
        )
    if user_id:
        user_stmt = user_stmt.where(User.id == user_id)
    users = list(session.scalars(user_stmt.order_by(User.display_name)).all())
    user_ids = [u.id for u in users]

    leave_stmt = select(LeavePlan).where(
        LeavePlan.start_date <= end,
        LeavePlan.end_date >= start,
    )
    if user_ids:
        leave_stmt = leave_stmt.where(LeavePlan.user_id.in_(user_ids))
    else:
        leave_stmt = leave_stmt.where(LeavePlan.id == -1)
    if leave_type and leave_type in LEAVE_TYPE_CODES:
        leave_stmt = leave_stmt.where(LeavePlan.leave_type == leave_type)
    plans = list(session.scalars(leave_stmt).all())

    by_user_day: dict[tuple[int, date], LeavePlan] = {}
    for plan in plans:
        d = max(plan.start_date, start)
        d_end = min(plan.end_date, end)
        while d <= d_end:
            by_user_day[(plan.user_id, d)] = plan
            d += timedelta(days=1)

    daily_counts: dict[date, int] = dict.fromkeys(days, 0)
    rows: list[dict[str, Any]] = []
    total_person_days = 0.0
    for u in users:
        cells = []
        user_days = 0.0
        for d in days:
            day_plan = by_user_day.get((u.id, d))
            is_holiday = d in holidays
            is_weekend = d.weekday() not in working_weekdays
            if day_plan is not None and not is_holiday and not is_weekend:
                daily_counts[d] += 1
                inc = 1.0 if day_plan.day_portion == "full" else 0.5
                user_days += inc
                total_person_days += inc
            cells.append(
                {
                    "date": d,
                    "plan": day_plan,
                    "is_holiday": is_holiday,
                    "holiday_label": holidays.get(d),
                    "is_weekend": is_weekend,
                }
            )
        rows.append({"user": u, "cells": cells, "total_days": user_days})

    teams = list(
        session.scalars(select(Team).where(Team.is_active.is_(True)).order_by(Team.name)).all()
    )
    all_users = list(
        session.scalars(
            select(User)
            .where(
                User.is_active.is_(True),
                User.is_system.is_(False),
                ~User.roles.any(Role.code == "admin"),
            )
            .order_by(User.display_name)
        ).all()
    )
    return {
        "view": view,
        "anchor": anchor,
        "start": start,
        "end": end,
        "prev_anchor": prev_anchor,
        "next_anchor": next_anchor,
        "period_label": period_label,
        "days": days,
        "holidays": holidays,
        "working_weekdays": working_weekdays,
        "rows": rows,
        "daily_counts": daily_counts,
        "total_person_days": total_person_days,
        "teams": teams,
        "all_users": all_users,
    }


def day_defaults(
    session: Session, user_id: int, work_date: date, capacity_hours: str
) -> dict[str, str]:
    """Default leave/holiday hours for a new entry on that date."""
    holiday = session.scalar(select(NonWorkingDay.id).where(NonWorkingDay.work_date == work_date))
    if holiday is not None:
        return {"holiday_hours": capacity_hours, "day_status": "on_leave"}
    plan = session.scalar(
        select(LeavePlan).where(
            LeavePlan.user_id == user_id,
            LeavePlan.start_date <= work_date,
            LeavePlan.end_date >= work_date,
        )
    )
    if plan is None:
        return {}
    portion = plan.day_portion
    hours = capacity_hours
    if portion in {"half_am", "half_pm"}:
        return {"leave_hours": f"{float(capacity_hours) / 2:g}"}
    return {"leave_hours": hours, "day_status": "on_leave"}

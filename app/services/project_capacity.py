"""Project-level capacity utilization (UI-6).

Team capacity utilization = sum(productive minutes) / sum(available minutes) over the
reportable entries of each actively assigned engineer inside their assignment window.
Project allocation = project work minutes / the same available minutes.
Drafts are excluded. Missing days contribute to neither numerator nor denominator.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.calculations.capacity import ratio_pct
from app.domain.choices import label
from app.models import DailyEntry, Project, ProjectAssignment, ProjectWorkEntry, User
from app.services import app_settings

REPORTABLE_STATUSES = app_settings.DEFAULT_REPORTABLE_STATUSES


def _project_minutes(
    session: Session,
    project_id: int,
    user_id: int,
    start: date,
    end: date,
    reportable: tuple[str, ...],
) -> int:
    total = session.scalar(
        select(func.coalesce(func.sum(ProjectWorkEntry.hours_min), 0))
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(
            ProjectWorkEntry.project_id == project_id,
            DailyEntry.user_id == user_id,
            DailyEntry.archived_at.is_(None),
            DailyEntry.work_date >= start,
            DailyEntry.work_date <= end,
            DailyEntry.status.in_(reportable),
        )
    )
    return int(total or 0)


def project_capacity(
    session: Session, project: Project, start: date, end: date
) -> dict[str, object]:
    reportable = app_settings.reportable_statuses(session)
    assignments = session.scalars(
        select(ProjectAssignment).where(
            ProjectAssignment.project_id == project.id,
            ProjectAssignment.is_active.is_(True),
            ProjectAssignment.start_date <= end,
            or_(ProjectAssignment.end_date.is_(None), ProjectAssignment.end_date >= start),
        )
    ).all()
    member_ids = {assignment.user_id for assignment in assignments}

    total_available = 0
    total_productive = 0
    total_project = 0
    members: list[dict[str, object]] = []
    for assignment in assignments:
        window_start = max(start, assignment.start_date)
        window_end = min(end, assignment.end_date) if assignment.end_date else end
        entries = session.scalars(
            select(DailyEntry).where(
                DailyEntry.user_id == assignment.user_id,
                DailyEntry.archived_at.is_(None),
                DailyEntry.work_date >= window_start,
                DailyEntry.work_date <= window_end,
                DailyEntry.status.in_(reportable),
            )
        ).all()
        available = sum(entry.calc_available_min for entry in entries)
        productive = sum(entry.calc_productive_min for entry in entries)
        actual = _project_minutes(
            session, project.id, assignment.user_id, window_start, window_end, reportable
        )
        planned = int(Decimal(available) * Decimal(assignment.allocation_bp) / Decimal(10000))
        user = session.get(User, assignment.user_id)
        total_available += available
        total_productive += productive
        total_project += actual
        members.append(
            {
                "name": user.display_name if user is not None else f"User {assignment.user_id}",
                "role": label("project_role", assignment.project_role),
                "allocation_pct": Decimal(assignment.allocation_bp) / Decimal(100),
                "available_min": available,
                "productive_min": productive,
                "planned_min": planned,
                "actual_min": actual,
            }
        )

    contributors = session.execute(
        select(DailyEntry.user_id, func.coalesce(func.sum(ProjectWorkEntry.hours_min), 0))
        .join(ProjectWorkEntry, ProjectWorkEntry.daily_entry_id == DailyEntry.id)
        .where(
            ProjectWorkEntry.project_id == project.id,
            DailyEntry.archived_at.is_(None),
            DailyEntry.work_date >= start,
            DailyEntry.work_date <= end,
            DailyEntry.status.in_(reportable),
        )
        .group_by(DailyEntry.user_id)
    ).all()
    contributor_rows = [
        {
            "user_id": user_id,
            "name": (
                user.display_name if (user := session.get(User, user_id)) else f"User {user_id}"
            ),
            "actual_min": int(minutes or 0),
        }
        for user_id, minutes in contributors
    ]
    unassigned = [row for row in contributor_rows if row["user_id"] not in member_ids]

    return {
        "start": start,
        "end": end,
        "team_utilization": ratio_pct(total_productive, total_available),
        "project_allocation": ratio_pct(total_project, total_available),
        "total_available_min": total_available,
        "total_productive_min": total_productive,
        "total_project_min": total_project,
        "members": members,
        "unassigned": unassigned,
    }

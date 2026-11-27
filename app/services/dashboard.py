"""Dashboard aggregations (spec §24). All values come from aggregated, scoped SQL queries."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.calculations.capacity import ratio_pct
from app.calculations.rates import format_percent
from app.calculations.summaries import (
    DailySummaryInput,
    TeamSummaryInput,
    daily_summary,
    team_summary,
)
from app.domain.choices import TERMINAL, label
from app.domain.errors import DomainError
from app.models import (
    ActionItem,
    Blocker,
    DailyEntry,
    FailureFollowUp,
    Project,
    ProjectHealthHistory,
    ProjectProgressSnapshot,
    ProjectWorkEntry,
    TestingCategory,
    TestMetricEntry,
    User,
    UserTeamAssignment,
)
from app.permissions.policy import Access
from app.services import app_settings
from app.services.progress import REPORTABLE_STATUSES
from app.utils.timeutil import local_today, utc_now


def working_days(start: date, end: date, weekdays: list[int]) -> list[date]:
    days = []
    current = start
    while current <= end:
        if current.weekday() in weekdays:
            days.append(current)
        current += timedelta(days=1)
    return days


def _test_totals(session: Session, conditions: list[Any]) -> dict[str, int]:
    row = session.execute(
        select(
            func.coalesce(func.sum(TestMetricEntry.executed), 0),
            func.coalesce(func.sum(TestMetricEntry.passed), 0),
            func.coalesce(func.sum(TestMetricEntry.failed), 0),
            func.coalesce(func.sum(TestMetricEntry.blocked), 0),
            func.coalesce(func.sum(TestMetricEntry.skipped), 0),
        )
        .join(ProjectWorkEntry, ProjectWorkEntry.id == TestMetricEntry.work_entry_id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(*conditions)
    ).one()
    executed, passed, failed, blocked, skipped = (int(value) for value in row)
    return {
        "executed": executed,
        "passed": passed,
        "failed": failed,
        "blocked": blocked,
        "skipped": skipped,
    }


def personal(session: Session, access: Access) -> dict[str, Any]:
    actor = access.actor
    today = local_today()
    settings = app_settings.load(session)
    entry = session.scalar(
        select(DailyEntry).where(
            DailyEntry.user_id == actor.id,
            DailyEntry.work_date == today,
            DailyEntry.archived_at.is_(None),
        )
    )
    recent = list(
        session.scalars(
            select(DailyEntry)
            .where(DailyEntry.user_id == actor.id, DailyEntry.archived_at.is_(None))
            .order_by(DailyEntry.work_date.desc())
            .limit(7)
        ).all()
    )
    projects_today = []
    if entry is not None:
        projects_today = list(
            session.scalars(
                select(Project.code)
                .join(ProjectWorkEntry, ProjectWorkEntry.project_id == Project.id)
                .where(ProjectWorkEntry.daily_entry_id == entry.id)
                .distinct()
                .order_by(Project.code)
            ).all()
        )
    mine = or_(
        FailureFollowUp.review_owner_id == actor.id,
        FailureFollowUp.action_owner_id == actor.id,
        FailureFollowUp.created_by_id == actor.id,
    )
    pending_followups = list(
        session.scalars(
            select(FailureFollowUp)
            .where(
                mine,
                FailureFollowUp.archived_at.is_(None),
                FailureFollowUp.review_status.not_in(TERMINAL["followup"]),
            )
            .order_by(FailureFollowUp.due_at)
            .limit(10)
        ).all()
    )
    overdue_actions = list(
        session.scalars(
            select(ActionItem)
            .where(
                ActionItem.owner_id == actor.id,
                ActionItem.archived_at.is_(None),
                ActionItem.status.not_in(TERMINAL["action"]),
                ActionItem.due_date < today,
            )
            .order_by(ActionItem.due_date)
            .limit(10)
        ).all()
    )
    window_start = today - timedelta(days=7)
    expected = working_days(window_start, today - timedelta(days=1), settings.working_weekdays)
    recorded_dates = set(
        session.scalars(
            select(DailyEntry.work_date).where(
                DailyEntry.user_id == actor.id,
                DailyEntry.work_date >= window_start,
                DailyEntry.archived_at.is_(None),
            )
        ).all()
    )
    missing = [day for day in expected if day not in recorded_dates]
    summary = None
    if entry is not None:
        totals = _test_totals(session, [ProjectWorkEntry.daily_entry_id == entry.id])
        pending_lead = session.scalar(
            select(func.count(FailureFollowUp.id)).where(
                FailureFollowUp.daily_entry_id == entry.id,
                FailureFollowUp.review_status == "pending_validation_lead_review",
            )
        )
        summary = daily_summary(
            DailySummaryInput(
                engineer=actor.display_name,
                work_date=entry.work_date,
                project_minutes=entry.calc_project_min,
                project_count=len(projects_today),
                executed=totals["executed"],
                passed=totals["passed"],
                failed=totals["failed"],
                pending_lead_followups=int(pending_lead or 0),
                on_leave=entry.day_status == "on_leave",
            )
        )
    return {
        "today": today,
        "entry": entry,
        "utilization": (
            ratio_pct(entry.calc_productive_min, entry.calc_available_min) if entry else None
        ),
        "projects_today": projects_today,
        "recent": recent,
        "pending_followups": pending_followups,
        "overdue_actions": overdue_actions,
        "missing_days": missing,
        "summary": summary,
        "now": utc_now(),
    }


@dataclass
class TeamFilters:
    start: date
    end: date
    team_id: int | None = None
    user_id: int | None = None
    project_id: int | None = None
    health: str | None = None

    @classmethod
    def from_params(cls, params: Any, session: Session) -> "TeamFilters":
        def parse_date(name: str) -> date | None:
            value = params.get(name)
            if not value:
                return None
            try:
                return date.fromisoformat(value)
            except ValueError as error:
                raise DomainError("invalid_filter", "Dates must use YYYY-MM-DD.") from error

        def parse_int(name: str) -> int | None:
            value = params.get(name)
            return int(value) if value and str(value).isdigit() else None

        exact = parse_date("work_date")
        start = parse_date("start_date")
        end = parse_date("end_date")
        today = local_today()
        if exact:
            start = end = exact
        start = start or end or today
        end = end or start
        if start > end:
            raise DomainError("reverse_date_range", "The start date must be on or before the end.")
        limit = int(app_settings.load(session).max_report_range_days)
        if (end - start).days > limit:
            raise DomainError("range_too_large", f"Choose a range of at most {limit} days.")
        return cls(
            start=start,
            end=end,
            team_id=parse_int("team_id"),
            user_id=parse_int("user_id"),
            project_id=parse_int("project_id"),
            health=params.get("health") or None,
        )


def team(session: Session, access: Access, filters: TeamFilters) -> dict[str, Any]:
    access.require("dashboard.team")
    settings = app_settings.load(session)
    member_query = (
        select(User)
        .join(UserTeamAssignment, UserTeamAssignment.user_id == User.id)
        .where(
            User.is_active.is_(True),
            User.is_system.is_(False),
            UserTeamAssignment.end_date.is_(None),
            access.user_condition("dashboard.team")
            if access.scope("dashboard.team") != "all"
            else User.id.is_not(None),
        )
        .distinct()
        .order_by(User.display_name)
    )
    if access.scope("dashboard.team") == "team":
        member_query = member_query.where(UserTeamAssignment.team_id.in_(access.team_ids or {-1}))
    if filters.team_id:
        member_query = member_query.where(UserTeamAssignment.team_id == filters.team_id)
    if filters.user_id:
        member_query = member_query.where(User.id == filters.user_id)
    members = list(session.scalars(member_query).all())
    member_ids = [member.id for member in members] or [-1]

    entry_conditions = [
        DailyEntry.user_id.in_(member_ids),
        DailyEntry.work_date >= filters.start,
        DailyEntry.work_date <= filters.end,
        DailyEntry.archived_at.is_(None),
    ]
    if filters.project_id:
        entry_conditions.append(
            DailyEntry.id.in_(
                select(ProjectWorkEntry.daily_entry_id).where(
                    ProjectWorkEntry.project_id == filters.project_id
                )
            )
        )
    entries = list(session.scalars(select(DailyEntry).where(*entry_conditions)).all())
    by_user_date = {(entry.user_id, entry.work_date): entry for entry in entries}
    reportable = [entry for entry in entries if entry.status in REPORTABLE_STATUSES]

    days = working_days(filters.start, filters.end, settings.working_weekdays)
    submission_rows = []
    missing_rows = []
    for member in members:
        statuses = [by_user_date.get((member.id, day)) for day in days]
        missing_days = [day for day, entry in zip(days, statuses, strict=True) if entry is None]
        latest = by_user_date.get((member.id, filters.end))
        submission_rows.append({"user": member, "entry": latest, "missing": len(missing_days)})
        if missing_days:
            missing_rows.append({"user": member, "days": missing_days})
    available = sum(entry.calc_available_min for entry in reportable)
    productive = sum(entry.calc_productive_min for entry in reportable)
    over = [
        entry for entry in reportable if entry.calc_total_recorded_min > entry.calc_available_min
    ]
    under = [
        entry
        for entry in reportable
        if entry.calc_available_min > 0 and entry.calc_total_recorded_min < entry.calc_available_min
    ]
    names = {member.id: member.display_name for member in members}

    reportable_conditions = [*entry_conditions, DailyEntry.status.in_(REPORTABLE_STATUSES)]
    allocation = session.execute(
        select(Project.code, func.sum(ProjectWorkEntry.hours_min))
        .join(ProjectWorkEntry, ProjectWorkEntry.project_id == Project.id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(*reportable_conditions)
        .group_by(Project.code)
        .order_by(Project.code)
    ).all()

    test_conditions = list(reportable_conditions)
    if filters.project_id:
        test_conditions.append(ProjectWorkEntry.project_id == filters.project_id)
    tests = _test_totals(session, test_conditions)
    by_category = session.execute(
        select(
            TestingCategory.label,
            func.sum(TestMetricEntry.passed),
            func.sum(TestMetricEntry.failed),
            func.sum(TestMetricEntry.blocked),
            func.sum(TestMetricEntry.executed),
        )
        .join(TestMetricEntry, TestMetricEntry.testing_category_id == TestingCategory.id)
        .join(ProjectWorkEntry, ProjectWorkEntry.id == TestMetricEntry.work_entry_id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(*test_conditions)
        .group_by(TestingCategory.label, TestingCategory.sort_order)
        .order_by(TestingCategory.sort_order)
    ).all()

    project_conditions = [
        Project.archived_at.is_(None),
        Project.status.in_(("onboarding", "active", "on_hold")),
        access.project_condition("report.view")
        if access.scope("report.view") not in ("all", "team")
        else Project.id.is_not(None),
    ]
    if filters.project_id:
        project_conditions.append(Project.id == filters.project_id)
    if filters.health:
        project_conditions.append(Project.current_health == filters.health)
    projects = list(
        session.scalars(select(Project).where(*project_conditions).order_by(Project.code)).all()
    )
    project_ids = [project.id for project in projects] or [-1]
    health_counts: dict[str, int] = defaultdict(int)
    for project in projects:
        health_counts[project.current_health] += 1
    at_risk = [project for project in projects if project.current_health in {"amber", "red"}]

    latest_snapshot_ids = (
        select(func.max(ProjectProgressSnapshot.id))
        .where(ProjectProgressSnapshot.project_id.in_(project_ids))
        .group_by(ProjectProgressSnapshot.project_id)
    )
    snapshots = {
        snapshot.project_id: snapshot
        for snapshot in session.scalars(
            select(ProjectProgressSnapshot).where(
                ProjectProgressSnapshot.id.in_(latest_snapshot_ids)
            )
        ).all()
    }
    today = local_today()
    blockers = list(
        session.scalars(
            select(Blocker)
            .where(
                Blocker.project_id.in_(project_ids),
                Blocker.archived_at.is_(None),
                Blocker.status.not_in(TERMINAL["blocker"]),
            )
            .order_by(Blocker.severity.desc(), Blocker.identified_date)
            .limit(20)
        ).all()
    )
    overdue_actions = list(
        session.scalars(
            select(ActionItem)
            .where(
                ActionItem.project_id.in_(project_ids),
                ActionItem.archived_at.is_(None),
                ActionItem.status.not_in(TERMINAL["action"]),
                ActionItem.due_date < today,
            )
            .order_by(ActionItem.due_date)
            .limit(20)
        ).all()
    )
    pending_followups = list(
        session.scalars(
            select(FailureFollowUp)
            .join(DailyEntry, DailyEntry.id == FailureFollowUp.daily_entry_id)
            .where(
                FailureFollowUp.review_status == "pending_validation_lead_review",
                FailureFollowUp.archived_at.is_(None),
                DailyEntry.user_id.in_(member_ids),
            )
            .order_by(FailureFollowUp.due_at)
            .limit(20)
        ).all()
    )
    awaiting_review = list(
        session.scalars(
            select(DailyEntry)
            .where(
                DailyEntry.status == "submitted",
                DailyEntry.user_id.in_(member_ids),
                DailyEntry.archived_at.is_(None),
            )
            .order_by(DailyEntry.work_date)
            .limit(20)
        ).all()
    )
    health_changes = list(
        session.scalars(
            select(ProjectHealthHistory)
            .where(ProjectHealthHistory.project_id.in_(project_ids))
            .order_by(ProjectHealthHistory.id.desc())
            .limit(10)
        ).all()
    )
    project_names = {project.id: project.code for project in projects}
    utilization = ratio_pct(productive, available)
    summary = team_summary(
        TeamSummaryInput(
            work_date=filters.end,
            expected=len(members) if filters.end in days else 0,
            submitted=sum(
                1
                for member in members
                if (entry := by_user_date.get((member.id, filters.end))) is not None
                and entry.status in REPORTABLE_STATUSES
            ),
            missing=sum(
                1
                for member in members
                if filters.end in days and (member.id, filters.end) not in by_user_date
            ),
            over_capacity=len({entry.user_id for entry in over}),
            utilization_pct=utilization,
        )
    )
    charts = {
        "allocation": {
            "type": "bar",
            "title": "Project allocation (hours)",
            "x_label": "Project",
            "y_label": "Hours",
            "categories": [code for code, _ in allocation],
            "series": [
                {"name": "Hours", "data": [round(minutes / 60, 2) for _, minutes in allocation]}
            ],
        },
        "health": {
            "type": "pie",
            "title": "Active projects by health",
            "data": [
                {"name": label("health", key), "value": value, "key": key}
                for key, value in sorted(health_counts.items())
            ],
        },
        "tests": {
            "type": "stacked",
            "title": "Test execution by category",
            "x_label": "Testing category",
            "y_label": "Tests",
            "categories": [row[0] for row in by_category],
            "series": [
                {"name": "Passed", "data": [int(row[1] or 0) for row in by_category]},
                {"name": "Failed", "data": [int(row[2] or 0) for row in by_category]},
                {"name": "Blocked", "data": [int(row[3] or 0) for row in by_category]},
            ],
        },
        "progress": {
            "type": "bar",
            "title": "Planned versus actual progress (%)",
            "x_label": "Project",
            "y_label": "Progress %",
            "categories": [project.code for project in projects if project.id in snapshots],
            "series": [
                {
                    "name": "Planned",
                    "data": [
                        _bp_float(snapshots[project.id].planned_bp)
                        for project in projects
                        if project.id in snapshots
                    ],
                },
                {
                    "name": "Actual",
                    "data": [
                        _bp_float(snapshots[project.id].approved_bp)
                        for project in projects
                        if project.id in snapshots
                    ],
                },
            ],
        },
    }
    return {
        "filters": filters,
        "members": members,
        "submission_rows": submission_rows,
        "missing_rows": missing_rows,
        "utilization": utilization,
        "available_min": available,
        "productive_min": productive,
        "over": over,
        "under": under,
        "names": names,
        "allocation": [(code, minutes) for code, minutes in allocation],
        "projects": projects,
        "health_counts": dict(health_counts),
        "at_risk": at_risk,
        "snapshots": snapshots,
        "blockers": blockers,
        "overdue_actions": overdue_actions,
        "pending_followups": pending_followups,
        "awaiting_review": awaiting_review,
        "tests": tests,
        "pass_rate": ratio_pct(tests["passed"], tests["executed"]),
        "failure_rate": ratio_pct(tests["failed"], tests["executed"]),
        "by_category": by_category,
        "health_changes": health_changes,
        "project_names": project_names,
        "summary": summary,
        "charts": charts,
        "format_percent": format_percent,
    }


def _bp_float(value: int | None) -> float | None:
    return None if value is None else float(Decimal(value) / Decimal(100))

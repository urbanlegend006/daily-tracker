"""Dashboard aggregations (spec §24). All values come from aggregated, scoped SQL queries."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.sql.elements import ColumnElement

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
    LeavePlan,
    NonWorkingDay,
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
from app.services.dashboard_charts import (
    _automation_velocity_chart,
    _bucket_dates,
    _bucket_label,
    _bucket_start,
    _progress_trend_chart,
    _test_totals,
)
from app.services.progress import REPORTABLE_STATUSES
from app.utils.timeutil import local_now, local_today, utc_now


def _leave_pairs(
    session: Session, user_ids: list[int], start: date, end: date
) -> set[tuple[int, date]]:
    if not user_ids:
        return set()
    plans = session.scalars(
        select(LeavePlan).where(
            LeavePlan.user_id.in_(user_ids),
            LeavePlan.start_date <= end,
            LeavePlan.end_date >= start,
        )
    ).all()
    pairs: set[tuple[int, date]] = set()
    for plan in plans:
        day = max(plan.start_date, start)
        last = min(plan.end_date, end)
        while day <= last:
            pairs.add((plan.user_id, day))
            day += timedelta(days=1)
    return pairs


def entry_reminder(session: Session, actor: User) -> dict[str, Any] | None:
    """Missing-entry banner data: recent missing workdays and today after end-of-day."""
    settings = app_settings.load(session)
    now = local_now()
    today = now.date()
    start = today - timedelta(days=7)
    holidays = _non_working_dates(session, start, today)
    expected = working_days(start, today, settings.working_weekdays, holidays)
    statuses = reportable_statuses(settings)
    recorded = set(
        session.scalars(
            select(DailyEntry.work_date).where(
                DailyEntry.user_id == actor.id,
                DailyEntry.work_date >= start,
                DailyEntry.work_date <= today,
                DailyEntry.status.in_(statuses),
                DailyEntry.archived_at.is_(None),
            )
        ).all()
    )
    leave_pairs = _leave_pairs(session, [actor.id], start, today)
    missing = [
        day
        for day in expected
        if day < today and day not in recorded and (actor.id, day) not in leave_pairs
    ]
    today_draft_id = session.scalar(
        select(DailyEntry.id)
        .where(
            DailyEntry.user_id == actor.id,
            DailyEntry.work_date == today,
            DailyEntry.status == "draft",
            DailyEntry.archived_at.is_(None),
        )
        .order_by(DailyEntry.id.desc())
        .limit(1)
    )
    end_of_day = getattr(settings, "end_of_day_time", "22:00")
    after_cutoff = now.strftime("%H:%M") >= end_of_day
    today_is_working = today in expected and (actor.id, today) not in leave_pairs
    today_due = (
        today_is_working and today not in recorded and today_draft_id is None and after_cutoff
    )
    today_draft = (
        today_is_working and today not in recorded and today_draft_id is not None and after_cutoff
    )
    if not missing and not today_due and not today_draft:
        return None
    return {
        "missing": missing,
        "today_due": today_due,
        "today_draft": today_draft,
        "today_draft_id": today_draft_id if today_draft else None,
        "today": today,
        "end_of_day_time": end_of_day,
    }


def _first_run_checklist(session: Session, actor: User) -> dict[str, Any]:
    """Onboarding checklist shown on the dashboard until every step is done."""
    has_entry = (
        session.scalar(select(DailyEntry.id).where(DailyEntry.user_id == actor.id)) is not None
    )
    has_submitted = (
        session.scalar(
            select(DailyEntry.id).where(
                DailyEntry.user_id == actor.id,
                DailyEntry.status.in_(("submitted", "reviewed", "locked")),
            )
        )
        is not None
    )
    has_leave = (
        session.scalar(select(LeavePlan.id).where(LeavePlan.user_id == actor.id)) is not None
    )
    items = [
        {
            "key": "profile",
            "label": "Add your mobile number to your profile",
            "done": bool(actor.mobile),
            "href": "/account/profile",
        },
        {
            "key": "entry",
            "label": "Record your first daily entry",
            "done": has_entry,
            "href": "/entries/new",
        },
        {
            "key": "submit",
            "label": "Submit a daily entry for review",
            "done": has_submitted,
            "href": "/entries?status=draft",
        },
        {
            "key": "leave",
            "label": "Plan upcoming leave or check the team calendar",
            "done": has_leave,
            "href": "/leaves",
        },
    ]
    return {
        "items": items,
        "complete": all(item["done"] for item in items),
        "remaining": sum(1 for item in items if not item["done"]),
    }


def reportable_statuses(settings: app_settings.RuntimeSettings) -> tuple[str, ...]:
    values = getattr(settings, "reportable_entry_statuses", None) or REPORTABLE_STATUSES
    return tuple(str(value) for value in values)


def working_days(
    start: date,
    end: date,
    weekdays: list[int],
    non_working_dates: set[date] | None = None,
) -> list[date]:
    holidays = non_working_dates or set()
    days = []
    current = start
    while current <= end:
        if current.weekday() in weekdays and current not in holidays:
            days.append(current)
        current += timedelta(days=1)
    return days


def _non_working_dates(session: Session, start: date, end: date) -> set[date]:
    return set(
        session.scalars(
            select(NonWorkingDay.work_date).where(
                NonWorkingDay.work_date >= start, NonWorkingDay.work_date <= end
            )
        ).all()
    )


def _parse_filter_date(params: Any, name: str) -> date | None:
    value = params.get(name)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise DomainError("invalid_filter", "Dates must use YYYY-MM-DD.") from error


@dataclass
class PersonalFilters:
    start: date
    end: date
    period: str = "7"

    @classmethod
    def from_params(cls, params: Any, session: Session) -> "PersonalFilters":
        today = local_today()
        period = str(params.get("personal_period") or "7")
        if period == "custom":
            start = _parse_filter_date(params, "personal_start_date")
            end = _parse_filter_date(params, "personal_end_date")
            if start is None or end is None:
                raise DomainError("custom_range_required", "Choose both dates for a custom range.")
        elif period in {"7", "30", "90"}:
            end = today
            start = end - timedelta(days=int(period) - 1)
        else:
            raise DomainError("invalid_period", "Choose 7, 30, 90 days or a custom range.")
        if start > end:
            raise DomainError("reverse_date_range", "The start date must be on or before the end.")
        if end > today:
            raise DomainError(
                "future_date_range", "Historical dashboard ranges cannot include future dates."
            )
        limit = int(app_settings.load(session).max_report_range_days)
        if (end - start).days + 1 > limit:
            raise DomainError("range_too_large", f"Choose a range of at most {limit} days.")
        return cls(start=start, end=end, period=period)


def personal(
    session: Session,
    access: Access,
    filters: PersonalFilters | None = None,
) -> dict[str, Any]:
    actor = access.actor
    today = local_today()
    filters = filters or PersonalFilters(today - timedelta(days=6), today)
    settings = app_settings.load(session)
    rep_statuses = reportable_statuses(settings)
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
    history_start = max(filters.start, actor.created_at.date())
    holiday_start = min(window_start, filters.start)
    holiday_end = max(today - timedelta(days=1), filters.end)
    all_holidays = _non_working_dates(session, holiday_start, holiday_end)
    reminder_holidays = {d for d in all_holidays if window_start <= d < today}
    expected = working_days(
        window_start,
        today - timedelta(days=1),
        settings.working_weekdays,
        reminder_holidays,
    )
    recorded_dates = set(
        session.scalars(
            select(DailyEntry.work_date).where(
                DailyEntry.user_id == actor.id,
                DailyEntry.work_date >= window_start,
                DailyEntry.work_date < today,
                DailyEntry.status.in_(rep_statuses),
                DailyEntry.archived_at.is_(None),
            )
        ).all()
    )
    leave_pairs = _leave_pairs(session, [actor.id], window_start, today - timedelta(days=1))
    missing = [
        day for day in expected if day not in recorded_dates and (actor.id, day) not in leave_pairs
    ]
    holidays = {d for d in all_holidays if filters.start <= d <= filters.end}
    expected_period_days = (
        working_days(history_start, filters.end, settings.working_weekdays, holidays)
        if history_start <= filters.end
        else []
    )
    history_conditions = [
        DailyEntry.user_id == actor.id,
        DailyEntry.work_date >= filters.start,
        DailyEntry.work_date <= filters.end,
        DailyEntry.status.in_(rep_statuses),
        DailyEntry.archived_at.is_(None),
    ]
    project_scope = access.project_condition("project.view")
    history_entries = list(
        session.scalars(
            select(DailyEntry)
            .options(selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.metrics))
            .where(*history_conditions)
            .order_by(DailyEntry.work_date)
        ).all()
    )
    history_by_date = {item.work_date: item for item in history_entries}
    total_recorded = sum(item.calc_total_recorded_min for item in history_entries)
    total_project = sum(item.calc_project_min for item in history_entries)
    total_productive = sum(item.calc_productive_min for item in history_entries)
    total_available = sum(item.calc_available_min for item in history_entries)
    total_overtime = sum(item.calc_overtime_min for item in history_entries)
    total_unaccounted = sum(item.calc_unaccounted_min for item in history_entries)
    submission_count = sum(
        1 for day in expected_period_days if (item := history_by_date.get(day)) is not None
    )
    test_totals = _test_totals(
        session,
        [*history_conditions, project_scope],
    )
    bucket_daily = (filters.end - filters.start).days < 31
    buckets = _bucket_dates(filters.start, filters.end, daily=bucket_daily)
    bucket_index = {day: index for index, day in enumerate(buckets)}
    recorded_by_bucket = [0] * len(buckets)
    productive_by_bucket = [0] * len(buckets)
    available_by_bucket = [0] * len(buckets)
    for item in history_entries:
        index = bucket_index[_bucket_start(item.work_date, daily=bucket_daily)]
        recorded_by_bucket[index] += item.calc_total_recorded_min
        productive_by_bucket[index] += item.calc_productive_min
        available_by_bucket[index] += item.calc_available_min
    effort_rows = session.execute(
        select(DailyEntry.work_date, Project.code, func.sum(ProjectWorkEntry.hours_min))
        .join(ProjectWorkEntry, ProjectWorkEntry.daily_entry_id == DailyEntry.id)
        .join(Project, Project.id == ProjectWorkEntry.project_id)
        .where(*history_conditions, project_scope)
        .group_by(DailyEntry.work_date, Project.code)
    ).all()
    totals_by_code: dict[str, int] = defaultdict(int)
    for _work_date, code, minutes in effort_rows:
        totals_by_code[code] += int(minutes or 0)
    allocation_rows = sorted(totals_by_code.items(), key=lambda pair: (-pair[1], pair[0]))
    visible_project_min = sum(minutes for _code, minutes in allocation_rows)
    top_allocation = list(allocation_rows[:9])
    other_allocation = sum(minutes for _code, minutes in allocation_rows[9:])
    if other_allocation:
        top_allocation.append(("Other projects", other_allocation))
    project_codes = [code for code, _minutes in top_allocation]
    by_project: dict[tuple[date, str], int] = defaultdict(int)
    for work_date, code, minutes in effort_rows:
        bucket = _bucket_start(work_date, daily=bucket_daily)
        key = code if code in project_codes else "Other projects"
        by_project[(bucket, key)] += int(minutes or 0)
    effort_series = [
        {
            "name": code,
            "data": [
                round(by_project[(day, code)] / 60, 2) if by_project[(day, code)] else 0
                for day in buckets
            ],
        }
        for code in project_codes
    ]
    nonproject_by_bucket = [
        max(0, recorded_by_bucket[index] - sum(by_project[(day, code)] for code in project_codes))
        for index, day in enumerate(buckets)
    ]
    effort_series.append(
        {"name": "Other work", "data": [round(value / 60, 2) for value in nonproject_by_bucket]}
    )
    categories = [_bucket_label(day, daily=bucket_daily) for day in buckets]
    utilization_values = [
        float(ratio_pct(productive_by_bucket[index], available_by_bucket[index]) or Decimal(0))
        if available_by_bucket[index] > 0
        else None
        for index in range(len(buckets))
    ]
    allocation_chart = {
        "type": "pie",
        "title": "Project allocation share (hours)",
        "help": (
            "Share of your total logged project hours by project over the selected period "
            "(submitted, reviewed, and locked entries). Projects beyond the top 9 are grouped "
            "under Other projects."
        ),
        "data": [
            {"name": code, "value": round(minutes / 60, 2)}
            for code, minutes in top_allocation
            if minutes > 0
        ],
    }
    visible_projects = list(
        session.scalars(
            select(Project)
            .where(
                project_scope,
                Project.archived_at.is_(None),
                Project.status == "active",
            )
            .order_by(Project.code)
        ).all()
    )
    project_ids = [project.id for project in visible_projects] or [-1]
    latest_snapshot_ids = (
        select(func.max(ProjectProgressSnapshot.id))
        .where(
            ProjectProgressSnapshot.project_id.in_(project_ids),
            ProjectProgressSnapshot.snapshot_date <= today,
        )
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
    test_chart = {
        "type": "pie",
        "title": "Test outcomes share",
        "help": (
            "Distribution of your executed test outcomes (Passed, Failed, Blocked, Skipped) "
            "across reportable entries in the selected period."
        ),
        "data": [
            {"name": name, "value": test_totals[key]}
            for key, name in (
                ("passed", "Passed"),
                ("failed", "Failed"),
                ("blocked", "Blocked"),
                ("skipped", "Skipped"),
            )
            if test_totals[key] > 0
        ],
    }
    summary = None
    if entry is not None:
        totals = _test_totals(session, [ProjectWorkEntry.daily_entry_id == entry.id, project_scope])
        pending_lead = session.scalar(
            select(func.count(FailureFollowUp.id)).where(
                FailureFollowUp.daily_entry_id == entry.id,
                FailureFollowUp.review_status == "review",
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
    checklist = _first_run_checklist(session, actor)
    return {
        "today": today,
        "entry": entry,
        "checklist": checklist,
        "utilization": (
            ratio_pct(entry.calc_productive_min, entry.calc_available_min) if entry else None
        ),
        "projects_today": projects_today,
        "recent": recent,
        "pending_followups": pending_followups,
        "overdue_actions": overdue_actions,
        "missing_days": missing,
        "filters": filters,
        "history": {
            "recorded_min": total_recorded,
            "project_min": total_project,
            "visible_project_min": visible_project_min,
            "productive_min": total_productive,
            "available_min": total_available,
            "overtime_min": total_overtime,
            "unaccounted_min": total_unaccounted,
            "utilization": ratio_pct(total_productive, total_available),
            "submission_count": submission_count,
            "expected_count": len(expected_period_days),
            "submission_rate": ratio_pct(submission_count, len(expected_period_days)),
            "tests": test_totals,
            "test_pass_rate": ratio_pct(test_totals["passed"], test_totals["executed"]),
            "test_failure_rate": ratio_pct(test_totals["failed"], test_totals["executed"]),
        },
        "visible_projects": visible_projects,
        "snapshots": snapshots,
        "allocation": top_allocation,
        "charts": {
            "effort": {
                "type": "stacked",
                "title": "Recorded effort by period (hours)",
                "help": (
                    "Hours logged per day (or week for ranges over 31 days), stacked by project "
                    "plus non-project work. Includes submitted, reviewed, and locked entries; "
                    "drafts are excluded."
                ),
                "x_label": "Date",
                "y_label": "Hours",
                "categories": categories,
                "series": effort_series,
            },
            "utilization": {
                "type": "line",
                "title": "Capacity utilization by period (%)",
                "help": (
                    "Productive hours ÷ available capacity × 100 per period, where available "
                    "capacity = standard hours minus leave and holidays."
                ),
                "x_label": "Date",
                "y_label": "Utilization %",
                "categories": categories,
                "series": [{"name": "Utilization", "data": utilization_values}],
            },
            "allocation": allocation_chart,
            "tests": test_chart,
            "progress_trend": _progress_trend_chart(
                session, [pr.id for pr in visible_projects], filters.start, filters.end
            ),
            "automation_velocity": _automation_velocity_chart(
                history_entries, filters.start, filters.end
            ),
        },
        "summary": summary,
        "now": utc_now(),
    }


@dataclass
class TeamFilters:
    start: date
    end: date
    period: str = "7"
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
        raw_period = params.get("team_period")
        period = str(raw_period or ("custom" if start or end else "7"))
        if exact:
            start = end = exact
            period = "exact"
        elif period in {"7", "30", "90"}:
            end = today
            start = end - timedelta(days=int(period) - 1)
        elif period == "custom":
            if start is None or end is None:
                raise DomainError("custom_range_required", "Choose both dates for a custom range.")
            start = start or end
            end = end or start
        else:
            raise DomainError("invalid_period", "Choose 7, 30, 90 days or a custom range.")
        assert start is not None and end is not None
        if start > end:
            raise DomainError("reverse_date_range", "The start date must be on or before the end.")
        if end > today:
            raise DomainError(
                "future_date_range", "Historical dashboard ranges cannot include future dates."
            )
        limit = int(app_settings.load(session).max_report_range_days)
        if (end - start).days + 1 > limit:
            raise DomainError("range_too_large", f"Choose a range of at most {limit} days.")
        return cls(
            start=start,
            end=end,
            period=period,
            team_id=parse_int("team_id"),
            user_id=parse_int("user_id"),
            project_id=parse_int("project_id"),
            health=params.get("health") or None,
        )


def team(session: Session, access: Access, filters: TeamFilters) -> dict[str, Any]:
    access.require("dashboard.team")
    settings = app_settings.load(session)
    rep_statuses = reportable_statuses(settings)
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
        if not access.can_on_project("project.view", filters.project_id):
            raise DomainError("forbidden", "This project is outside your scope.", status_code=403)
        entry_conditions.append(
            DailyEntry.id.in_(
                select(ProjectWorkEntry.daily_entry_id).where(
                    ProjectWorkEntry.project_id == filters.project_id
                )
            )
        )
    entries = list(
        session.scalars(
            select(DailyEntry)
            .options(selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.metrics))
            .where(*entry_conditions)
        ).all()
    )
    reportable = [entry for entry in entries if entry.status in rep_statuses]
    holiday_dates = _non_working_dates(session, filters.start, filters.end)
    days = working_days(filters.start, filters.end, settings.working_weekdays, holiday_dates)
    if filters.project_id:
        submission_entries = list(
            session.scalars(
                select(DailyEntry).where(
                    DailyEntry.user_id.in_(member_ids),
                    DailyEntry.work_date >= filters.start,
                    DailyEntry.work_date <= filters.end,
                    DailyEntry.archived_at.is_(None),
                )
            ).all()
        )
    else:
        submission_entries = entries
    by_user_date = {(entry.user_id, entry.work_date): entry for entry in submission_entries}
    team_leave_pairs = _leave_pairs(session, list(member_ids), filters.start, filters.end)
    submission_rows: list[dict[str, Any]] = []
    missing_rows: list[dict[str, Any]] = []
    for member in members:
        statuses = [by_user_date.get((member.id, day)) for day in days]
        missing_days = [
            day
            for day, entry in zip(days, statuses, strict=True)
            if (entry is None or entry.status not in rep_statuses)
            and (member.id, day) not in team_leave_pairs
        ]
        latest = by_user_date.get((member.id, filters.end))
        end_is_holiday = filters.end in holiday_dates
        end_is_weekend = filters.end.weekday() not in settings.working_weekdays
        end_on_leave = (member.id, filters.end) in team_leave_pairs
        submission_rows.append(
            {
                "user": member,
                "entry": latest,
                "missing": len(missing_days),
                "non_working": filters.end not in days,
                "non_working_reason": (
                    "Holiday" if end_is_holiday else ("Weekend" if end_is_weekend else None)
                ),
                "on_leave": end_on_leave,
            }
        )
        if missing_days:
            missing_rows.append({"user": member, "days": missing_days})
    available = sum(entry.calc_available_min for entry in reportable)
    productive = sum(entry.calc_productive_min for entry in reportable)
    project_minutes_total = sum(entry.calc_project_min for entry in reportable)
    if filters.project_id and reportable:
        scoped_statement = (
            select(func.coalesce(func.sum(ProjectWorkEntry.hours_min), 0))
            .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
            .where(
                ProjectWorkEntry.project_id == filters.project_id,
                DailyEntry.id.in_([entry.id for entry in reportable]),
            )
        )
        project_minutes_total = int(session.scalar(scoped_statement) or 0)
    nonproject_minutes_total = sum(entry.calc_non_project_min for entry in reportable)
    over = [
        entry for entry in reportable if entry.calc_total_recorded_min > entry.calc_available_min
    ]
    over_engineer_count = len({entry.user_id for entry in over})
    under = [
        entry
        for entry in reportable
        if entry.calc_available_min > 0 and entry.calc_total_recorded_min < entry.calc_available_min
    ]
    names = {member.id: member.display_name for member in members}
    workday_set = set(days)

    reportable_conditions: list[ColumnElement[bool]] = [
        *entry_conditions,
        DailyEntry.status.in_(rep_statuses),
    ]
    report_scope = access.scope("report.view")
    visible_project_condition: ColumnElement[bool]
    if report_scope == "all" or (report_scope == "team" and access.scope("project.view") == "all"):
        visible_project_condition = Project.id.is_not(None)
    elif report_scope == "team":
        visible_project_condition = access.project_condition("project.view")
    else:
        visible_project_condition = access.project_condition("report.view")
    allocation_conditions = [*reportable_conditions, visible_project_condition]
    if filters.project_id:
        allocation_conditions.append(ProjectWorkEntry.project_id == filters.project_id)
    allocation = session.execute(
        select(Project.code, func.sum(ProjectWorkEntry.hours_min))
        .join(ProjectWorkEntry, ProjectWorkEntry.project_id == Project.id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(*allocation_conditions)
        .group_by(Project.code)
        .order_by(Project.code)
    ).all()

    test_conditions = list(reportable_conditions)
    test_conditions.append(visible_project_condition)
    if filters.project_id:
        test_conditions.append(ProjectWorkEntry.project_id == filters.project_id)
    tests = _test_totals(session, test_conditions)
    by_category = session.execute(
        select(
            TestingCategory.label,
            func.sum(TestMetricEntry.passed),
            func.sum(TestMetricEntry.failed),
            func.sum(TestMetricEntry.blocked),
            func.sum(TestMetricEntry.skipped),
            func.sum(TestMetricEntry.executed),
        )
        .join(TestMetricEntry, TestMetricEntry.testing_category_id == TestingCategory.id)
        .join(ProjectWorkEntry, ProjectWorkEntry.id == TestMetricEntry.work_entry_id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .join(Project, Project.id == ProjectWorkEntry.project_id)
        .where(*test_conditions)
        .group_by(TestingCategory.label, TestingCategory.sort_order)
        .order_by(TestingCategory.sort_order)
    ).all()

    project_conditions: list[ColumnElement[bool]] = [
        Project.archived_at.is_(None),
        Project.status == "active",
        visible_project_condition,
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
                FailureFollowUp.review_status == "review",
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
    expected_entries = sum(
        1 for member in members for day in days if (member.id, day) not in team_leave_pairs
    )
    submitted_entries = sum(
        1
        for entry in submission_entries
        if entry.work_date in workday_set and entry.status in rep_statuses
    )
    summary = team_summary(
        TeamSummaryInput(
            work_date=filters.end,
            expected=sum(
                1
                for member in members
                if filters.end in days and (member.id, filters.end) not in team_leave_pairs
            ),
            submitted=sum(
                1
                for member in members
                if (entry := by_user_date.get((member.id, filters.end))) is not None
                and entry.status in rep_statuses
            ),
            missing=sum(
                1
                for member in members
                if filters.end in days
                and (member.id, filters.end) not in team_leave_pairs
                and (
                    (entry := by_user_date.get((member.id, filters.end))) is None
                    or entry.status not in rep_statuses
                )
            ),
            over_capacity_entries=len(over),
            over_capacity_engineers=over_engineer_count,
            utilization_pct=utilization,
        )
    )
    charts = {
        "effort_trend": {
            "type": "stacked",
            "title": "Recorded effort by period (hours)",
            "help": (
                "Total team hours per day (or week for ranges over 31 days), split into project "
                "work and non-project time. Uses submitted, reviewed, and locked entries."
            ),
            "x_label": "Date",
            "y_label": "Hours",
            "categories": [
                _bucket_label(day, daily=(filters.end - filters.start).days < 31)
                for day in _bucket_dates(
                    filters.start, filters.end, daily=(filters.end - filters.start).days < 31
                )
            ],
            "series": [],
        },
        "utilization_trend": {
            "type": "line",
            "title": "Team capacity utilization by period (%)",
            "help": (
                "Sum of productive team hours ÷ sum of available team capacity × 100 per period "
                "across reportable entries."
            ),
            "x_label": "Date",
            "y_label": "Utilization %",
            "categories": [
                _bucket_label(day, daily=(filters.end - filters.start).days < 31)
                for day in _bucket_dates(
                    filters.start, filters.end, daily=(filters.end - filters.start).days < 31
                )
            ],
            "series": [],
        },
        "allocation": {
            "type": "bar",
            "title": "Project allocation (hours)",
            "help": (
                "Total team hours logged per active project in the selected period from "
                "submitted, reviewed, and locked entries."
            ),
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
            "help": (
                "Count of active projects by current effective health status. Effort rules: "
                f"Green ≤ +{settings.health_effort_amber_overrun_pct:g}% overrun, "
                f"Amber +{settings.health_effort_amber_overrun_pct:g}% to "
                f"+{settings.health_effort_red_overrun_pct:g}%, "
                f"Red > +{settings.health_effort_red_overrun_pct:g}% vs. estimated effort to date."
            ),
            "data": [
                {"name": label("health", key), "value": health_counts[key], "key": key}
                for key in ("green", "amber", "red", "on_hold", "completed", "not_assessed")
                if key in health_counts
            ],
        },
        "tests": {
            "type": "stacked",
            "title": "Test execution by category",
            "help": (
                "Executed test counts grouped by testing category and outcome (Passed, Failed, "
                "Blocked, Skipped) across reportable entries in scope."
            ),
            "x_label": "Testing category",
            "y_label": "Tests",
            "categories": [row[0] for row in by_category],
            "series": [
                {"name": "Passed", "data": [int(row[1] or 0) for row in by_category]},
                {"name": "Failed", "data": [int(row[2] or 0) for row in by_category]},
                {"name": "Blocked", "data": [int(row[3] or 0) for row in by_category]},
                {"name": "Skipped", "data": [int(row[4] or 0) for row in by_category]},
            ],
        },
        "progress": {
            "type": "bar",
            "title": "Current progress by project (%)",
            "help": (
                "Latest snapshot planned % vs. approved actual % side by side for each active "
                "project. Compare with Portfolio average progress trend for history over time."
            ),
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
    trend_dates = _bucket_dates(
        filters.start,
        filters.end,
        daily=(filters.end - filters.start).days < 31,
    )
    trend_index = {day: index for index, day in enumerate(trend_dates)}
    project_minutes = [0] * len(trend_dates)
    nonproject_minutes = [0] * len(trend_dates)
    productive_minutes = [0] * len(trend_dates)
    available_minutes = [0] * len(trend_dates)
    for entry in reportable:
        index = trend_index[
            _bucket_start(entry.work_date, daily=(filters.end - filters.start).days < 31)
        ]
        if filters.project_id is None:
            project_minutes[index] += entry.calc_project_min
        else:
            project_minutes[index] += sum(
                work.hours_min for work in entry.works if work.project_id == filters.project_id
            )
        nonproject_minutes[index] += entry.calc_non_project_min
        productive_minutes[index] += entry.calc_productive_min
        available_minutes[index] += entry.calc_available_min
    charts["effort_trend"]["series"] = [
        {"name": "Project work", "data": [round(value / 60, 2) for value in project_minutes]},
        {"name": "Non-project", "data": [round(value / 60, 2) for value in nonproject_minutes]},
    ]
    charts["utilization_trend"]["series"] = [
        {
            "name": "Utilization",
            "data": [
                float(ratio_pct(productive_minutes[index], available_minutes[index]) or Decimal(0))
                if available_minutes[index] > 0
                else None
                for index in range(len(trend_dates))
            ],
        }
    ]
    charts["progress_trend"] = _progress_trend_chart(
        session, [pr.id for pr in projects], filters.start, filters.end
    )
    charts["automation_velocity"] = _automation_velocity_chart(
        reportable, filters.start, filters.end, project_id=filters.project_id
    )
    return {
        "filters": filters,
        "members": members,
        "submission_rows": submission_rows,
        "missing_rows": missing_rows,
        "missing_entry_count": sum(len(row["days"]) for row in missing_rows),
        "utilization": utilization,
        "submission_rate": ratio_pct(submitted_entries, expected_entries),
        "submitted_entries": submitted_entries,
        "expected_entries": expected_entries,
        "available_min": available,
        "productive_min": productive,
        "project_min": project_minutes_total,
        "nonproject_min": nonproject_minutes_total,
        "over": over,
        "over_engineer_count": over_engineer_count,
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


def build_next_actions(
    personal: dict[str, Any],
    team: dict[str, Any] | None,
    *,
    scope: str = "personal",
    can_review: bool = False,
    limit: int = 5,
) -> list[dict[str, str]]:
    """Assemble a short, prioritised action queue from existing dashboard payloads."""
    actions: list[dict[str, str]] = []
    today = personal.get("today")

    if team is not None and can_review:
        names = team.get("names", {})
        for entry in team.get("awaiting_review", []) or []:
            age = (today - entry.work_date).days if today is not None else 0
            actions.append(
                {
                    "kind": "review",
                    "label": "Review",
                    "title": f"Review {entry.entry_code}",
                    "meta": (
                        f"{names.get(entry.user_id, 'Team member')} · "
                        f"{entry.work_date:%d %b %Y} · {age} d old"
                    ),
                    "href": f"/entries/{entry.id}",
                    "tone": "blue",
                }
            )

    if scope == "team" and team is not None:
        overdue_source = team.get("overdue_actions", []) or []
        followup_source = team.get("pending_followups", []) or []
        for item in overdue_source:
            actions.append(
                {
                    "kind": "overdue_action",
                    "label": "Overdue",
                    "title": item.description[:120],
                    "meta": f"Action item · due {item.due_date:%d %b %Y}",
                    "href": f"/raid/actions/{item.id}",
                    "tone": "red",
                }
            )
        for item in followup_source:
            due = item.due_at
            due_text = due.strftime("%d %b %Y %H:%M") if due is not None else "No due date"
            actions.append(
                {
                    "kind": "followup",
                    "label": "Follow-up",
                    "title": item.failure_summary[:120],
                    "meta": f"Failed-test follow-up · due {due_text}",
                    "href": f"/followups/{item.id}",
                    "tone": "amber",
                }
            )
        project_names = team.get("project_names", {})
        for project in team.get("at_risk", []) or []:
            actions.append(
                {
                    "kind": "at_risk",
                    "label": "At risk",
                    "title": f"{project.code} — {project.name}",
                    "meta": "Project assessed amber or red",
                    "href": f"/projects/{project.id}",
                    "tone": project.current_health
                    if project.current_health in {"green", "amber", "red"}
                    else "amber",
                }
            )
        for item in team.get("blockers", []) or []:
            severity = getattr(item, "severity", "") or ""
            actions.append(
                {
                    "kind": "blocker",
                    "label": "Blocker",
                    "title": str(item.title)[:120],
                    "meta": f"Active blocker · {project_names.get(item.project_id, 'Project')}",
                    "href": f"/raid/blockers/{item.id}",
                    "tone": "red" if severity in {"critical", "high"} else "amber",
                }
            )
    else:
        for item in personal.get("overdue_actions", []) or []:
            actions.append(
                {
                    "kind": "overdue_action",
                    "label": "Overdue",
                    "title": item.description[:120],
                    "meta": f"Action item · due {item.due_date:%d %b %Y}",
                    "href": f"/raid/actions/{item.id}",
                    "tone": "red",
                }
            )
        for item in personal.get("pending_followups", []) or []:
            due = item.due_at
            due_text = due.strftime("%d %b %Y %H:%M") if due is not None else "No due date"
            actions.append(
                {
                    "kind": "followup",
                    "label": "Follow-up",
                    "title": item.failure_summary[:120],
                    "meta": f"Failed-test follow-up · due {due_text}",
                    "href": f"/followups/{item.id}",
                    "tone": "amber",
                }
            )
    return actions[:limit]


def _bp_float(value: int | None) -> float | None:
    return None if value is None else float(Decimal(value) / Decimal(100))

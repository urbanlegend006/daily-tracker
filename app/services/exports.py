"""CSV exports (spec §31). Columns are documented in docs/csv-data-dictionary.md."""

import csv
import io
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.calculations.capacity import ratio_pct
from app.calculations.overdue import is_overdue_at, is_overdue_date
from app.calculations.rates import metric_rates
from app.domain.choices import TERMINAL
from app.domain.errors import DomainError
from app.models import (
    ActionItem,
    ActivityType,
    Blocker,
    DailyEntry,
    Dependency,
    FailureFollowUp,
    Project,
    ProjectPhase,
    ProjectProgressSnapshot,
    ProjectWorkEntry,
    Risk,
    TestingCategory,
    TestMetricEntry,
    User,
)
from app.permissions.policy import Access
from app.schemas.entries import COUNT_FIELDS
from app.services import app_settings
from app.services.search import ActivityFilters, entry_conditions
from app.utils.timeutil import local_today, utc_now

BATCH = 500


def cell(value: Any) -> Any:
    """Stable, numeric-looking CSV values; empty string for missing / not applicable."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        if not value.is_finite():
            return ""
        return f"{value.quantize(Decimal('0.01')).normalize():f}"
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def hours(minutes: int | None) -> Any:
    return cell(None if minutes is None else Decimal(minutes) / Decimal(60))


def pct_bp(value: int | None) -> Any:
    return cell(None if value is None else Decimal(value) / Decimal(100))


def stream_csv(header: list[str], rows: Iterable[list[Any]]) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    buffer.write("\ufeff")
    writer.writerow(header)
    for row in rows:
        writer.writerow([cell(value) for value in row])
        if buffer.tell() > 64_000:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)
    yield buffer.getvalue()


@dataclass(frozen=True)
class Dataset:
    title: str
    description: str
    header: list[str]
    builder: Callable[[Session, Access, ActivityFilters], Iterable[list[Any]]]
    permission: str = "report.export"


def _range(filters: ActivityFilters, session: Session) -> tuple[date, date]:
    settings = app_settings.load(session)
    end = filters.end_date or filters.work_date or local_today()
    start = filters.start_date or filters.work_date or (end - timedelta(days=30))
    if start > end:
        raise DomainError("reverse_date_range", "The start date must be on or before the end date.")
    if (end - start).days + 1 > int(settings.max_report_range_days):
        raise DomainError(
            "range_too_large",
            f"Choose a range of at most {settings.max_report_range_days} days.",
        )
    return start, end


def _daily_rows(session: Session, access: Access, filters: ActivityFilters) -> Iterator[list[Any]]:
    statement = (
        select(DailyEntry, User.username, User.display_name)
        .join(User, User.id == DailyEntry.user_id)
        .where(*entry_conditions(filters, access))
        .order_by(DailyEntry.work_date, User.display_name)
        .execution_options(yield_per=BATCH)
    )
    for entry, username, display_name in session.execute(statement):
        yield [
            entry.id,
            entry.entry_code,
            entry.work_date,
            entry.user_id,
            username,
            display_name,
            entry.job_function,
            entry.status,
            entry.day_status,
            hours(entry.standard_capacity_min),
            hours(entry.leave_min),
            hours(entry.holiday_min),
            hours(entry.meeting_min),
            hours(entry.training_min),
            hours(entry.admin_min),
            hours(entry.support_min),
            hours(entry.other_non_project_min),
            hours(entry.calc_project_min),
            hours(entry.calc_non_project_min),
            hours(entry.calc_total_recorded_min),
            hours(entry.calc_available_min),
            hours(entry.calc_productive_min),
            cell(ratio_pct(entry.calc_productive_min, entry.calc_available_min)),
            cell(ratio_pct(entry.calc_project_min, entry.calc_available_min)),
            hours(entry.calc_overtime_min),
            hours(entry.calc_unaccounted_min),
            entry.submitted_at,
            entry.reviewed_at,
        ]


DAILY_HEADER = [
    "entry_id",
    "entry_code",
    "work_date",
    "user_id",
    "username",
    "engineer",
    "job_function",
    "entry_status",
    "day_status",
    "standard_capacity_hours",
    "leave_hours",
    "holiday_hours",
    "meeting_hours",
    "training_hours",
    "admin_hours",
    "support_hours",
    "other_hours",
    "project_hours",
    "non_project_hours",
    "total_recorded_hours",
    "available_capacity_hours",
    "productive_hours",
    "capacity_utilization_pct",
    "project_allocation_utilization_pct",
    "overtime_hours",
    "unaccounted_hours",
    "submitted_at_utc",
    "reviewed_at_utc",
]


def _work_statement(filters: ActivityFilters, access: Access) -> Any:
    return (
        select(
            ProjectWorkEntry,
            DailyEntry,
            User.display_name,
            Project.code,
            Project.name,
            ActivityType.label,
            ProjectPhase.name,
        )
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .join(User, User.id == DailyEntry.user_id)
        .join(Project, Project.id == ProjectWorkEntry.project_id)
        .join(ActivityType, ActivityType.id == ProjectWorkEntry.activity_type_id)
        .outerjoin(ProjectPhase, ProjectPhase.id == ProjectWorkEntry.phase_id)
        .where(*entry_conditions(filters, access), *filters.work_conditions())
    )


def _work_rows(session: Session, access: Access, filters: ActivityFilters) -> Iterator[list[Any]]:
    statement = (
        _work_statement(filters, access)
        .order_by(DailyEntry.work_date, User.display_name, ProjectWorkEntry.id)
        .execution_options(yield_per=BATCH)
    )
    for work, entry, engineer, code, name, activity, phase in session.execute(statement):
        yield [
            work.id,
            work.work_code,
            entry.id,
            entry.entry_code,
            entry.work_date,
            entry.user_id,
            engineer,
            entry.status,
            work.project_id,
            code,
            name,
            phase,
            work.workstream,
            work.module,
            work.feature_component,
            activity,
            work.title,
            hours(work.hours_min),
            work.status,
            pct_bp(work.work_item_progress_bp),
            work.has_blocker,
            work.has_risk,
            work.has_dependency,
            work.assignment_warning,
            work.work_completed,
            work.work_pending,
            work.next_planned_activity,
        ]


WORK_HEADER = [
    "work_entry_id",
    "work_code",
    "entry_id",
    "entry_code",
    "work_date",
    "user_id",
    "engineer",
    "entry_status",
    "project_id",
    "project_code",
    "project_name",
    "phase",
    "workstream",
    "module",
    "feature_component",
    "activity_type",
    "activity_title",
    "hours",
    "work_status",
    "work_item_progress_pct",
    "has_blocker",
    "has_risk",
    "has_dependency",
    "unassigned_project_warning",
    "work_completed",
    "work_pending",
    "next_planned_activity",
]


def _metric_rows(session: Session, access: Access, filters: ActivityFilters) -> Iterator[list[Any]]:
    statement = (
        select(
            TestMetricEntry,
            ProjectWorkEntry,
            DailyEntry,
            User.display_name,
            Project.code,
            TestingCategory.label,
        )
        .join(ProjectWorkEntry, ProjectWorkEntry.id == TestMetricEntry.work_entry_id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .join(User, User.id == DailyEntry.user_id)
        .join(Project, Project.id == ProjectWorkEntry.project_id)
        .join(TestingCategory, TestingCategory.id == TestMetricEntry.testing_category_id)
        .where(
            *entry_conditions(filters, access),
            *filters.work_conditions(),
            *filters.metric_conditions(),
        )
        .order_by(DailyEntry.work_date, User.display_name, TestMetricEntry.id)
        .execution_options(yield_per=BATCH)
    )
    for metric, work, entry, engineer, code, category in session.execute(statement):
        counts = {name: getattr(metric, name) for name in COUNT_FIELDS}
        rates = metric_rates(counts)
        yield [
            metric.id,
            work.id,
            work.work_code,
            entry.id,
            entry.entry_code,
            entry.work_date,
            engineer,
            entry.status,
            code,
            category,
            metric.execution_type,
            metric.test_suite,
            metric.module,
            metric.feature,
            metric.component,
            *[counts[name] for name in COUNT_FIELDS],
            *[cell(rates[name]) for name in METRIC_RATE_COLUMNS],
            metric.variance_explanation,
        ]


METRIC_RATE_COLUMNS = (
    "pass_rate",
    "failure_rate",
    "blocked_rate",
    "execution_progress",
    "design_progress",
    "review_progress",
    "automation_progress",
    "defect_closure_rate",
)
METRIC_HEADER = [
    "metric_id",
    "work_entry_id",
    "work_code",
    "entry_id",
    "entry_code",
    "work_date",
    "engineer",
    "entry_status",
    "project_code",
    "testing_category",
    "execution_type",
    "test_suite",
    "module",
    "feature",
    "component",
    *COUNT_FIELDS,
    *[f"{name}_pct" for name in METRIC_RATE_COLUMNS],
    "variance_explanation",
]


def _utilization_rows(
    session: Session, access: Access, filters: ActivityFilters
) -> Iterator[list[Any]]:
    start, end = _range(filters, session)
    ranged = ActivityFilters(
        **{**filters.__dict__, "start_date": start, "end_date": end, "work_date": None}
    )
    statement = (
        select(
            User.id,
            User.username,
            User.display_name,
            func.count(DailyEntry.id),
            func.sum(DailyEntry.calc_available_min),
            func.sum(DailyEntry.calc_total_recorded_min),
            func.sum(DailyEntry.calc_productive_min),
            func.sum(DailyEntry.calc_project_min),
            func.sum(DailyEntry.calc_overtime_min),
            func.sum(DailyEntry.calc_unaccounted_min),
            func.sum(
                case(
                    (DailyEntry.calc_total_recorded_min > DailyEntry.calc_available_min, 1), else_=0
                )
            ),
        )
        .join(User, User.id == DailyEntry.user_id)
        .where(
            *entry_conditions(ranged, access),
            DailyEntry.status.in_(app_settings.reportable_statuses(session)),
        )
        .group_by(User.id, User.username, User.display_name)
        .order_by(User.display_name)
    )
    for row in session.execute(statement):
        user_id, username, name, days, available, recorded, productive, project, ot, ua, over = row
        yield [
            user_id,
            username,
            name,
            start,
            end,
            days,
            hours(available),
            hours(recorded),
            hours(productive),
            hours(project),
            cell(ratio_pct(productive, available)),
            cell(ratio_pct(project, available)),
            hours(ot),
            hours(ua),
            over,
        ]


UTILIZATION_HEADER = [
    "user_id",
    "username",
    "engineer",
    "period_start",
    "period_end",
    "reportable_entries",
    "available_capacity_hours",
    "total_recorded_hours",
    "productive_hours",
    "project_hours",
    "capacity_utilization_pct",
    "project_allocation_utilization_pct",
    "overtime_hours",
    "unaccounted_hours",
    "days_over_capacity",
]


def _effort_rows(session: Session, access: Access, filters: ActivityFilters) -> Iterator[list[Any]]:
    start, end = _range(filters, session)
    ranged = ActivityFilters(
        **{**filters.__dict__, "start_date": start, "end_date": end, "work_date": None}
    )
    statement = (
        select(
            Project.id,
            Project.code,
            Project.name,
            User.display_name,
            ActivityType.label,
            func.count(ProjectWorkEntry.id),
            func.sum(ProjectWorkEntry.hours_min),
        )
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .join(User, User.id == DailyEntry.user_id)
        .join(Project, Project.id == ProjectWorkEntry.project_id)
        .join(ActivityType, ActivityType.id == ProjectWorkEntry.activity_type_id)
        .where(
            *entry_conditions(ranged, access),
            *ranged.work_conditions(),
            DailyEntry.status.in_(app_settings.reportable_statuses(session)),
        )
        .group_by(Project.id, Project.code, Project.name, User.display_name, ActivityType.label)
        .order_by(Project.code, User.display_name, ActivityType.label)
    )
    for project_id, code, name, engineer, activity, count, minutes in session.execute(statement):
        yield [project_id, code, name, start, end, engineer, activity, count, hours(minutes)]


EFFORT_HEADER = [
    "project_id",
    "project_code",
    "project_name",
    "period_start",
    "period_end",
    "engineer",
    "activity_type",
    "work_entries",
    "hours",
]


def _project_scope(access: Access, filters: ActivityFilters) -> list[Any]:
    conditions = [access.project_condition()]
    if filters.project_id:
        conditions.append(Project.id == filters.project_id)
    return conditions


def _progress_rows(
    session: Session, access: Access, filters: ActivityFilters
) -> Iterator[list[Any]]:
    statement = (
        select(ProjectProgressSnapshot, Project.code, Project.name)
        .join(Project, Project.id == ProjectProgressSnapshot.project_id)
        .where(*_project_scope(access, filters))
    )
    if filters.start_date:
        statement = statement.where(ProjectProgressSnapshot.snapshot_date >= filters.start_date)
    if filters.end_date:
        statement = statement.where(ProjectProgressSnapshot.snapshot_date <= filters.end_date)
    statement = statement.order_by(
        Project.code, ProjectProgressSnapshot.snapshot_date, ProjectProgressSnapshot.id
    )
    for snap, code, name in session.execute(statement):
        yield [
            snap.id,
            snap.project_id,
            code,
            name,
            snap.snapshot_date,
            pct_bp(snap.planned_bp),
            pct_bp(snap.calculated_bp),
            pct_bp(snap.approved_bp),
            pct_bp(snap.schedule_variance_bp),
            pct_bp(snap.phase_progress_bp),
            pct_bp(snap.test_planning_bp),
            pct_bp(snap.test_design_bp),
            pct_bp(snap.test_execution_bp),
            pct_bp(snap.automation_bp),
            pct_bp(snap.defect_resolution_bp),
            hours(snap.planned_effort_to_date_min),
            hours(snap.actual_effort_min),
            hours(snap.effort_remaining_min),
            hours(snap.effort_variance_min),
            snap.forecast_completion_date,
            snap.is_override,
            snap.override_reason,
            snap.rule_version,
        ]


PROGRESS_HEADER = [
    "snapshot_id",
    "project_id",
    "project_code",
    "project_name",
    "snapshot_date",
    "planned_progress_pct",
    "calculated_progress_pct",
    "approved_progress_pct",
    "schedule_variance_pct_points",
    "phase_progress_pct",
    "test_planning_pct",
    "test_design_pct",
    "test_execution_pct",
    "automation_pct",
    "defect_resolution_pct",
    "planned_effort_to_date_hours",
    "actual_effort_to_date_hours",
    "effort_remaining_hours",
    "effort_variance_hours",
    "forecast_completion_date",
    "is_override",
    "override_reason",
    "rule_version",
]


def _owner_alias() -> Any:
    return aliased(User)


def _scope_dates(filters: ActivityFilters) -> tuple[date | None, date | None]:
    if filters.work_date:
        return filters.work_date, filters.work_date
    return filters.start_date, filters.end_date


def _risk_blocker_rows(
    session: Session, access: Access, filters: ActivityFilters
) -> Iterator[list[Any]]:
    today = local_today()
    owner = _owner_alias()
    start, end = _scope_dates(filters)
    risk_conditions = [Risk.archived_at.is_(None), *_project_scope(access, filters)]
    if start:
        risk_conditions.append(Risk.identified_date >= start)
    if end:
        risk_conditions.append(Risk.identified_date <= end)
    if filters.user_id:
        risk_conditions.append(Risk.owner_id == filters.user_id)
    risks = (
        select(Risk, Project.code, owner.display_name)
        .join(Project, Project.id == Risk.project_id)
        .outerjoin(owner, owner.id == Risk.owner_id)
        .where(*risk_conditions)
        .order_by(Project.code, Risk.id)
    )
    for risk, code, owner_name in session.execute(risks):
        yield [
            "risk",
            risk.id,
            risk.project_id,
            code,
            risk.title,
            risk.category,
            risk.probability,
            risk.impact,
            risk.risk_score,
            risk.severity,
            risk.status,
            owner_name,
            risk.identified_date,
            risk.target_date,
            risk.closed_date,
            is_overdue_date("risk", risk.status, risk.target_date, today),
            risk.mitigation_plan,
        ]
    owner = _owner_alias()
    blocker_conditions = [Blocker.archived_at.is_(None), *_project_scope(access, filters)]
    if start:
        blocker_conditions.append(Blocker.identified_date >= start)
    if end:
        blocker_conditions.append(Blocker.identified_date <= end)
    if filters.user_id:
        blocker_conditions.append(Blocker.owner_id == filters.user_id)
    blockers = (
        select(Blocker, Project.code, owner.display_name)
        .join(Project, Project.id == Blocker.project_id)
        .outerjoin(owner, owner.id == Blocker.owner_id)
        .where(*blocker_conditions)
        .order_by(Project.code, Blocker.id)
    )
    for blocker, code, owner_name in session.execute(blockers):
        yield [
            "blocker",
            blocker.id,
            blocker.project_id,
            code,
            blocker.title,
            None,
            None,
            None,
            None,
            blocker.severity,
            blocker.status,
            owner_name,
            blocker.identified_date,
            blocker.target_resolution_date,
            blocker.actual_resolution_date,
            is_overdue_date("blocker", blocker.status, blocker.target_resolution_date, today),
            blocker.resolution,
        ]


RISK_BLOCKER_HEADER = [
    "item_type",
    "item_id",
    "project_id",
    "project_code",
    "title",
    "risk_category",
    "probability",
    "impact",
    "risk_score",
    "severity",
    "status",
    "owner",
    "identified_date",
    "target_date",
    "closed_or_resolved_date",
    "is_overdue",
    "mitigation_or_resolution",
]


def _dependency_rows(
    session: Session, access: Access, filters: ActivityFilters
) -> Iterator[list[Any]]:
    today = local_today()
    owner = _owner_alias()
    start, end = _scope_dates(filters)
    conditions = [Dependency.archived_at.is_(None), *_project_scope(access, filters)]
    if start:
        conditions.append(Dependency.required_by_date >= start)
    if end:
        conditions.append(Dependency.required_by_date <= end)
    if filters.user_id:
        conditions.append(Dependency.owner_id == filters.user_id)
    statement = (
        select(Dependency, Project.code, owner.display_name)
        .join(Project, Project.id == Dependency.project_id)
        .outerjoin(owner, owner.id == Dependency.owner_id)
        .where(*conditions)
        .order_by(Project.code, Dependency.required_by_date)
    )
    for item, code, owner_name in session.execute(statement):
        yield [
            item.id,
            item.project_id,
            code,
            item.dependency_type,
            item.is_external,
            owner_name or item.owner_text,
            item.description,
            item.required_by_date,
            item.status,
            is_overdue_date("dependency", item.status, item.required_by_date, today),
            item.impact_if_delayed,
        ]


DEPENDENCY_HEADER = [
    "dependency_id",
    "project_id",
    "project_code",
    "dependency_type",
    "is_external",
    "owner",
    "description",
    "required_by_date",
    "status",
    "is_overdue",
    "impact_if_delayed",
]


def _action_rows(session: Session, access: Access, filters: ActivityFilters) -> Iterator[list[Any]]:
    today = local_today()
    owner = _owner_alias()
    start, end = _scope_dates(filters)
    conditions = [ActionItem.archived_at.is_(None), *_project_scope(access, filters)]
    if start:
        conditions.append(ActionItem.due_date >= start)
    if end:
        conditions.append(ActionItem.due_date <= end)
    if filters.user_id:
        conditions.append(ActionItem.owner_id == filters.user_id)
    statement = (
        select(ActionItem, Project.code, owner.display_name)
        .join(Project, Project.id == ActionItem.project_id)
        .join(owner, owner.id == ActionItem.owner_id)
        .where(*conditions)
        .order_by(Project.code, ActionItem.due_date)
    )
    for item, code, owner_name in session.execute(statement):
        related = next(
            (
                f"{kind}:{getattr(item, column)}"
                for kind, column in (
                    ("risk", "risk_id"),
                    ("blocker", "blocker_id"),
                    ("followup", "followup_id"),
                    ("dependency", "dependency_id"),
                )
                if getattr(item, column)
            ),
            None,
        )
        yield [
            item.id,
            item.project_id,
            code,
            related,
            item.description,
            owner_name,
            item.assigned_date,
            item.due_date,
            item.priority,
            item.status,
            item.completion_date,
            is_overdue_date("action", item.status, item.due_date, today),
            item.closure_evidence,
        ]


ACTION_HEADER = [
    "action_id",
    "project_id",
    "project_code",
    "related_item",
    "description",
    "owner",
    "assigned_date",
    "due_date",
    "priority",
    "status",
    "completion_date",
    "is_overdue",
    "closure_evidence",
]


def _followup_rows(
    session: Session, access: Access, filters: ActivityFilters
) -> Iterator[list[Any]]:
    now = utc_now()
    reviewer = aliased(User)
    action_owner = aliased(User)
    owners = or_(
        FailureFollowUp.review_owner_id == access.actor.id,
        FailureFollowUp.action_owner_id == access.actor.id,
        FailureFollowUp.created_by_id == access.actor.id,
    )
    linked_filter = and_(
        FailureFollowUp.daily_entry_id.is_not(None),
        *entry_conditions(filters, access),
    )
    entry_only_active = any(
        value is not None
        for value in (
            filters.work_date,
            filters.team_id,
            filters.job_function,
            filters.entry_status,
            filters.phase_id,
            filters.activity_type_id,
            filters.work_status,
            filters.testing_category_id,
            filters.execution_type,
            filters.has_risk,
            filters.has_blocker,
        )
    )
    if entry_only_active:
        scope_filter = linked_filter
    else:
        standalone_conditions: list[Any] = [
            FailureFollowUp.daily_entry_id.is_(None),
            or_(owners, access.project_condition()),
        ]
        if filters.start_date:
            standalone_conditions.append(FailureFollowUp.target_review_date >= filters.start_date)
        if filters.end_date:
            standalone_conditions.append(FailureFollowUp.target_review_date <= filters.end_date)
        if filters.project_id:
            standalone_conditions.append(FailureFollowUp.project_id == filters.project_id)
        if filters.user_id:
            standalone_conditions.append(
                or_(
                    FailureFollowUp.review_owner_id == filters.user_id,
                    FailureFollowUp.action_owner_id == filters.user_id,
                    FailureFollowUp.created_by_id == filters.user_id,
                )
            )
        if filters.review_status:
            standalone_conditions.append(FailureFollowUp.review_status == filters.review_status)
        if filters.overdue_followup is not None:
            overdue = and_(
                FailureFollowUp.due_at < now,
                FailureFollowUp.review_status.not_in(TERMINAL["followup"]),
            )
            standalone_conditions.append(overdue if filters.overdue_followup else ~overdue)
        scope_filter = or_(linked_filter, and_(*standalone_conditions))

    statement = (
        select(
            FailureFollowUp,
            Project.code,
            DailyEntry.work_date,
            User.display_name,
            reviewer.display_name,
            action_owner.display_name,
        )
        .outerjoin(DailyEntry, DailyEntry.id == FailureFollowUp.daily_entry_id)
        .outerjoin(User, User.id == DailyEntry.user_id)
        .join(Project, Project.id == FailureFollowUp.project_id)
        .join(reviewer, reviewer.id == FailureFollowUp.review_owner_id)
        .outerjoin(action_owner, action_owner.id == FailureFollowUp.action_owner_id)
        .where(FailureFollowUp.archived_at.is_(None), scope_filter)
        .order_by(FailureFollowUp.due_at)
    )
    for item, code, work_date, engineer, review_owner, owner in session.execute(statement):
        yield [
            item.id,
            item.project_id,
            code,
            item.daily_entry_id,
            work_date,
            engineer,
            item.metric_id,
            item.failure_summary,
            item.affected_tests,
            item.failure_category,
            item.root_cause_status,
            item.review_status,
            review_owner,
            owner,
            item.target_review_date,
            item.due_at,
            item.completed_at,
            item.priority,
            is_overdue_at("followup", item.review_status, item.due_at, now),
            item.resolution,
        ]


FOLLOWUP_HEADER = [
    "followup_id",
    "project_id",
    "project_code",
    "entry_id",
    "work_date",
    "engineer",
    "metric_id",
    "failure_summary",
    "affected_tests",
    "failure_category",
    "root_cause_status",
    "review_status",
    "review_owner",
    "action_owner",
    "target_review_date",
    "due_at_utc",
    "completed_at_utc",
    "priority",
    "is_overdue",
    "resolution",
]

DATASETS: dict[str, Dataset] = {
    "daily-activity": Dataset(
        "Daily activity", "One row per daily entry.", DAILY_HEADER, _daily_rows
    ),
    "project-work": Dataset(
        "Project work", "One row per project-work entry.", WORK_HEADER, _work_rows
    ),
    "test-metrics": Dataset(
        "Test metrics", "One row per test-metric group with rates.", METRIC_HEADER, _metric_rows
    ),
    "engineer-utilization": Dataset(
        "Engineer utilization",
        "Capacity totals per engineer over the date range.",
        UTILIZATION_HEADER,
        _utilization_rows,
    ),
    "project-effort": Dataset(
        "Project effort",
        "Hours per project, engineer and activity type over the date range.",
        EFFORT_HEADER,
        _effort_rows,
    ),
    "project-progress": Dataset(
        "Project progress", "Progress snapshots.", PROGRESS_HEADER, _progress_rows
    ),
    "risks-blockers": Dataset(
        "Risks and blockers",
        "Risks and blockers in scope.",
        RISK_BLOCKER_HEADER,
        _risk_blocker_rows,
    ),
    "dependencies": Dataset(
        "Dependencies", "Project dependencies.", DEPENDENCY_HEADER, _dependency_rows
    ),
    "action-items": Dataset("Action items", "Project action items.", ACTION_HEADER, _action_rows),
    "failure-follow-ups": Dataset(
        "Failure follow-ups", "Failed-test follow-ups.", FOLLOWUP_HEADER, _followup_rows
    ),
}


RANGED_DATASETS = frozenset({"engineer-utilization", "project-effort"})

DATASET_FILTER_SUPPORT: dict[str, str] = {
    "daily-activity": "Date, project, engineer, role, status and linkage filters",
    "project-work": "Date, project, engineer, activity, phase and work filters",
    "test-metrics": "Date, project, engineer, testing category and execution filters",
    "engineer-utilization": "Date range, project and engineer",
    "project-effort": "Date range, project and engineer",
    "project-progress": "Project and snapshot date; engineer filters do not apply",
    "risks-blockers": "Identified date, project and risk/blocker owner",
    "dependencies": "Required-by date, project and internal owner",
    "action-items": "Due date, project and action owner",
    "failure-follow-ups": "Target date, project, entry/engineer and review status",
}


def export(
    session: Session, access: Access, dataset: str, filters: ActivityFilters
) -> Iterator[str]:
    """Validate eagerly, then stream rows from a dedicated session.

    FastAPI closes request-scoped sessions before a streamed body is sent, so the generator
    opens its own session on the same engine and closes it when the stream finishes.
    """
    spec = DATASETS.get(dataset)
    if spec is None:
        raise DomainError("unknown_dataset", "Unknown export.", status_code=404)
    access.require(spec.permission)
    if dataset in RANGED_DATASETS:
        _range(filters, session)
    _ = access.team_ids, access.project_ids, access.team_member_ids()
    bind = session.get_bind()

    def generate() -> Iterator[str]:
        with Session(bind=bind) as stream_session:
            access.session = stream_session
            yield from stream_csv(spec.header, spec.builder(stream_session, access, filters))

    return generate()


__all__ = ["DATASETS", "DATASET_FILTER_SUPPORT", "export"]

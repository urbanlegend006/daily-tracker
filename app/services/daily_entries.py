"""Daily-entry write workflow: save draft, submit, copy previous, discard (business-rules §2-4)."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.calculations.capacity import CapacityTotals, calculate_capacity
from app.calculations.risk import risk_score, risk_severity
from app.domain.errors import DomainError, FieldError, Validation, check_version
from app.models import (
    ActivityType,
    Blocker,
    DailyEntry,
    Dependency,
    FailureFollowUp,
    Project,
    ProjectAssignment,
    ProjectPhase,
    ProjectWorkEntry,
    Risk,
    TestingCategory,
    TestMetricEntry,
    User,
)
from app.schemas.entries import COUNT_FIELDS, DailyEntryInput, MetricInput, WorkInput
from app.services import app_settings, notifications
from app.services.audit import capture, record
from app.utils.timeutil import local_today, utc_now

EDITABLE_STATUSES = frozenset({"draft", "returned"})
ENTRY_AUDIT_FIELDS = (
    "status",
    "work_date",
    "job_function",
    "standard_capacity_min",
    "leave_min",
    "holiday_min",
    "meeting_min",
    "training_min",
    "admin_min",
    "support_min",
    "other_non_project_min",
    "day_status",
    "calc_project_min",
    "calc_total_recorded_min",
)
WORK_FIELDS = (
    "project_id",
    "phase_id",
    "workstream",
    "module",
    "feature_component",
    "activity_type_id",
    "title",
    "description",
    "work_completed",
    "work_pending",
    "next_planned_activity",
    "progress_made",
    "status",
    "has_blocker",
    "has_risk",
    "has_dependency",
    "comments",
)
METRIC_FIELDS = (
    "testing_category_id",
    "execution_type",
    "test_suite",
    "module",
    "feature",
    "component",
    *COUNT_FIELDS,
    "notes",
    "variance_explanation",
)


@dataclass
class SaveResult:
    entry: DailyEntry
    warnings: list[FieldError]
    totals: CapacityTotals


def to_minutes(hours: Decimal) -> int:
    return int((hours * 60).to_integral_value())


def _best_effort_minutes(value: object, *, fallback: int = 0) -> int:
    """Parse a posted hour value for the partial totals panel even when validation fails."""
    if value in (None, ""):
        return fallback
    try:
        hours = Decimal(str(value))
    except (ArithmeticError, ValueError):
        return fallback
    if not hours.is_finite() or hours < 0:
        return fallback
    return int(hours * 60)


def best_effort_capacity_totals(
    data: dict[str, Any], settings: app_settings.RuntimeSettings
) -> CapacityTotals:
    """Compute readable totals for the live totals panel from partially invalid form data."""
    default_standard = int(Decimal(str(settings.standard_workday_hours)) * 60)
    works = data.get("works")
    project_min = 0
    if isinstance(works, list):
        for work in works:
            if isinstance(work, dict):
                project_min += _best_effort_minutes(work.get("hours"))
    return calculate_capacity(
        standard_min=_best_effort_minutes(
            data.get("standard_capacity_hours"), fallback=default_standard
        ),
        leave_min=_best_effort_minutes(data.get("leave_hours")),
        holiday_min=_best_effort_minutes(data.get("holiday_hours")),
        project_min=project_min,
        meeting_min=_best_effort_minutes(data.get("meeting_hours")),
        training_min=_best_effort_minutes(data.get("training_hours")),
        admin_min=_best_effort_minutes(data.get("admin_hours")),
        support_min=_best_effort_minutes(data.get("support_hours")),
        other_min=_best_effort_minutes(data.get("other_hours")),
        **settings.productive_flags,
    )


def capacity_for(
    payload: DailyEntryInput, settings: app_settings.RuntimeSettings
) -> CapacityTotals:
    return calculate_capacity(
        standard_min=to_minutes(payload.standard_capacity_hours),
        leave_min=to_minutes(payload.leave_hours),
        holiday_min=to_minutes(payload.holiday_hours),
        project_min=sum(to_minutes(work.hours) for work in payload.works),
        meeting_min=to_minutes(payload.meeting_hours),
        training_min=to_minutes(payload.training_hours),
        admin_min=to_minutes(payload.admin_hours),
        support_min=to_minutes(payload.support_hours),
        other_min=to_minutes(payload.other_hours),
        **settings.productive_flags,
    )


def increment_errors(payload: DailyEntryInput, increment_min: int) -> list[FieldError]:
    """Hours must be whole multiples of the configured increment (default 15 minutes)."""
    errors = []
    for field_name, value in payload.hour_values():
        minutes = value * 60
        if minutes != minutes.to_integral_value() or int(minutes) % increment_min:
            errors.append(
                FieldError(
                    "hours_increment",
                    f"Hours must use {increment_min}-minute increments "
                    f"({Decimal(increment_min) / 60:g} h).",
                    field_name,
                )
            )
    return errors


def validate_entry(
    session: Session,
    actor: User,
    payload: DailyEntryInput,
    *,
    submit: bool,
    settings: app_settings.RuntimeSettings,
    entry: DailyEntry | None = None,
) -> tuple[Validation, CapacityTotals]:
    """Run every business rule. Errors block the save; warnings are reported to the user."""
    check = Validation()
    today = local_today()
    if payload.work_date > today + timedelta(days=int(settings.max_future_days)):
        check.error(
            "work_date_too_far_in_future",
            f"The work date cannot be more than {settings.max_future_days} day(s) in the future.",
            "work_date",
        )
    earliest = actor.created_at.date() - timedelta(days=int(settings.back_entry_window_days))
    if payload.work_date < earliest:
        check.error(
            "work_date_outside_back_entry_window",
            f"The work date cannot be earlier than {earliest.isoformat()}.",
            "work_date",
        )

    check.errors.extend(increment_errors(payload, settings.increment_min))

    totals = capacity_for(payload, settings)
    max_minutes = int(Decimal(str(settings.max_daily_hours)) * 60)
    leave_min = to_minutes(payload.leave_hours) + to_minutes(payload.holiday_hours)
    if totals.total_recorded_min + leave_min > max_minutes:
        check.error(
            "daily_hours_exceeded",
            f"Recorded time plus leave cannot exceed {settings.max_daily_hours:g} hours in a day.",
            "standard_capacity_hours",
        )

    project_ids = {work.project_id for work in payload.works}
    projects = {
        project.id: project
        for project in session.scalars(select(Project).where(Project.id.in_(project_ids))).all()
    }
    phase_ids = {work.phase_id for work in payload.works if work.phase_id}
    phases = {
        phase.id: phase
        for phase in session.scalars(
            select(ProjectPhase).where(ProjectPhase.id.in_(phase_ids))
        ).all()
    }
    activity_ids = {work.activity_type_id for work in payload.works}
    activity_types = {
        item.id: item
        for item in session.scalars(
            select(ActivityType).where(ActivityType.id.in_(activity_ids))
        ).all()
    }
    category_ids = {metric.testing_category_id for work in payload.works for metric in work.metrics}
    categories = {
        item.id: item
        for item in session.scalars(
            select(TestingCategory).where(TestingCategory.id.in_(category_ids))
        ).all()
    }
    existing_works = {work.id: work for work in entry.works} if entry is not None else {}
    existing_metric_ids = {metric.id for work in existing_works.values() for metric in work.metrics}

    for index, work in enumerate(payload.works):
        prefix = f"works[{index}]"
        if work.id is not None and work.id not in existing_works:
            check.error(
                "work_not_found",
                "This project work is no longer available. Refresh the page and try again.",
                prefix,
            )
        for m_index, metric in enumerate(work.metrics):
            if metric.id is not None and metric.id not in existing_metric_ids:
                check.error(
                    "metric_not_found",
                    "This test-metric group is no longer available. "
                    "Refresh the page and try again.",
                    f"{prefix}.metrics[{m_index}]",
                )
        project = projects.get(work.project_id)
        if project is None:
            check.error("project_not_found", "Choose a valid project.", f"{prefix}.project_id")
            continue
        if project.archived_at is not None or project.status != "active":
            check.error(
                "project_inactive",
                f"{project.code} is not active, so new work cannot be logged against it "
                f"(status: {project.status.replace('_', ' ')}).",
                f"{prefix}.project_id",
            )
        elif project.on_hold:
            check.warn("project_on_hold", f"{project.code} is on hold.", f"{prefix}.project_id")
        if work.phase_id and (
            work.phase_id not in phases or phases[work.phase_id].project_id != project.id
        ):
            check.error(
                "phase_mismatch", "The phase does not belong to the project.", f"{prefix}.phase_id"
            )
        activity_type = activity_types.get(work.activity_type_id)
        if activity_type is None:
            check.error(
                "activity_type_invalid",
                "Choose a valid activity type.",
                f"{prefix}.activity_type_id",
            )
        elif not activity_type.is_active and (
            work.id not in existing_works
            or existing_works[work.id].activity_type_id != activity_type.id
        ):
            check.error(
                "activity_type_inactive",
                f"Activity type {activity_type.label} is no longer available.",
                f"{prefix}.activity_type_id",
            )
        if settings.require_assignment_confirmation:
            assigned = session.scalar(
                select(ProjectAssignment.id).where(
                    ProjectAssignment.project_id == project.id,
                    ProjectAssignment.user_id == actor.id,
                    ProjectAssignment.is_active.is_(True),
                    ProjectAssignment.start_date <= payload.work_date,
                    (ProjectAssignment.end_date.is_(None))
                    | (ProjectAssignment.end_date >= payload.work_date),
                )
            )
            if assigned is None:
                check.warn(
                    "not_assigned",
                    f"You are not assigned to {project.code} on this date. "
                    "A reviewer will need to confirm this work.",
                    f"{prefix}.project_id",
                )
        if submit and work.hours == 0 and work.status not in {"blocked", "on_hold", "cancelled"}:
            check.error(
                "work_hours_required",
                "Enter hours greater than zero, or mark the work as blocked, on hold or cancelled.",
                f"{prefix}.hours",
            )
        if submit and (work.has_blocker or work.status == "blocked") and not work.blocker_title:
            existing = existing_works.get(work.id) if work.id else None
            has_linked = existing is not None and session.scalar(
                select(Blocker.id).where(Blocker.work_entry_id == existing.id)
            )
            if not has_linked:
                check.error(
                    "blocker_title_required",
                    "Add a blocker title so reviewers know what is stopping this work.",
                    f"{prefix}.blocker_title",
                )
        for m_index, metric in enumerate(work.metrics):
            _validate_metric(
                check,
                metric,
                f"{prefix}.metrics[{m_index}]",
                submit=submit,
                categories=categories,
                settings=settings,
                has_followup=_metric_has_followup(session, metric),
            )

    if submit:
        overtime_threshold = int(Decimal(str(settings.overtime_explanation_threshold_hours)) * 60)
        if totals.overtime_min > overtime_threshold and not payload.overtime_explanation:
            check.error(
                "overtime_explanation_required",
                "Explain the overtime: recorded time exceeds available capacity by more than "
                f"{settings.overtime_explanation_threshold_hours:g} hours.",
                "overtime_explanation",
            )
        if (
            payload.day_status != "on_leave"
            and totals.available_min > 0
            and totals.total_recorded_min == 0
        ):
            check.error(
                "recorded_time_required",
                "Record project or non-project hours, or select On leave.",
                "standard_capacity_hours",
            )
    if totals.available_min > 0 and totals.total_recorded_min > totals.available_min:
        check.warn(
            "over_capacity",
            f"Recorded time exceeds available capacity by {totals.overtime_min / 60:g} hours.",
        )
    if totals.available_min > 0 and 0 < totals.total_recorded_min < totals.available_min:
        check.warn(
            "under_capacity",
            f"{totals.unaccounted_min / 60:g} hours of available capacity are unaccounted for.",
        )
    if totals.available_min == 0 and totals.total_recorded_min > 0:
        check.warn("hours_on_leave_day", "Hours are recorded on a full leave day.")
    return check, totals


def _metric_has_followup(session: Session, metric: MetricInput) -> bool:
    if metric.id is None:
        return False
    return (
        session.scalar(
            select(FailureFollowUp.id).where(
                FailureFollowUp.metric_id == metric.id, FailureFollowUp.archived_at.is_(None)
            )
        )
        is not None
    )


def _validate_metric(
    check: Validation,
    metric: MetricInput,
    prefix: str,
    *,
    submit: bool,
    categories: dict[int, TestingCategory],
    settings: app_settings.RuntimeSettings,
    has_followup: bool,
) -> None:
    if metric.testing_category_id not in categories:
        check.error(
            "testing_category_invalid",
            "Choose a valid testing category.",
            f"{prefix}.testing_category_id",
        )
    explanation_needed = []
    if metric.planned > 0 and metric.executed > metric.planned:
        explanation_needed.append("executed tests are more than planned tests")
    if metric.automated > metric.automation_candidates:
        explanation_needed.append("automated tests are more than automation candidates")
    if explanation_needed and not metric.variance_explanation:
        message = f"Explain why {' and '.join(explanation_needed)}."
        if submit:
            check.error("variance_explanation_required", message, f"{prefix}.variance_explanation")
        else:
            check.warn("variance_explanation_required", message, f"{prefix}.variance_explanation")
    if metric.planned > 0 and metric.designed > metric.planned:
        check.warn(
            "designed_exceeds_planned",
            "Designed tests are more than planned tests.",
            f"{prefix}.designed",
        )
    if metric.reviewed > metric.designed:
        check.warn(
            "reviewed_exceeds_designed",
            "Reviewed tests are more than designed tests.",
            f"{prefix}.reviewed",
        )
    classified = metric.passed + metric.failed + metric.blocked + metric.skipped
    if metric.executed > 0 and classified < metric.executed:
        check.warn(
            "results_not_classified",
            f"{metric.executed - classified} executed tests have no recorded outcome yet.",
            f"{prefix}.executed",
        )
    if metric.failed > 0 and not has_followup:
        message = (
            "Failed tests have no follow-up yet. Save the entry, then add a follow-up "
            "from its detail page."
        )
        if submit and settings.require_followup_for_failures:
            check.error("followup_required", message, f"{prefix}.failed")
        else:
            check.warn("followup_missing", message, f"{prefix}.failed")


def duplicate_entry_id(
    session: Session, user_id: int, work_date: Any, *, exclude_id: int | None = None
) -> int | None:
    """Another non-archived entry on the same date for the same user, if one exists."""
    query = select(DailyEntry.id).where(
        DailyEntry.user_id == user_id,
        DailyEntry.work_date == work_date,
        DailyEntry.archived_at.is_(None),
    )
    if exclude_id is not None:
        query = query.where(DailyEntry.id != exclude_id)
    return session.scalar(query)


def save_entry(
    session: Session,
    request: Request | None,
    actor: User,
    team_id: int,
    payload: DailyEntryInput,
    *,
    submit: bool = False,
    entry: DailyEntry | None = None,
    allow_non_owner: bool = False,
) -> SaveResult:
    settings = app_settings.load(session)
    if entry is not None:
        if entry.user_id != actor.id and not allow_non_owner:
            raise DomainError(
                "entry_not_editable",
                "You do not have permission to edit this entry.",
                status_code=403,
            )
        check_version(entry.version, payload.version)
        if entry.status not in EDITABLE_STATUSES:
            raise DomainError(
                "entry_not_editable",
                "Only Draft or Returned entries can be edited or submitted.",
                status_code=409,
            )

    target_user_id = entry.user_id if entry is not None else actor.id
    duplicate_id = duplicate_entry_id(
        session,
        target_user_id,
        payload.work_date,
        exclude_id=entry.id if entry is not None else None,
    )
    if duplicate_id is not None:
        raise DomainError(
            "duplicate_daily_entry",
            "An entry already exists for this date.",
            field="work_date",
            status_code=409,
            extra={"entry_id": duplicate_id},
        )

    check, totals = validate_entry(
        session, actor, payload, submit=submit, settings=settings, entry=entry
    )
    check.raise_if_errors()

    is_new = entry is None
    before = capture(entry, ENTRY_AUDIT_FIELDS) if entry is not None else None
    works_before = _nested_snapshot(entry.works) if entry is not None else {}
    previous_status = entry.status if entry is not None else None
    if entry is None:
        entry = DailyEntry(user_id=actor.id, team_id=team_id, status="draft", version=1)
        session.add(entry)
    else:
        entry.version += 1
    entry.work_date = payload.work_date
    entry.job_function = payload.job_function.strip()
    entry.standard_capacity_min = to_minutes(payload.standard_capacity_hours)
    entry.leave_min = to_minutes(payload.leave_hours)
    entry.holiday_min = to_minutes(payload.holiday_hours)
    entry.training_min = to_minutes(payload.training_hours)
    entry.meeting_min = to_minutes(payload.meeting_hours)
    entry.admin_min = to_minutes(payload.admin_hours)
    entry.support_min = to_minutes(payload.support_hours)
    entry.other_non_project_min = to_minutes(payload.other_hours)
    entry.overtime_explanation = payload.overtime_explanation
    entry.day_status = payload.day_status
    entry.general_notes = payload.general_notes

    ordered_works = _sync_works(session, entry, payload.works, check.warnings)
    works_after = _nested_snapshot(entry.works)
    entry.assignment_warning = any(work.assignment_warning for work in entry.works)
    entry.calc_project_min = totals.project_min
    entry.calc_non_project_min = totals.non_project_min
    entry.calc_total_recorded_min = totals.total_recorded_min
    entry.calc_available_min = totals.available_min
    entry.calc_productive_min = totals.productive_min
    entry.calc_overtime_min = totals.overtime_min
    entry.calc_unaccounted_min = totals.unaccounted_min
    if submit:
        entry.status = "submitted"
        entry.submitted_at = utc_now()
        entry.reviewed_at = None
        entry.reviewed_by_id = None
    session.flush()
    _create_blockers(session, entry, list(zip(payload.works, ordered_works, strict=True)), actor)

    if is_new:
        action = "submit" if submit else "create"
    elif submit:
        action = "resubmit" if previous_status == "returned" else "submit"
    else:
        action = "update"
    record(
        session,
        request,
        actor=actor,
        entity_type="daily_entry",
        entity_id=entry.id,
        action=action if not is_new or not submit else "create",
        previous_values={**before, **works_before} if before is not None else None,
        new_values={**capture(entry, ENTRY_AUDIT_FIELDS), **works_after},
    )
    if submit:
        record(
            session,
            request,
            actor=actor,
            entity_type="daily_entry",
            entity_id=entry.id,
            action="status_transition",
            previous_values={"status": previous_status or "draft"},
            new_values={"status": "submitted", "action": action},
        )
    notifications.notify_entry_activity(session, actor, entry, action=action)
    session.flush()
    return SaveResult(entry=entry, warnings=check.warnings, totals=totals)


def _nested_snapshot(works: list[ProjectWorkEntry]) -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    for work_index, work in enumerate(works, start=1):
        prefix = f"work {work_index}"
        for name in (
            "title",
            "hours_min",
            "status",
            "workstream",
            "module",
            "feature_component",
            "description",
            "work_completed",
            "work_pending",
            "next_planned_activity",
            "progress_made",
            "work_item_progress_bp",
        ):
            snapshot[f"{prefix}.{name}"] = getattr(work, name, None)
        for metric_index, metric in enumerate(work.metrics, start=1):
            metric_prefix = f"{prefix}.metric {metric_index}"
            for name in METRIC_FIELDS:
                snapshot[f"{metric_prefix}.{name}"] = getattr(metric, name, None)
    return snapshot


def _sync_works(
    session: Session,
    entry: DailyEntry,
    works: list[WorkInput],
    warnings: list[FieldError],
) -> list[ProjectWorkEntry]:
    """Update project-work rows in place so follow-ups and blockers keep their links."""
    existing = {work.id: work for work in entry.works}
    keep_ids = {work.id for work in works if work.id is not None}
    for work_id, work in existing.items():
        if work_id in keep_ids:
            continue
        if session.scalar(
            select(func.count(FailureFollowUp.id)).where(FailureFollowUp.work_entry_id == work_id)
        ):
            raise DomainError(
                "work_has_followups",
                f"'{work.title}' has failed-test follow-ups and cannot be removed.",
            )
        entry.works.remove(work)

    assigned_projects = {
        warning.field: True for warning in warnings if warning.code == "not_assigned"
    }
    ordered: list[ProjectWorkEntry] = []
    for index, data in enumerate(works):
        found = existing.get(data.id) if data.id is not None else None
        if found is None:
            work = ProjectWorkEntry(version=1)
            entry.works.append(work)
        else:
            work = found
            work.version += 1
        for name in WORK_FIELDS:
            setattr(work, name, getattr(data, name))
        work.hours_min = to_minutes(data.hours)
        work.work_item_progress_bp = (
            int(data.work_item_progress_pct * 100)
            if data.work_item_progress_pct is not None
            else None
        )
        work.has_blocker = data.has_blocker or data.status == "blocked"
        flagged = f"works[{index}].project_id" in assigned_projects
        if flagged and not work.assignment_warning:
            work.assignment_confirmed_by_id = None
        work.assignment_warning = flagged
        _sync_metrics(session, work, data.metrics)
        ordered.append(work)
    return ordered


def _sync_metrics(session: Session, work: ProjectWorkEntry, metrics: list[MetricInput]) -> None:
    existing = {metric.id: metric for metric in work.metrics}
    keep_ids = {metric.id for metric in metrics if metric.id is not None}
    for metric_id, metric in existing.items():
        if metric_id in keep_ids:
            continue
        if session.scalar(
            select(func.count(FailureFollowUp.id)).where(FailureFollowUp.metric_id == metric_id)
        ):
            raise DomainError(
                "metric_has_followups",
                "A metric group with failed-test follow-ups cannot be removed.",
            )
        work.metrics.remove(metric)
    for data in metrics:
        found = existing.get(data.id) if data.id is not None else None
        if found is None:
            metric = TestMetricEntry(version=1)
            work.metrics.append(metric)
        else:
            metric = found
            metric.version += 1
        for name in METRIC_FIELDS:
            setattr(metric, name, getattr(data, name))


def _create_blockers(
    session: Session,
    entry: DailyEntry,
    pairs: list[tuple[WorkInput, ProjectWorkEntry]],
    actor: User,
) -> None:
    settings = app_settings.load(session)
    for data, work in pairs:
        blocker = session.scalar(
            select(Blocker)
            .where(Blocker.work_entry_id == work.id, Blocker.archived_at.is_(None))
            .order_by(Blocker.id)
        )
        if data.blocker_title:
            if blocker is None:
                blocker = Blocker(
                    project_id=work.project_id,
                    daily_entry_id=entry.id,
                    work_entry_id=work.id,
                    title=data.blocker_title,
                    description=data.description,
                    severity=data.blocker_severity,
                    owner_id=actor.id,
                    identified_date=entry.work_date,
                    status="open",
                    created_by_id=actor.id,
                )
                session.add(blocker)
                session.flush()
                notifications.notify_raid(session, actor, "blocker", blocker, created=True)
            else:
                blocker.title = data.blocker_title
                blocker.description = data.description
                blocker.severity = data.blocker_severity
                if blocker.status in {"resolved", "closed"}:
                    blocker.status = "open"
                    blocker.actual_resolution_date = None
        elif blocker is not None and blocker.status not in {"resolved", "closed"}:
            blocker.status = "resolved"
            blocker.actual_resolution_date = entry.work_date

        risk = session.scalar(
            select(Risk)
            .where(Risk.work_entry_id == work.id, Risk.archived_at.is_(None))
            .order_by(Risk.id)
        )
        if data.has_risk and data.risk_title:
            probability = 3
            score = risk_score(probability, data.risk_impact)
            severity = risk_severity(
                score,
                low_max=int(settings.risk_band_low_max),
                medium_max=int(settings.risk_band_medium_max),
                high_max=int(settings.risk_band_high_max),
            )
            if risk is None:
                risk = Risk(
                    project_id=work.project_id,
                    daily_entry_id=entry.id,
                    work_entry_id=work.id,
                    title=data.risk_title,
                    description=data.description,
                    category="other",
                    probability=probability,
                    impact=data.risk_impact,
                    risk_score=score,
                    severity=severity,
                    owner_id=actor.id,
                    identified_date=entry.work_date,
                    target_date=entry.work_date + timedelta(days=7),
                    status="open",
                    created_by_id=actor.id,
                )
                session.add(risk)
                session.flush()
                notifications.notify_raid(session, actor, "risk", risk, created=True)
            else:
                risk.title = data.risk_title
                risk.description = data.description
                risk.impact = data.risk_impact
                risk.risk_score = score
                risk.severity = severity
                if risk.status in {"mitigated", "closed"}:
                    risk.status = "open"
                    risk.closed_date = None
        elif risk is not None and risk.status not in {"mitigated", "closed"}:
            risk.status = "mitigated"
            risk.closed_date = entry.work_date

        dependency = session.scalar(
            select(Dependency)
            .where(Dependency.work_entry_id == work.id, Dependency.archived_at.is_(None))
            .order_by(Dependency.id)
        )
        if data.has_dependency and data.dependency_title:
            if dependency is None:
                dependency = Dependency(
                    project_id=work.project_id,
                    daily_entry_id=entry.id,
                    work_entry_id=work.id,
                    dependency_type="other",
                    is_external=False,
                    owner_id=actor.id,
                    description=data.dependency_title,
                    required_by_date=data.dependency_required_by or entry.work_date,
                    status="open",
                    created_by_id=actor.id,
                )
                session.add(dependency)
                session.flush()
                notifications.notify_raid(session, actor, "dependency", dependency, created=True)
            else:
                dependency.description = data.dependency_title
                if data.dependency_required_by:
                    dependency.required_by_date = data.dependency_required_by
                if dependency.status in {"met", "cancelled"}:
                    dependency.status = "open"
        elif dependency is not None and dependency.status not in {"met", "cancelled"}:
            dependency.status = "met"


def load_entry(session: Session, entry_id: int) -> DailyEntry:
    entry = session.scalar(
        select(DailyEntry)
        .options(
            selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.metrics),
            selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.project),
            selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.phase),
            selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.activity_type),
            selectinload(DailyEntry.comments),
        )
        .where(DailyEntry.id == entry_id, DailyEntry.archived_at.is_(None))
    )
    if entry is None:
        raise DomainError("not_found", "Daily entry not found.", status_code=404)
    return entry


def entry_to_form(entry: DailyEntry, *, copy: bool = False) -> dict[str, Any]:
    """Serialise an entry for the editable form; `copy` resets hours, counts and statuses."""

    def hours(minutes: int) -> str:
        return "0" if copy else f"{Decimal(minutes) / 60:g}"

    works = []
    for work in entry.works:
        works.append(
            {
                "id": None if copy else work.id,
                "project_id": work.project_id,
                "phase_id": work.phase_id,
                "workstream": work.workstream,
                "module": work.module,
                "feature_component": work.feature_component,
                "activity_type_id": work.activity_type_id,
                "title": work.title,
                "description": work.next_planned_activity if copy else work.description,
                "hours": hours(work.hours_min),
                "work_completed": None if copy else work.work_completed,
                "work_pending": work.work_pending,
                "next_planned_activity": None if copy else work.next_planned_activity,
                "progress_made": None if copy else work.progress_made,
                "work_item_progress_pct": (
                    f"{Decimal(work.work_item_progress_bp) / 100:g}"
                    if work.work_item_progress_bp is not None
                    else None
                ),
                "status": "in_progress" if copy else work.status,
                "has_blocker": False if copy else work.has_blocker,
                "has_risk": False if copy else work.has_risk,
                "has_dependency": False if copy else work.has_dependency,
                "comments": None if copy else work.comments,
                "metrics": [
                    {
                        "id": None if copy else metric.id,
                        "testing_category_id": metric.testing_category_id,
                        "execution_type": metric.execution_type,
                        "test_suite": metric.test_suite,
                        "module": metric.module,
                        "feature": metric.feature,
                        "component": metric.component,
                        **{name: 0 if copy else getattr(metric, name) for name in COUNT_FIELDS},
                        "notes": None if copy else metric.notes,
                        "variance_explanation": None if copy else metric.variance_explanation,
                    }
                    for metric in work.metrics
                ],
            }
        )
    return {
        "work_date": None if copy else entry.work_date.isoformat(),
        "job_function": entry.job_function,
        "standard_capacity_hours": f"{Decimal(entry.standard_capacity_min) / 60:g}",
        "leave_hours": hours(entry.leave_min),
        "holiday_hours": hours(entry.holiday_min),
        "training_hours": hours(entry.training_min),
        "meeting_hours": hours(entry.meeting_min),
        "admin_hours": hours(entry.admin_min),
        "support_hours": hours(entry.support_min),
        "other_hours": hours(entry.other_non_project_min),
        "day_status": "completed_as_planned" if copy else entry.day_status,
        "general_notes": None if copy else entry.general_notes,
        "overtime_explanation": None if copy else entry.overtime_explanation,
        "version": None if copy else entry.version,
        "works": works,
    }


def copy_entry(
    session: Session,
    request: Request | None,
    actor: User,
    source: DailyEntry,
    work_date: Any,
    team_id: int,
) -> DailyEntry:
    """BR-DE-8: copy structure into a new Draft with hours, counts and statuses reset."""
    if source.user_id != actor.id:
        raise DomainError("forbidden", "You can only copy your own entries.", status_code=403)
    data = entry_to_form(source, copy=True)
    data["work_date"] = work_date
    data["version"] = None
    for work in data["works"]:
        work["hours"] = "0"
    payload = DailyEntryInput.model_validate(data)
    result = save_entry(session, request, actor, team_id, payload, submit=False)
    record(
        session,
        request,
        actor=actor,
        entity_type="daily_entry",
        entity_id=result.entry.id,
        action="copy",
        new_values={"copied_from": source.id},
    )
    return result.entry


def discard_entry(
    session: Session, request: Request | None, actor: User, entry: DailyEntry
) -> None:
    """Controlled delete of a Draft that was never submitted (A-20)."""
    if entry.user_id != actor.id or entry.status != "draft" or entry.submitted_at is not None:
        raise DomainError(
            "entry_not_discardable",
            "Only your own never-submitted Draft entries can be discarded.",
            status_code=409,
        )
    work_ids = [work.id for work in entry.works]
    if work_ids and session.scalar(
        select(func.count(FailureFollowUp.id)).where(FailureFollowUp.work_entry_id.in_(work_ids))
    ):
        raise DomainError(
            "entry_has_followups", "Remove the entry's follow-ups first.", status_code=409
        )
    for blocker in session.scalars(select(Blocker).where(Blocker.daily_entry_id == entry.id)):
        blocker.daily_entry_id = None
    record(
        session,
        request,
        actor=actor,
        entity_type="daily_entry",
        entity_id=entry.id,
        action="controlled_delete",
        previous_values=capture(entry, ENTRY_AUDIT_FIELDS),
    )
    session.delete(entry)
    session.flush()

"""Project progress snapshots, configuration and overrides (business-rules §5)."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calculations.progress import (
    calculate_planned_progress,
    forecast_completion_date,
    weighted_progress,
)
from app.domain.errors import DomainError, Validation
from app.models import (
    DailyEntry,
    Project,
    ProjectMilestone,
    ProjectPhase,
    ProjectProgressConfiguration,
    ProjectProgressSnapshot,
    ProjectWorkEntry,
    TestMetricEntry,
    User,
)
from app.services import app_settings
from app.services.audit import capture, record
from app.utils.timeutil import local_today, utc_now

RULE_VERSION = "progress-v1"
REPORTABLE_STATUSES = ("submitted", "reviewed", "locked")


@dataclass(frozen=True)
class Dimension:
    code: str
    label: str
    source: str  # metric | manual


DIMENSIONS: tuple[Dimension, ...] = (
    Dimension("requirements_planning", "Requirements and planning", "manual"),
    Dimension("test_design", "Test design", "metric"),
    Dimension("environment_readiness", "Environment and data readiness", "manual"),
    Dimension("test_execution", "Test execution", "metric"),
    Dimension("automation", "Automation", "metric"),
    Dimension("defect_closure", "Defect closure", "metric"),
    Dimension("final_signoff", "Final validation and sign-off", "manual"),
)
DIMENSION_CODES = tuple(dimension.code for dimension in DIMENSIONS)
MANUAL_DIMENSIONS = tuple(d.code for d in DIMENSIONS if d.source == "manual")
DEFAULT_WEIGHTS: dict[str, int] = {
    "requirements_planning": 1000,
    "test_design": 2000,
    "environment_readiness": 1000,
    "test_execution": 3000,
    "automation": 1500,
    "defect_closure": 1000,
    "final_signoff": 500,
}


def _capped_bp(numerator: int, denominator: int) -> int | None:
    if denominator <= 0:
        return None
    return min(10000, int(Decimal(numerator) * 10000 / Decimal(denominator)))


def configuration_for(session: Session, project_id: int) -> ProjectProgressConfiguration:
    config = session.scalar(
        select(ProjectProgressConfiguration).where(
            ProjectProgressConfiguration.project_id == project_id
        )
    )
    if config is None:
        config = session.scalar(
            select(ProjectProgressConfiguration).where(
                ProjectProgressConfiguration.project_id.is_(None)
            )
        )
    if config is None:
        config = ProjectProgressConfiguration(
            project_id=None, method="weighted_dimensions", weights=dict(DEFAULT_WEIGHTS)
        )
    return config


def validate_weights(weights: dict[str, int]) -> None:
    unknown = set(weights) - set(DIMENSION_CODES)
    if unknown:
        raise DomainError("invalid_weights", f"Unknown dimensions: {', '.join(sorted(unknown))}.")
    if any(value < 0 or value > 10000 for value in weights.values()):
        raise DomainError("invalid_weights", "Each weight must be between 0% and 100%.")
    if sum(weights.values()) != 10000:
        raise DomainError(
            "invalid_weights",
            "Active weights must total 100% "
            f"(currently {Decimal(sum(weights.values())) / 100:g}%).",
            field="weights",
        )


def milestone_weight_total(session: Session, project_id: int) -> int:
    return int(
        session.scalar(
            select(func.coalesce(func.sum(ProjectMilestone.weight_bp), 0)).where(
                ProjectMilestone.project_id == project_id,
                ProjectMilestone.archived_at.is_(None),
                ProjectMilestone.status != "cancelled",
            )
        )
        or 0
    )


def configure(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    method: str,
    weights: dict[str, int],
    version: int | None = None,
) -> ProjectProgressConfiguration:
    if method not in {"weighted_dimensions", "milestone_weighted"}:
        raise DomainError("invalid_method", "Choose a valid progress method.", field="method")
    validate_weights(weights)
    if method == "milestone_weighted" and milestone_weight_total(session, project.id) != 10000:
        raise DomainError(
            "milestone_weights_invalid",
            "Active milestone weights must total 100% before using the milestone method.",
            field="method",
        )
    config = session.scalar(
        select(ProjectProgressConfiguration).where(
            ProjectProgressConfiguration.project_id == project.id
        )
    )
    before = capture(config, ("method", "weights")) if config else None
    if config is None:
        config = ProjectProgressConfiguration(project_id=project.id, version=1)
        session.add(config)
    else:
        if version is not None and version != config.version:
            from app.domain.errors import ConflictError

            raise ConflictError()
        config.version += 1
    config.method = method
    config.weights = dict(weights)
    config.rule_version = RULE_VERSION
    config.updated_by_id = actor.id
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="progress_configuration",
        entity_id=config.id,
        action="settings_change" if before else "create",
        previous_values=before,
        new_values=capture(config, ("method", "weights")),
    )
    return config


@dataclass
class MetricTotals:
    designed: int
    executed: int
    automated: int
    defects_raised: int
    defects_closed: int
    effort_min: int


def metric_totals(session: Session, project_id: int, as_of: date) -> MetricTotals:
    metrics = session.execute(
        select(
            func.coalesce(func.sum(TestMetricEntry.designed), 0),
            func.coalesce(func.sum(TestMetricEntry.executed), 0),
            func.coalesce(func.sum(TestMetricEntry.automated), 0),
            func.coalesce(func.sum(TestMetricEntry.defects_raised), 0),
            func.coalesce(func.sum(TestMetricEntry.defects_closed), 0),
        )
        .join(ProjectWorkEntry, ProjectWorkEntry.id == TestMetricEntry.work_entry_id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(
            ProjectWorkEntry.project_id == project_id,
            DailyEntry.work_date <= as_of,
            DailyEntry.status.in_(REPORTABLE_STATUSES),
            DailyEntry.archived_at.is_(None),
        )
    ).one()
    effort = session.scalar(
        select(func.coalesce(func.sum(ProjectWorkEntry.hours_min), 0))
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(
            ProjectWorkEntry.project_id == project_id,
            DailyEntry.work_date <= as_of,
            DailyEntry.status.in_(REPORTABLE_STATUSES),
            DailyEntry.archived_at.is_(None),
        )
    )
    designed, executed, automated, raised, closed = (int(value) for value in metrics)
    return MetricTotals(
        designed=designed,
        executed=executed,
        automated=automated,
        defects_raised=raised,
        defects_closed=closed,
        effort_min=int(effort or 0),
    )


def milestone_progress(milestones: list[ProjectMilestone]) -> int | None:
    active = [m for m in milestones if m.status != "cancelled" and m.archived_at is None]
    return weighted_progress([(m.weight_bp, m.progress_bp) for m in active if m.weight_bp > 0])


def milestone_planned(milestones: list[ProjectMilestone], as_of: date) -> int | None:
    active = [m for m in milestones if m.status != "cancelled" and m.archived_at is None]
    total = sum(m.weight_bp for m in active)
    if total <= 0:
        return None
    planned = Decimal(0)
    for milestone in active:
        if milestone.planned_completion_date <= as_of:
            planned += milestone.weight_bp
        elif milestone.planned_start_date and milestone.planned_start_date <= as_of:
            span = max(1, (milestone.planned_completion_date - milestone.planned_start_date).days)
            elapsed = (as_of - milestone.planned_start_date).days
            planned += Decimal(milestone.weight_bp) * elapsed / span
    return int(planned * 10000 / total)


def phase_progress(phases: list[ProjectPhase]) -> int | None:
    active = [phase for phase in phases if phase.status != "cancelled"]
    if not active:
        return None
    weighted = []
    for phase in active:
        days = 1
        if phase.planned_start_date and phase.planned_end_date:
            days = max(1, (phase.planned_end_date - phase.planned_start_date).days)
        weighted.append((days, phase.progress_bp))
    return weighted_progress(weighted)


def latest_snapshot(
    session: Session, project_id: int, as_of: date | None = None
) -> ProjectProgressSnapshot | None:
    statement = select(ProjectProgressSnapshot).where(
        ProjectProgressSnapshot.project_id == project_id
    )
    if as_of is not None:
        statement = statement.where(ProjectProgressSnapshot.snapshot_date <= as_of)
    return session.scalar(
        statement.order_by(
            ProjectProgressSnapshot.snapshot_date.desc(), ProjectProgressSnapshot.id.desc()
        ).limit(1)
    )


def compute_snapshot(
    session: Session,
    project: Project,
    snapshot_date: date,
    manual_values: dict[str, int] | None = None,
) -> ProjectProgressSnapshot:
    """Calculate (without saving) a snapshot using the documented progress method."""
    config = configuration_for(session, project.id)
    previous = latest_snapshot(session, project.id)
    manual = dict((previous.manual_dimension_values or {}) if previous else {})
    for key, value in (manual_values or {}).items():
        if key not in MANUAL_DIMENSIONS:
            raise DomainError("invalid_dimension", f"{key} is not a manual dimension.")
        if not 0 <= value <= 10000:
            raise DomainError("invalid_dimension", "Manual values must be 0-100%.", field=key)
        manual[key] = value
    totals = metric_totals(session, project.id, snapshot_date)
    values: dict[str, int | None] = {
        "requirements_planning": manual.get("requirements_planning", 0),
        "test_design": _capped_bp(totals.designed, project.planned_test_cases),
        "environment_readiness": manual.get("environment_readiness", 0),
        "test_execution": _capped_bp(totals.executed, project.planned_test_cases),
        "automation": _capped_bp(totals.automated, project.planned_automation_candidates),
        "defect_closure": _capped_bp(totals.defects_closed, totals.defects_raised),
        "final_signoff": manual.get("final_signoff", 0),
    }
    milestones = list(
        session.scalars(
            select(ProjectMilestone).where(ProjectMilestone.project_id == project.id)
        ).all()
    )
    phases = list(
        session.scalars(select(ProjectPhase).where(ProjectPhase.project_id == project.id)).all()
    )
    weights = {code: int(config.weights.get(code, 0)) for code in DIMENSION_CODES}
    ms_progress = milestone_progress(milestones)
    if config.method == "milestone_weighted":
        calculated = ms_progress
        planned = milestone_planned(milestones, snapshot_date)
    else:
        calculated = weighted_progress(
            [(weights[code], values[code]) for code in DIMENSION_CODES if weights[code] > 0]
        )
        planned = calculate_planned_progress(
            start_date=project.start_date,
            planned_end_date=project.planned_end_date,
            snapshot_date=snapshot_date,
            baseline_bp=project.baseline_completion_bp,
        )

    total_days = max(1, (project.planned_end_date - project.start_date).days)
    elapsed = max(0, (snapshot_date - project.start_date).days)
    fraction = min(Decimal(1), Decimal(elapsed) / Decimal(total_days))
    planned_effort = int(Decimal(project.planned_effort_min) * fraction)

    snapshot = ProjectProgressSnapshot(
        project_id=project.id,
        snapshot_date=snapshot_date,
        planned_bp=planned,
        calculated_bp=calculated,
        approved_bp=calculated,
        phase_progress_bp=phase_progress(phases),
        milestone_progress_bp=ms_progress,
        test_planning_bp=values["requirements_planning"],
        test_design_bp=values["test_design"],
        test_execution_bp=values["test_execution"],
        automation_bp=values["automation"],
        defect_resolution_bp=values["defect_closure"],
        manual_dimension_values={code: manual.get(code, 0) for code in MANUAL_DIMENSIONS},
        planned_effort_to_date_min=planned_effort,
        actual_effort_min=totals.effort_min,
        effort_remaining_min=max(0, project.planned_effort_min - totals.effort_min),
        effort_variance_min=totals.effort_min - planned_effort,
        rule_version=config.rule_version,
    )
    # An unexpired override keeps applying until its review date (business-rules §5.4).
    override = active_override(session, project.id, snapshot_date)
    if override is not None:
        snapshot.is_override = True
        snapshot.override_value_bp = override.override_value_bp
        snapshot.override_reason = override.override_reason
        snapshot.override_by_id = override.override_by_id
        snapshot.overridden_at = override.overridden_at
        snapshot.override_review_date = override.override_review_date
        snapshot.approved_bp = override.override_value_bp
    _finish(snapshot, project, snapshot_date)
    return snapshot


def _finish(snapshot: ProjectProgressSnapshot, project: Project, snapshot_date: date) -> None:
    approved = snapshot.approved_bp
    snapshot.schedule_variance_bp = (
        approved - snapshot.planned_bp
        if approved is not None and snapshot.planned_bp is not None
        else None
    )
    snapshot.forecast_completion_date = forecast_completion_date(
        snapshot_date=snapshot_date,
        actual_bp=approved,
        elapsed_days=(snapshot_date - project.start_date).days,
    )


def active_override(
    session: Session, project_id: int, as_of: date
) -> ProjectProgressSnapshot | None:
    latest = session.scalar(
        select(ProjectProgressSnapshot)
        .where(
            ProjectProgressSnapshot.project_id == project_id,
            ProjectProgressSnapshot.is_override.is_(True),
            ProjectProgressSnapshot.snapshot_date <= as_of,
        )
        .order_by(ProjectProgressSnapshot.snapshot_date.desc(), ProjectProgressSnapshot.id.desc())
        .limit(1)
    )
    if latest is None or latest.override_review_date is None:
        return None
    return latest if latest.override_review_date >= as_of else None


def create_snapshot(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    *,
    snapshot_date: date | None = None,
    manual_values: dict[str, int] | None = None,
    accomplishments: str | None = None,
    work_pending: str | None = None,
    next_steps: str | None = None,
) -> ProjectProgressSnapshot:
    as_of = snapshot_date or local_today()
    if as_of < project.start_date:
        raise DomainError(
            "snapshot_before_start",
            "Snapshot date is before the project start.",
            field="snapshot_date",
        )
    if as_of > local_today():
        raise DomainError(
            "snapshot_in_future", "Snapshot date cannot be in the future.", field="snapshot_date"
        )
    snapshot = compute_snapshot(session, project, as_of, manual_values)
    snapshot.accomplishments = accomplishments
    snapshot.work_pending = work_pending
    snapshot.next_steps = next_steps
    snapshot.created_by_id = actor.id
    session.add(snapshot)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="progress_snapshot",
        entity_id=snapshot.id,
        action="create",
        new_values={
            "project_id": project.id,
            "snapshot_date": as_of,
            "calculated_bp": snapshot.calculated_bp,
            "approved_bp": snapshot.approved_bp,
            "planned_bp": snapshot.planned_bp,
        },
    )
    from app.services.health import assess_health

    assess_health(session, request, actor, project, as_of=as_of, trigger_source="snapshot")
    return snapshot


def override_progress(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    *,
    value_pct: Decimal,
    reason: str,
    review_date: date,
) -> ProjectProgressSnapshot:
    settings = app_settings.load(session)
    today = local_today()
    check = Validation()
    if not 0 <= value_pct <= 100:
        check.error("override_value_invalid", "Override must be between 0% and 100%.", "value")
    if len(reason.strip()) < 10:
        check.error(
            "override_reason_required", "Give a reason of at least 10 characters.", "reason"
        )
    max_review = today + timedelta(days=int(settings.override_max_review_days))
    if not today <= review_date <= max_review:
        check.error(
            "override_review_date_invalid",
            f"Review date must be between today and {max_review.isoformat()}.",
            "review_date",
        )
    check.raise_if_errors()
    snapshot = compute_snapshot(session, project, today)
    value_bp = int(value_pct * 100)
    snapshot.is_override = True
    snapshot.override_value_bp = value_bp
    snapshot.override_reason = reason.strip()
    snapshot.override_by_id = actor.id
    snapshot.overridden_at = utc_now()
    snapshot.override_review_date = review_date
    snapshot.approved_bp = value_bp
    snapshot.created_by_id = actor.id
    _finish(snapshot, project, today)
    session.add(snapshot)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="progress_snapshot",
        entity_id=snapshot.id,
        action="override",
        reason=reason.strip(),
        previous_values={"calculated_bp": snapshot.calculated_bp},
        new_values={"approved_bp": value_bp, "review_date": review_date},
    )
    from app.services.health import assess_health

    assess_health(session, request, actor, project, as_of=today, trigger_source="snapshot")
    return snapshot

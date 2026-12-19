"""Project health assessment, history and overrides (business-rules §6)."""

import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calculations.capacity import ratio_pct
from app.calculations.progress import HealthRule, evaluate_project_health
from app.domain.choices import PROJECT_HEALTH, TERMINAL, codes
from app.domain.errors import Validation
from app.models import (
    ActionItem,
    Blocker,
    DailyEntry,
    Project,
    ProjectHealthHistory,
    ProjectWorkEntry,
    Risk,
    TestMetricEntry,
    User,
)
from app.services import app_settings
from app.services.audit import record
from app.services.progress import latest_snapshot
from app.utils.timeutil import local_today

RULE_VERSION = "health-v2"


def _exists(session: Session, statement: Any) -> bool:
    return session.scalar(statement.limit(1)) is not None


def health_inputs(session: Session, project: Project, as_of: date) -> dict[str, Any]:
    settings = app_settings.load(session)
    snapshot = latest_snapshot(session, project.id, as_of)
    active_blocker = select(Blocker.id).where(
        Blocker.project_id == project.id,
        Blocker.archived_at.is_(None),
        Blocker.status.not_in(TERMINAL["blocker"]),
    )
    overdue_action = select(ActionItem.id).where(
        ActionItem.project_id == project.id,
        ActionItem.archived_at.is_(None),
        ActionItem.status.not_in(TERMINAL["action"]),
        ActionItem.due_date < as_of,
    )
    window_start = as_of - timedelta(days=int(settings.health_failure_window_days))
    failed, executed = session.execute(
        select(
            func.coalesce(func.sum(TestMetricEntry.failed), 0),
            func.coalesce(func.sum(TestMetricEntry.executed), 0),
        )
        .join(ProjectWorkEntry, ProjectWorkEntry.id == TestMetricEntry.work_entry_id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .where(
            ProjectWorkEntry.project_id == project.id,
            DailyEntry.status.in_(app_settings.reportable_statuses(session)),
            DailyEntry.archived_at.is_(None),
            DailyEntry.work_date > window_start,
            DailyEntry.work_date <= as_of,
        )
    ).one()
    effort_estimate_missing = (project.planned_effort_min or 0) <= 0
    effort_variance_pct = None
    if (
        not effort_estimate_missing
        and snapshot is not None
        and snapshot.planned_effort_to_date_min
    ):
        effort_variance_pct = ratio_pct(
            snapshot.effort_variance_min or 0, snapshot.planned_effort_to_date_min
        )
    return {
        "project_status": project.status,
        "has_snapshot": snapshot is not None,
        "planned_end_date": project.planned_end_date,
        "as_of_date": as_of,
        "planned_bp": snapshot.planned_bp if snapshot else None,
        "actual_bp": snapshot.approved_bp if snapshot else None,
        "forecast_date": snapshot.forecast_completion_date if snapshot else None,
        "critical_blocker": _exists(session, active_blocker.where(Blocker.severity == "critical")),
        "high_blocker": _exists(session, active_blocker.where(Blocker.severity == "high")),
        "critical_overdue_action": _exists(
            session, overdue_action.where(ActionItem.priority == "critical")
        ),
        "high_overdue_action": _exists(
            session, overdue_action.where(ActionItem.priority == "high")
        ),
        "active_high_or_critical_risk": _exists(
            session,
            select(Risk.id).where(
                Risk.project_id == project.id,
                Risk.archived_at.is_(None),
                Risk.status.not_in(TERMINAL["risk"]),
                Risk.severity.in_(("high", "critical")),
            ),
        ),
        "failure_rate_pct": ratio_pct(int(failed), int(executed)),
        "failure_rate_min_executed": int(executed),
        "effort_variance_pct": effort_variance_pct,
        "effort_estimate_missing": effort_estimate_missing,
    }


def thresholds(settings: app_settings.RuntimeSettings) -> dict[str, Any]:
    return {
        "amber_lag_bp": int(Decimal(str(settings.health_amber_lag_pp)) * 100),
        "red_lag_bp": int(Decimal(str(settings.health_red_lag_pp)) * 100),
        "failure_rate_threshold_pct": Decimal(str(settings.health_failure_rate_pct)),
        "failure_rate_minimum_executed": int(settings.health_failure_min_executed),
        "effort_amber_overrun_pct": Decimal(str(settings.health_effort_amber_overrun_pct)),
        "effort_red_overrun_pct": Decimal(str(settings.health_effort_red_overrun_pct)),
        "forecast_red_grace_days": int(settings.health_forecast_red_grace_days),
    }


def calculate(
    session: Session, project: Project, as_of: date
) -> tuple[str, list[HealthRule], dict[str, Any]]:
    settings = app_settings.load(session)
    used = thresholds(settings)
    health, rules = evaluate_project_health(**health_inputs(session, project, as_of), **used)
    return health, rules, {key: str(value) for key, value in used.items()}


def _rules_json(rules: list[HealthRule]) -> str:
    """Serialise rules with numeric observed/threshold values (Decimals become floats)."""

    def _default(value: object) -> object:
        if isinstance(value, Decimal):
            return float(value)
        return str(value)

    return json.dumps(rules, default=_default)


def active_override(session: Session, project_id: int, as_of: date) -> ProjectHealthHistory | None:
    latest = session.scalar(
        select(ProjectHealthHistory)
        .where(ProjectHealthHistory.project_id == project_id)
        .order_by(ProjectHealthHistory.id.desc())
        .limit(1)
    )
    if latest is None or not latest.is_override:
        return None
    if latest.override_expires_on is not None and latest.override_expires_on < as_of:
        return None
    return latest


def assess_health(
    session: Session,
    request: Request | None,
    actor: User | None,
    project: Project,
    *,
    as_of: date | None = None,
    trigger_source: str = "manual",
) -> ProjectHealthHistory:
    as_of = as_of or local_today()
    calculated, rules, used = calculate(session, project, as_of)
    override = active_override(session, project.id, as_of)
    history = ProjectHealthHistory(
        project_id=project.id,
        as_of_date=as_of,
        calculated_health=calculated,
        effective_health=calculated,
        triggered_rules=_rules_json(rules),
        thresholds_used=used,
        rule_version=RULE_VERSION,
        trigger_source=trigger_source,
        created_by_id=actor.id if actor else None,
    )
    if override is not None and override.override_health:
        history.is_override = True
        history.override_health = override.override_health
        history.override_reason = override.override_reason
        history.override_by_id = override.override_by_id
        history.override_expires_on = override.override_expires_on
        history.effective_health = override.override_health
    previous = project.current_health
    project.current_health = history.effective_health
    latest_existing = session.scalar(
        select(ProjectHealthHistory)
        .where(ProjectHealthHistory.project_id == project.id)
        .order_by(ProjectHealthHistory.id.desc())
        .limit(1)
    )
    if (
        latest_existing is not None
        and not history.is_override
        and latest_existing.as_of_date == history.as_of_date
        and latest_existing.effective_health == history.effective_health
        and latest_existing.calculated_health == history.calculated_health
        and latest_existing.trigger_source == history.trigger_source
    ):
        return latest_existing
    session.add(history)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="project_health",
        entity_id=history.id,
        action="create",
        previous_values={"project_id": project.id, "health": previous},
        new_values={
            "project_id": project.id,
            "health": history.effective_health,
            "calculated": calculated,
            "rules": [rule["code"] for rule in rules],
        },
    )
    return history


def override_health(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    *,
    health: str,
    reason: str,
) -> ProjectHealthHistory:
    today = local_today()
    check = Validation()
    if health not in codes(PROJECT_HEALTH):
        check.error("override_health_invalid", "Choose a valid health value.", "health")
    if len(reason.strip()) < 10:
        check.error(
            "override_reason_required", "Give a reason of at least 10 characters.", "reason"
        )
    check.raise_if_errors()
    calculated, rules, used = calculate(session, project, today)
    history = ProjectHealthHistory(
        project_id=project.id,
        as_of_date=today,
        calculated_health=calculated,
        effective_health=health,
        triggered_rules=_rules_json(rules),
        thresholds_used=used,
        rule_version=RULE_VERSION,
        trigger_source="override",
        is_override=True,
        override_health=health,
        override_reason=reason.strip(),
        override_by_id=actor.id,
        override_expires_on=None,
        created_by_id=actor.id,
    )
    previous = project.current_health
    project.current_health = health
    session.add(history)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="project_health",
        entity_id=history.id,
        action="override",
        reason=reason.strip(),
        previous_values={"project_id": project.id, "health": previous, "calculated": calculated},
        new_values={"project_id": project.id, "health": health},
    )
    return history


def rules_of(history: ProjectHealthHistory) -> list[dict[str, Any]]:
    try:
        rules = json.loads(history.triggered_rules or "[]")
    except json.JSONDecodeError:
        return []
    return rules if isinstance(rules, list) else []

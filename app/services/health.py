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
    ProjectMilestone,
    ProjectWorkEntry,
    Risk,
    TestMetricEntry,
    User,
)
from app.services import app_settings
from app.services.audit import record
from app.services.progress import REPORTABLE_STATUSES, latest_snapshot
from app.utils.timeutil import local_today

RULE_VERSION = "health-v1"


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
    overdue_milestone = select(ProjectMilestone.id).where(
        ProjectMilestone.project_id == project.id,
        ProjectMilestone.archived_at.is_(None),
        ProjectMilestone.status.not_in(TERMINAL["milestone"]),
        ProjectMilestone.planned_completion_date < as_of,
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
            DailyEntry.status.in_(REPORTABLE_STATUSES),
            DailyEntry.archived_at.is_(None),
            DailyEntry.work_date > window_start,
            DailyEntry.work_date <= as_of,
        )
    ).one()
    effort_variance_pct = None
    if snapshot is not None and snapshot.planned_effort_to_date_min:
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
        "critical_overdue_milestone": _exists(
            session, overdue_milestone.where(ProjectMilestone.priority == "critical")
        ),
        "high_overdue_milestone": _exists(
            session, overdue_milestone.where(ProjectMilestone.priority == "high")
        ),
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
    }


def thresholds(settings: app_settings.RuntimeSettings) -> dict[str, Any]:
    return {
        "amber_lag_bp": int(Decimal(str(settings.health_amber_lag_pp)) * 100),
        "red_lag_bp": int(Decimal(str(settings.health_red_lag_pp)) * 100),
        "failure_rate_threshold_pct": Decimal(str(settings.health_failure_rate_pct)),
        "failure_rate_minimum_executed": int(settings.health_failure_min_executed),
        "effort_variance_threshold_pct": Decimal(str(settings.health_effort_variance_pct)),
        "forecast_red_grace_days": int(settings.health_forecast_red_grace_days),
    }


def calculate(
    session: Session, project: Project, as_of: date
) -> tuple[str, list[HealthRule], dict[str, Any]]:
    settings = app_settings.load(session)
    used = thresholds(settings)
    health, rules = evaluate_project_health(**health_inputs(session, project, as_of), **used)
    return health, rules, {key: str(value) for key, value in used.items()}


def active_override(session: Session, project_id: int, as_of: date) -> ProjectHealthHistory | None:
    latest = session.scalar(
        select(ProjectHealthHistory)
        .where(ProjectHealthHistory.project_id == project_id)
        .order_by(ProjectHealthHistory.id.desc())
        .limit(1)
    )
    if latest is None or not latest.is_override or latest.override_expires_on is None:
        return None
    return latest if latest.override_expires_on >= as_of else None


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
        triggered_rules=json.dumps(rules, default=str),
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
    expires_on: date,
) -> ProjectHealthHistory:
    settings = app_settings.load(session)
    today = local_today()
    check = Validation()
    if health not in codes(PROJECT_HEALTH):
        check.error("override_health_invalid", "Choose a valid health value.", "health")
    if len(reason.strip()) < 10:
        check.error(
            "override_reason_required", "Give a reason of at least 10 characters.", "reason"
        )
    max_date = today + timedelta(days=int(settings.override_max_review_days))
    if not today <= expires_on <= max_date:
        check.error(
            "override_expiry_invalid",
            f"Expiry must be between today and {max_date.isoformat()}.",
            "expires_on",
        )
    check.raise_if_errors()
    calculated, rules, used = calculate(session, project, today)
    history = ProjectHealthHistory(
        project_id=project.id,
        as_of_date=today,
        calculated_health=calculated,
        effective_health=health,
        triggered_rules=json.dumps(rules, default=str),
        thresholds_used=used,
        rule_version=RULE_VERSION,
        trigger_source="override",
        is_override=True,
        override_health=health,
        override_reason=reason.strip(),
        override_by_id=actor.id,
        override_expires_on=expires_on,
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
        new_values={"project_id": project.id, "health": health, "expires_on": expires_on},
    )
    return history


def rules_of(history: ProjectHealthHistory) -> list[dict[str, Any]]:
    try:
        rules = json.loads(history.triggered_rules or "[]")
    except json.JSONDecodeError:
        return []
    return rules if isinstance(rules, list) else []

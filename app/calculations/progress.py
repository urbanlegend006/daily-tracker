from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from math import ceil
from typing import TypedDict


def weighted_progress(
    dimensions: Sequence[tuple[int, int | None]],
) -> int | None:
    """Return weighted progress in basis points; ignore non-applicable dimensions."""
    applicable = [(weight, value) for weight, value in dimensions if value is not None]
    if not applicable:
        return None
    total_weight = sum(weight for weight, _ in applicable)
    if total_weight <= 0 or any(weight < 0 for weight, _ in applicable):
        raise ValueError("Applicable progress weights must have a positive sum.")
    if any(value is not None and not 0 <= value <= 10000 for _, value in applicable):
        raise ValueError("Progress values must be between 0 and 10000 basis points.")
    weighted = sum(Decimal(weight) * Decimal(value) for weight, value in applicable)
    return int(weighted / Decimal(total_weight))


def calculate_planned_progress(
    *,
    start_date: date,
    planned_end_date: date,
    snapshot_date: date,
    baseline_bp: int,
) -> int:
    if not 0 <= baseline_bp <= 10000:
        raise ValueError("Baseline progress must be between 0 and 10000 basis points.")
    total_days = max(1, (planned_end_date - start_date).days)
    elapsed_days = (snapshot_date - start_date).days
    fraction = min(1, max(0, elapsed_days / total_days))
    return int(baseline_bp + (10000 - baseline_bp) * fraction)


def forecast_completion_date(
    *,
    snapshot_date: date,
    actual_bp: int | None,
    elapsed_days: int,
) -> date | None:
    if actual_bp is None or not 0 <= actual_bp <= 10000:
        return None
    if actual_bp == 10000:
        return snapshot_date
    if actual_bp == 0 or elapsed_days < 1:
        return None
    remaining_days = ceil((10000 - actual_bp) * elapsed_days / actual_bp)
    max_days = (date.max - snapshot_date).days
    return snapshot_date + timedelta(days=min(remaining_days, max_days))


class HealthRule(TypedDict):
    code: str
    level: str
    message: str
    observed: str | int | float
    threshold: str | int | float


def effort_rag_status(
    actual_min: int | float,
    estimated_min: int | float | None,
    *,
    amber_overrun_pct: Decimal = Decimal(10),
    red_overrun_pct: Decimal = Decimal(15),
) -> str:
    """Classify actual vs. estimated effort as green, amber, red, or not_evaluated.

    Under-budget and up to +amber_overrun_pct are green. Overruns > amber_overrun_pct
    and <= red_overrun_pct are amber. Overruns > red_overrun_pct are red.
    """
    if estimated_min is None or estimated_min <= 0:
        return "not_evaluated"
    overrun_pct = (
        (Decimal(str(actual_min)) - Decimal(str(estimated_min)))
        * Decimal(100)
        / Decimal(str(estimated_min))
    )
    if overrun_pct > red_overrun_pct:
        return "red"
    if overrun_pct > amber_overrun_pct:
        return "amber"
    return "green"


def evaluate_project_health(
    *,
    project_status: str,
    has_snapshot: bool,
    planned_end_date: date | None,
    as_of_date: date,
    planned_bp: int | None,
    actual_bp: int | None,
    forecast_date: date | None,
    critical_blocker: bool = False,
    high_blocker: bool = False,
    critical_overdue_action: bool = False,
    high_overdue_action: bool = False,
    active_high_or_critical_risk: bool = False,
    failure_rate_pct: Decimal | None = None,
    failure_rate_min_executed: int = 0,
    effort_variance_pct: Decimal | None = None,
    effort_estimate_missing: bool = False,
    amber_lag_bp: int = 500,
    red_lag_bp: int = 1500,
    failure_rate_threshold_pct: Decimal = Decimal(20),
    failure_rate_minimum_executed: int = 20,
    effort_amber_overrun_pct: Decimal = Decimal(10),
    effort_red_overrun_pct: Decimal = Decimal(15),
    effort_variance_threshold_pct: Decimal | None = None,
    forecast_red_grace_days: int = 14,
    on_hold: bool = False,
    actual_end_date: date | None = None,
) -> tuple[str, list[HealthRule]]:
    if project_status in {"pending", "proposed", "archived"}:
        return "not_assessed", []
    if actual_end_date is not None:
        return "green", [
            {
                "code": "H-COMPLETED",
                "level": "green",
                "message": "Project completed.",
                "observed": str(actual_end_date),
                "threshold": "actual_end_date",
            }
        ]
    if on_hold:
        return "amber", [
            {
                "code": "H-ON-HOLD",
                "level": "amber",
                "message": "Project is currently on hold.",
                "observed": "on_hold",
                "threshold": "active",
            }
        ]
    if planned_end_date is None or not has_snapshot:
        return "not_assessed", []

    rules: list[HealthRule] = []

    def add(
        code: str,
        level: str,
        message: str,
        observed: str | int | float,
        threshold: str | int | float,
    ) -> None:
        rules.append(
            {
                "code": code,
                "level": level,
                "message": message,
                "observed": observed,
                "threshold": threshold,
            }
        )

    lag_bp = planned_bp - actual_bp if planned_bp is not None and actual_bp is not None else None
    if lag_bp is not None and lag_bp > red_lag_bp:
        add("H-R1", "red", "Progress is materially behind plan.", lag_bp, red_lag_bp)
    if critical_blocker:
        add("H-R2", "red", "A critical blocker is active.", 1, 0)
    if critical_overdue_action:
        add("H-R4", "red", "A critical action is overdue.", 1, 0)

    forecast_red = forecast_date is not None and forecast_date > planned_end_date + timedelta(
        days=forecast_red_grace_days
    )
    overdue_and_incomplete = (
        as_of_date > planned_end_date and actual_bp is not None and actual_bp < 10000
    )
    if forecast_red or overdue_and_incomplete:
        observed = forecast_date.isoformat() if forecast_red and forecast_date else actual_bp or 0
        threshold = (
            (planned_end_date + timedelta(days=forecast_red_grace_days)).isoformat()
            if forecast_red
            else 10000
        )
        add("H-R5", "red", "Completion is forecast materially late.", observed, threshold)

    if lag_bp is not None and amber_lag_bp < lag_bp <= red_lag_bp:
        add("H-A1", "amber", "Progress is behind plan.", lag_bp, amber_lag_bp)
    if active_high_or_critical_risk:
        add("H-A2", "amber", "A high or critical risk is active.", 1, 0)
    if high_overdue_action:
        add("H-A4", "amber", "A high-priority action is overdue.", 1, 0)
    if (
        failure_rate_pct is not None
        and failure_rate_min_executed >= failure_rate_minimum_executed
        and failure_rate_pct > failure_rate_threshold_pct
    ):
        add(
            "H-A5",
            "amber",
            "Test failure rate exceeds the threshold.",
            float(failure_rate_pct),
            float(failure_rate_threshold_pct),
        )
    if effort_estimate_missing:
        add(
            "H-E0",
            "info",
            "Effort health not evaluated because no effort estimate was given for this project.",
            "No estimate",
            "Planned effort > 0",
        )
    elif effort_variance_pct is not None:
        if effort_variance_pct > effort_red_overrun_pct:
            add(
                "H-R6",
                "red",
                "Actual effort exceeds estimated effort to date by more than the red threshold.",
                float(effort_variance_pct),
                float(effort_red_overrun_pct),
            )
        elif effort_variance_pct > effort_amber_overrun_pct:
            add(
                "H-A6",
                "amber",
                "Actual effort exceeds estimated effort to date by more than the amber threshold.",
                float(effort_variance_pct),
                float(effort_amber_overrun_pct),
            )
    if forecast_date is not None and planned_end_date < forecast_date <= (
        planned_end_date + timedelta(days=forecast_red_grace_days)
    ):
        add(
            "H-A7",
            "amber",
            "Completion is forecast after the planned end date.",
            forecast_date.isoformat(),
            planned_end_date.isoformat(),
        )
    if high_blocker:
        add("H-A8", "amber", "A high-severity blocker is active.", 1, 0)

    if any(rule["level"] == "red" for rule in rules):
        return "red", rules
    if any(rule["level"] == "amber" for rule in rules):
        return "amber", rules
    return "green", rules

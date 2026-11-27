from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.calculations.progress import (
    calculate_planned_progress,
    evaluate_project_health,
    forecast_completion_date,
    weighted_progress,
)


def test_weighted_progress_renormalises_non_applicable_dimensions() -> None:
    assert weighted_progress([(5000, 10000), (5000, 0)]) == 5000
    assert weighted_progress([(3000, 10000), (7000, None)]) == 10000
    assert weighted_progress([(1000, None)]) is None


def test_weighted_progress_rejects_invalid_values() -> None:
    with pytest.raises(ValueError):
        weighted_progress([(0, 5000)])
    with pytest.raises(ValueError):
        weighted_progress([(5000, 12000)])


def test_planned_progress_is_linear_and_clamped() -> None:
    kwargs: dict[str, Any] = {"start_date": date(2026, 1, 1), "planned_end_date": date(2026, 1, 11)}
    assert (
        calculate_planned_progress(snapshot_date=date(2026, 1, 6), baseline_bp=0, **kwargs) == 5000
    )
    assert (
        calculate_planned_progress(snapshot_date=date(2025, 12, 1), baseline_bp=1000, **kwargs)
        == 1000
    )
    assert (
        calculate_planned_progress(snapshot_date=date(2027, 1, 1), baseline_bp=0, **kwargs) == 10000
    )


def test_forecast_completion() -> None:
    assert forecast_completion_date(
        snapshot_date=date(2026, 1, 11), actual_bp=5000, elapsed_days=10
    ) == date(2026, 1, 21)
    assert (
        forecast_completion_date(snapshot_date=date(2026, 1, 11), actual_bp=0, elapsed_days=10)
        is None
    )
    assert forecast_completion_date(
        snapshot_date=date(2026, 1, 11), actual_bp=10000, elapsed_days=10
    ) == date(2026, 1, 11)


BASE: dict[str, Any] = {
    "project_status": "active",
    "has_snapshot": True,
    "planned_end_date": date(2026, 12, 31),
    "as_of_date": date(2026, 6, 1),
    "forecast_date": date(2026, 12, 1),
}


def _health(**overrides: Any) -> tuple[str, list[str]]:
    health, rules = evaluate_project_health(
        **{**BASE, "planned_bp": 5000, "actual_bp": 5000, **overrides}
    )
    return health, [rule["code"] for rule in rules]


@pytest.mark.parametrize(
    ("overrides", "health", "rule"),
    [
        ({}, "green", None),
        ({"actual_bp": 4500}, "green", None),
        ({"actual_bp": 4400}, "amber", "H-A1"),
        ({"actual_bp": 3500}, "amber", "H-A1"),
        ({"actual_bp": 3400}, "red", "H-R1"),
        ({"critical_blocker": True}, "red", "H-R2"),
        ({"critical_overdue_milestone": True}, "red", "H-R3"),
        ({"critical_overdue_action": True}, "red", "H-R4"),
        ({"forecast_date": date(2027, 2, 1)}, "red", "H-R5"),
        ({"active_high_or_critical_risk": True}, "amber", "H-A2"),
        ({"high_overdue_milestone": True}, "amber", "H-A3"),
        ({"high_overdue_action": True}, "amber", "H-A4"),
        ({"failure_rate_pct": Decimal(30), "failure_rate_min_executed": 25}, "amber", "H-A5"),
        ({"effort_variance_pct": Decimal(-35)}, "amber", "H-A6"),
        ({"high_blocker": True}, "amber", "H-A8"),
    ],
)
def test_health_rules(overrides: dict[str, Any], health: str, rule: str | None) -> None:
    result, rules = _health(**overrides)
    assert result == health
    if rule:
        assert rule in rules
    else:
        assert rules == []


def test_failure_rate_rule_needs_minimum_volume() -> None:
    assert _health(failure_rate_pct=Decimal(90), failure_rate_min_executed=5)[0] == "green"


def test_health_precedence_for_status_and_missing_snapshot() -> None:
    assert _health(project_status="on_hold", critical_blocker=True)[0] == "on_hold"
    assert _health(project_status="completed")[0] == "completed"
    assert _health(has_snapshot=False)[0] == "not_assessed"
    assert _health(project_status="proposed")[0] == "not_assessed"

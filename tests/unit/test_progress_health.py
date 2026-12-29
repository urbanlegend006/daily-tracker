from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.calculations.progress import (
    calculate_planned_progress,
    effort_rag_status,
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
        ({"critical_overdue_action": True}, "red", "H-R4"),
        ({"forecast_date": date(2027, 2, 1)}, "red", "H-R5"),
        ({"active_high_or_critical_risk": True}, "amber", "H-A2"),
        ({"high_overdue_action": True}, "amber", "H-A4"),
        ({"failure_rate_pct": Decimal(30), "failure_rate_min_executed": 25}, "amber", "H-A5"),
        ({"effort_variance_pct": Decimal(-35)}, "green", None),
        ({"effort_variance_pct": Decimal(10)}, "green", None),
        ({"effort_variance_pct": Decimal("10.1")}, "amber", "H-A6"),
        ({"effort_variance_pct": Decimal(15)}, "amber", "H-A6"),
        ({"effort_variance_pct": Decimal("15.1")}, "red", "H-R6"),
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


def test_effort_estimate_missing_is_not_evaluated_with_clear_message() -> None:
    health, rules = evaluate_project_health(
        **{**BASE, "planned_bp": 5000, "actual_bp": 5000, "effort_estimate_missing": True}
    )
    assert health == "green"
    assert len(rules) == 1
    assert rules[0]["code"] == "H-E0"
    assert rules[0]["level"] == "info"
    assert "no effort estimate" in rules[0]["message"].lower()


@pytest.mark.parametrize(
    ("actual", "estimated", "expected"),
    [
        (0, 0, "not_evaluated"),
        (50, 0, "not_evaluated"),
        (80, 100, "green"),
        (110, 100, "green"),
        (111, 100, "amber"),
        (115, 100, "amber"),
        (116, 100, "red"),
    ],
)
def test_effort_rag_status_thresholds(actual: int, estimated: int, expected: str) -> None:
    assert effort_rag_status(actual, estimated) == expected


def test_health_precedence_for_status_and_missing_snapshot() -> None:
    assert _health(project_status="pending", critical_blocker=True)[0] == "not_assessed"
    assert _health(project_status="archived")[0] == "not_assessed"
    assert _health(has_snapshot=False)[0] == "not_assessed"
    assert _health(project_status="proposed")[0] == "not_assessed"


def test_health_completed_and_on_hold_rules():
    from app.calculations.progress import evaluate_project_health

    completed = evaluate_project_health(
        project_status="active",
        has_snapshot=True,
        planned_end_date=date(2026, 1, 1),
        as_of_date=date(2026, 2, 1),
        planned_bp=5000,
        actual_bp=5000,
        forecast_date=None,
        actual_end_date=date(2026, 1, 20),
    )
    assert completed[0] == "green"
    assert completed[1][0]["code"] == "H-COMPLETED"

    on_hold = evaluate_project_health(
        project_status="active",
        has_snapshot=True,
        planned_end_date=date(2026, 1, 1),
        as_of_date=date(2026, 2, 1),
        planned_bp=5000,
        actual_bp=5000,
        forecast_date=None,
        on_hold=True,
    )
    assert on_hold[0] == "amber"
    assert on_hold[1][0]["code"] == "H-ON-HOLD"


def test_rules_json_serialises_decimals_as_numbers():
    import json
    from decimal import Decimal

    from app.services.health import _rules_json

    payload = json.loads(
        _rules_json(
            [
                {
                    "code": "H-R5",
                    "level": "amber",
                    "message": "m",
                    "observed": Decimal("12.5"),
                    "threshold": 20,
                },
                {
                    "code": "H-X",
                    "level": "green",
                    "message": "m",
                    "observed": date(2026, 1, 1),
                    "threshold": None,
                },
            ]
        )
    )
    assert payload[0]["observed"] == 12.5
    assert payload[1]["observed"] == "2026-01-01"
    assert payload[1]["threshold"] is None


def test_active_override_expires(env):
    from datetime import timedelta

    from sqlalchemy import select

    from app.models import Project, ProjectHealthHistory
    from app.services.health import active_override
    from app.utils.timeutil import local_today

    with env.sessions() as session:
        project = session.scalar(select(Project))
        assert project is not None
        session.add(
            ProjectHealthHistory(
                project_id=project.id,
                as_of_date=local_today(),
                calculated_health="green",
                effective_health="amber",
                triggered_rules="[]",
                thresholds_used={},
                rule_version=1,
                trigger_source="override",
                is_override=True,
                override_health="amber",
                override_reason="temporary override for testing",
                override_expires_on=local_today() - timedelta(days=1),
                override_by_id=env.user_id("admin1"),
            )
        )
        session.commit()
        assert active_override(session, project.id, local_today()) is None


def test_ahead_of_plan_and_under_effort_still_amber_with_risk_and_overdue_action() -> None:
    health, rules = _health(
        planned_bp=7000,
        actual_bp=7450,
        effort_variance_pct=Decimal("-63.6"),
        active_high_or_critical_risk=True,
        high_overdue_action=True,
        failure_rate_pct=Decimal("6.2"),
        failure_rate_min_executed=81,
    )
    assert health == "amber"
    assert rules == ["H-A2", "H-A4"]


def test_effort_combo_tooltip_distinguishes_effort_variance_from_overall_health() -> None:
    from pathlib import Path

    js = (Path(__file__).resolve().parents[2] / "app/static/js/charts.js").read_text(
        encoding="utf-8"
    )
    assert '"Within estimate"' in js
    assert '"Effort variance"' in js
    assert 'tooltipRow("Variance",' not in js


def test_health_rule_value_explicit_rule_codes() -> None:
    from app.utils.formatting import health_rule_value

    assert health_rule_value(120, rule_code="H-R6") == "120%"
    assert health_rule_value(100, rule_code="H-A5") == "100%"
    assert health_rule_value(25, rule_code="H-A5") == "25%"
    assert health_rule_value(1500, rule_code="H-R1") == "15 pts"
    assert health_rule_value(550, rule_code="H-A1") == "5.5 pts"
    assert health_rule_value(1, rule_code="H-R2") == "Yes"
    assert health_rule_value(0, rule_code="H-R2") == "None"
    assert health_rule_value(True, rule_code="H-A2") == "Yes"
    assert health_rule_value(False, rule_code="H-A2") == "None"
    assert health_rule_value("2027-02-01", rule_code="H-R5") == "01 Feb 2027"
    assert health_rule_value("not-a-date", rule_code="H-R5") == "not-a-date"
    assert health_rule_value(10000, rule_code="H-R5") == "100%"
    assert health_rule_value("No estimate", rule_code="H-E0") == "No estimate"


def test_csv_cell_neutralizes_formula_injection() -> None:
    from app.services.exports import cell

    assert cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert cell("+1+1") == "'+1+1"
    assert cell("-cmd") == "'-cmd"
    assert cell("@foo") == "'@foo"
    assert cell("\tcmd") == "'\tcmd"
    assert cell("\rcmd") == "'\rcmd"
    assert cell("normal text") == "normal text"
    assert cell(42) == 42


def test_project_input_coerces_blank_baselines_to_zero() -> None:
    from app.schemas.projects import ProjectInput

    data = ProjectInput.model_validate(
        {
            "code": "P-BLANK",
            "name": "Blank baselines",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-06-01",
            "planned_effort_hours": "",
            "planned_capacity_hours": None,
            "planned_test_cases": " ",
            "planned_automation_candidates": None,
        }
    )
    assert data.planned_effort_hours == 0
    assert data.planned_capacity_hours == 0
    assert data.planned_test_cases == 0
    assert data.planned_automation_candidates == 0


def test_hsts_header_in_production_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(main.settings, "app_env", "production")
    response = TestClient(main.app).get("/health")
    assert response.headers.get("Strict-Transport-Security") == (
        "max-age=31536000; includeSubDomains"
    )

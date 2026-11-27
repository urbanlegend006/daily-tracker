from datetime import date
from decimal import Decimal

import pytest

from app.calculations.capacity import calculate_capacity, ratio_pct
from app.calculations.rates import format_percent, metric_rates
from app.services.dashboard import working_days


def test_john_acceptance_capacity() -> None:
    totals = calculate_capacity(standard_min=480, project_min=480)
    assert totals.available_min == 480
    assert totals.total_recorded_min == 480
    assert totals.capacity_utilization_pct == Decimal(100)
    assert totals.project_utilization_pct == Decimal(100)
    assert totals.overtime_min == 0
    assert totals.unaccounted_min == 0


def test_working_days_skip_shared_holidays() -> None:
    days = working_days(
        date(2026, 11, 21),
        date(2026, 11, 27),
        [0, 1, 2, 3, 4],
        {date(2026, 11, 25)},
    )
    assert days == [
        date(2026, 11, 23),
        date(2026, 11, 24),
        date(2026, 11, 26),
        date(2026, 11, 27),
    ]


def test_overtime_and_unaccounted_time() -> None:
    over = calculate_capacity(standard_min=480, project_min=540, meeting_min=60)
    assert over.total_recorded_min == 600
    assert over.overtime_min == 120
    assert over.unaccounted_min == 0
    under = calculate_capacity(standard_min=480, leave_min=120, project_min=180)
    assert under.available_min == 360
    assert under.unaccounted_min == 180
    assert under.overtime_min == 0


def test_productive_hours_follow_configurable_flags() -> None:
    totals = calculate_capacity(
        standard_min=480,
        project_min=240,
        meeting_min=60,
        training_min=60,
        admin_min=60,
        support_min=30,
        other_min=30,
    )
    assert totals.productive_min == 240 + 60 + 30
    flipped = calculate_capacity(
        standard_min=480,
        project_min=240,
        meeting_min=60,
        training_min=60,
        meeting_productive=False,
        training_productive=True,
    )
    assert flipped.productive_min == 300


def test_full_day_leave_has_no_utilization() -> None:
    totals = calculate_capacity(standard_min=480, leave_min=480)
    assert totals.available_min == 0
    assert totals.capacity_utilization_pct is None
    assert totals.project_utilization_pct is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"standard_min": 480, "project_min": -15},
        {"standard_min": 480, "leave_min": 300, "holiday_min": 240},
    ],
)
def test_invalid_capacity_inputs_raise(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        calculate_capacity(**kwargs)


def test_ratio_handles_zero_denominator() -> None:
    assert ratio_pct(5, 0) is None
    assert ratio_pct(None, 5) is None
    assert ratio_pct(1, 3) == Decimal(100) / Decimal(3)


@pytest.mark.parametrize(
    ("passed", "failed", "executed", "pass_rate", "failure_rate"),
    [
        (3, 1, 4, "75%", "25%"),
        (5, 15, 20, "25%", "75%"),
        (5, 0, 5, "100%", "0%"),
        (13, 16, 29, "44.8%", "55.2%"),
    ],
)
def test_acceptance_rates(
    passed: int, failed: int, executed: int, pass_rate: str, failure_rate: str
) -> None:
    rates = metric_rates({"passed": passed, "failed": failed, "executed": executed})
    assert format_percent(rates["pass_rate"]) == pass_rate
    assert format_percent(rates["failure_rate"]) == failure_rate


def test_all_metric_rates_and_zero_denominators() -> None:
    rates = metric_rates(
        {
            "planned": 20,
            "designed": 10,
            "reviewed": 5,
            "automation_candidates": 8,
            "automated": 2,
            "executed": 10,
            "passed": 6,
            "failed": 2,
            "blocked": 2,
            "defects_raised": 4,
            "defects_closed": 1,
        }
    )
    assert rates["execution_progress"] == Decimal(50)
    assert rates["design_progress"] == Decimal(50)
    assert rates["review_progress"] == Decimal(50)
    assert rates["automation_progress"] == Decimal(25)
    assert rates["defect_closure_rate"] == Decimal(25)
    assert rates["blocked_rate"] == Decimal(20)
    empty = metric_rates({})
    assert all(value is None for value in empty.values())
    with pytest.raises(ValueError):
        metric_rates({"executed": -1})


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "Not applicable"),
        (Decimal("75"), "75%"),
        (Decimal("44.827"), "44.8%"),
        (Decimal("NaN"), "Not applicable"),
        (Decimal("Infinity"), "Not applicable"),
        (Decimal("0.05"), "0.1%"),
    ],
)
def test_format_percent_never_leaks_invalid_values(value: Decimal | None, expected: str) -> None:
    assert format_percent(value) == expected

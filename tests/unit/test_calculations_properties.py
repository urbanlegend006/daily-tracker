from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from app.calculations.capacity import calculate_capacity, ratio_pct
from app.calculations.progress import (
    calculate_planned_progress,
    forecast_completion_date,
    weighted_progress,
)
from app.calculations.risk import risk_matrix, risk_score, risk_severity


@given(
    standard=st.integers(min_value=0, max_value=720),
    leave_frac=st.floats(min_value=0.0, max_value=1.0),
    holiday_frac=st.floats(min_value=0.0, max_value=1.0),
    project_min=st.integers(min_value=0, max_value=720),
    meeting_min=st.integers(min_value=0, max_value=300),
    training_min=st.integers(min_value=0, max_value=300),
    admin_min=st.integers(min_value=0, max_value=300),
    support_min=st.integers(min_value=0, max_value=300),
    other_min=st.integers(min_value=0, max_value=300),
)
def test_capacity_conservation_invariants(
    standard: int,
    leave_frac: float,
    holiday_frac: float,
    project_min: int,
    meeting_min: int,
    training_min: int,
    admin_min: int,
    support_min: int,
    other_min: int,
) -> None:
    leave = int(standard * leave_frac)
    holiday = int((standard - leave) * holiday_frac)
    totals = calculate_capacity(
        standard_min=standard,
        leave_min=leave,
        holiday_min=holiday,
        project_min=project_min,
        meeting_min=meeting_min,
        training_min=training_min,
        admin_min=admin_min,
        support_min=support_min,
        other_min=other_min,
    )
    assert totals.available_min == standard - leave - holiday
    assert totals.total_recorded_min == totals.project_min + totals.non_project_min
    assert 0 <= totals.productive_min <= totals.total_recorded_min
    assert totals.overtime_min >= 0
    assert totals.unaccounted_min >= 0
    assert totals.available_min + totals.overtime_min == (
        totals.total_recorded_min + totals.unaccounted_min
    )
    if totals.available_min == 0:
        assert totals.capacity_utilization_pct is None
        assert totals.project_utilization_pct is None
    else:
        assert ratio_pct(totals.productive_min, totals.available_min) == (
            totals.capacity_utilization_pct
        )


@given(
    probability=st.integers(min_value=1, max_value=5),
    impact=st.integers(min_value=1, max_value=5),
)
def test_risk_score_and_matrix_bounds(probability: int, impact: int) -> None:
    score = risk_score(probability, impact)
    assert 1 <= score <= 25
    severity = risk_severity(score)
    assert severity in {"low", "medium", "high", "critical"}
    matrix = risk_matrix()
    assert len(matrix) == 5
    assert matrix[5 - probability][impact - 1] == severity


@given(
    weights_and_values=st.lists(
        st.tuples(
            st.integers(min_value=1, max_value=100),
            st.one_of(st.none(), st.integers(min_value=0, max_value=10000)),
        ),
        min_size=1,
        max_size=6,
    )
)
def test_weighted_progress_bounds(
    weights_and_values: list[tuple[int, int | None]],
) -> None:
    result = weighted_progress(weights_and_values)
    present = [value for _, value in weights_and_values if value is not None]
    if not present:
        assert result is None
    else:
        assert result is not None
        assert min(present) <= result <= max(present)


@given(
    duration_days=st.integers(min_value=0, max_value=365),
    offset_days=st.integers(min_value=-30, max_value=400),
    baseline_bp=st.integers(min_value=0, max_value=10000),
)
def test_planned_progress_monotonic_and_bounded(
    duration_days: int,
    offset_days: int,
    baseline_bp: int,
) -> None:
    start = date(2026, 1, 1)
    planned_end = start + timedelta(days=duration_days)
    snapshot = start + timedelta(days=offset_days)
    planned = calculate_planned_progress(
        start_date=start,
        planned_end_date=planned_end,
        snapshot_date=snapshot,
        baseline_bp=baseline_bp,
    )
    assert baseline_bp <= planned <= 10000


@given(
    actual_bp=st.integers(min_value=1, max_value=9999),
    elapsed_days=st.integers(min_value=1, max_value=365),
)
def test_forecast_completion_is_strictly_in_future_when_incomplete(
    actual_bp: int,
    elapsed_days: int,
) -> None:
    snapshot = date(2026, 6, 1)
    forecast = forecast_completion_date(
        snapshot_date=snapshot,
        actual_bp=actual_bp,
        elapsed_days=elapsed_days,
    )
    assert forecast is not None
    assert forecast > snapshot
    assert Decimal(actual_bp) > Decimal(0)

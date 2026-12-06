from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal

from app.calculations.capacity import ratio_pct

# KPI name -> (numerator count, denominator count). The single definition used by every layer.
RATE_DEFINITIONS: dict[str, tuple[str, str]] = {
    "pass_rate": ("passed", "executed"),
    "failure_rate": ("failed", "executed"),
    "blocked_rate": ("blocked", "executed"),
    "skipped_rate": ("skipped", "executed"),
    "execution_progress": ("executed", "planned"),
    "design_progress": ("designed", "planned"),
    "review_progress": ("reviewed", "designed"),
    "automation_progress": ("automated", "automation_candidates"),
    "defect_closure_rate": ("defects_closed", "defects_raised"),
}


def metric_rates(counts: Mapping[str, int | None]) -> dict[str, Decimal | None]:
    """All test-metric KPIs; a zero or missing denominator yields None (not applicable)."""
    if any(value is not None and value < 0 for value in counts.values()):
        raise ValueError("Test counts cannot be negative.")
    return {
        name: ratio_pct(counts.get(numerator) or 0, counts.get(denominator) or 0)
        for name, (numerator, denominator) in RATE_DEFINITIONS.items()
    }


def format_percent(value: Decimal | float | int | None, empty: str = "Not applicable") -> str:
    if value is None:
        return empty
    decimal_value = Decimal(str(value))
    if not decimal_value.is_finite():
        return empty
    rounded = decimal_value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if rounded == rounded.to_integral():
        return f"{rounded:.0f}%"
    return f"{rounded:.1f}%"


def defect_density_per_100(defects_raised: int, executed: int) -> Decimal | None:
    """Defects raised per 100 executed tests; None when executed is zero."""
    if executed <= 0:
        return None
    return (Decimal(defects_raised) * Decimal(100) / Decimal(executed)).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )


def automation_savings_hours(
    automated_runs: int,
    *,
    manual_minutes_per_case: int = 15,
    automated_minutes_per_case: int = 1,
) -> Decimal:
    """Estimated gross manual-equivalent hours saved by automated test runs."""
    if automated_runs <= 0:
        return Decimal("0.0")
    net_minutes = max(0, manual_minutes_per_case - automated_minutes_per_case) * automated_runs
    return (Decimal(net_minutes) / Decimal(60)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

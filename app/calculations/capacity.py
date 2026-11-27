from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class CapacityTotals:
    project_min: int
    non_project_min: int
    total_recorded_min: int
    available_min: int
    productive_min: int
    overtime_min: int
    unaccounted_min: int

    @property
    def capacity_utilization_pct(self) -> Decimal | None:
        return ratio_pct(self.productive_min, self.available_min)

    @property
    def project_utilization_pct(self) -> Decimal | None:
        return ratio_pct(self.project_min, self.available_min)


def ratio_pct(numerator: int | Decimal | None, denominator: int | Decimal | None) -> Decimal | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return Decimal(numerator) * Decimal(100) / Decimal(denominator)


def calculate_capacity(
    *,
    standard_min: int,
    leave_min: int = 0,
    holiday_min: int = 0,
    project_min: int = 0,
    meeting_min: int = 0,
    training_min: int = 0,
    admin_min: int = 0,
    support_min: int = 0,
    other_min: int = 0,
    meeting_productive: bool = True,
    training_productive: bool = False,
    admin_productive: bool = False,
    support_productive: bool = True,
    other_productive: bool = False,
) -> CapacityTotals:
    values = (
        standard_min,
        leave_min,
        holiday_min,
        project_min,
        meeting_min,
        training_min,
        admin_min,
        support_min,
        other_min,
    )
    if any(value < 0 for value in values):
        raise ValueError("Hours cannot be negative.")
    if leave_min + holiday_min > standard_min:
        raise ValueError("Leave and holiday hours cannot exceed standard capacity.")
    non_project = meeting_min + training_min + admin_min + support_min + other_min
    available = standard_min - leave_min - holiday_min
    recorded = project_min + non_project
    productive = project_min
    productive += meeting_min if meeting_productive else 0
    productive += training_min if training_productive else 0
    productive += admin_min if admin_productive else 0
    productive += support_min if support_productive else 0
    productive += other_min if other_productive else 0
    return CapacityTotals(
        project_min=project_min,
        non_project_min=non_project,
        total_recorded_min=recorded,
        available_min=available,
        productive_min=productive,
        overtime_min=max(0, recorded - available),
        unaccounted_min=max(0, available - recorded),
    )

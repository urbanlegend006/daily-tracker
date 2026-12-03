from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.errors import DomainError
from app.schemas.entries import DailyEntryInput, MetricInput, parse_entry
from app.services.daily_entries import increment_errors


def test_daily_entry_accepts_quarter_hour_values() -> None:
    payload = DailyEntryInput(
        work_date=date(2026, 11, 16),
        job_function="Automation Engineer",
        standard_capacity_hours=Decimal("8"),
        meeting_hours=Decimal("0.25"),
    )

    assert payload.meeting_hours == Decimal("0.25")
    assert increment_errors(payload, 15) == []


def test_daily_entry_rejects_non_quarter_hour_values() -> None:
    payload = DailyEntryInput(
        work_date=date(2026, 11, 16),
        job_function="Automation Engineer",
        standard_capacity_hours=Decimal("8"),
        meeting_hours=Decimal("0.1"),
    )

    errors = increment_errors(payload, 15)
    assert [error.field for error in errors] == ["meeting_hours"]
    assert "15-minute increments" in errors[0].message


def test_metric_outcomes_cannot_exceed_execution_count() -> None:
    with pytest.raises(ValidationError, match="cannot exceed executed"):
        MetricInput(testing_category_id=1, executed=2, passed=2, failed=1)
    with pytest.raises(ValidationError, match="individually exceed executed"):
        MetricInput(testing_category_id=1, executed=2, passed=3)
    assert (
        MetricInput(testing_category_id=1, executed=4, passed=3, failed=1, not_run=9).not_run == 9
    )


def test_negative_counts_and_hours_are_rejected() -> None:
    with pytest.raises(ValidationError):
        MetricInput(testing_category_id=1, failed=-1)
    with pytest.raises(ValidationError):
        DailyEntryInput(
            work_date=date(2026, 11, 16),
            job_function="Automation Engineer",
            standard_capacity_hours=Decimal(8),
            meeting_hours=Decimal(-1),
        )


def test_leave_cannot_exceed_standard_capacity() -> None:
    with pytest.raises(ValidationError, match="Leave and holiday"):
        DailyEntryInput(
            work_date=date(2026, 11, 16),
            job_function="Automation Engineer",
            standard_capacity_hours=Decimal(8),
            leave_hours=Decimal(6),
            holiday_hours=Decimal(3),
        )


def test_parse_entry_reports_field_paths() -> None:
    with pytest.raises(DomainError) as error:
        parse_entry(
            {
                "work_date": "2026-11-16",
                "job_function": "Automation Engineer",
                "standard_capacity_hours": "8",
                "works": [
                    {
                        "project_id": 0,
                        "activity_type_id": 1,
                        "title": "x",
                        "metrics": [{"testing_category_id": 1, "executed": 1, "passed": 2}],
                    }
                ],
            }
        )
    fields = {detail.field for detail in error.value.details}
    assert "works[0].project_id" in fields
    assert "works[0].metrics[0]" in fields
    assert "Project is required." in " ".join(d.message for d in error.value.details)

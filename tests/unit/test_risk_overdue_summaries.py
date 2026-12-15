from datetime import UTC, date, datetime

import pytest

from app.calculations.overdue import is_overdue_at, is_overdue_date
from app.calculations.risk import risk_matrix, risk_score, risk_severity
from app.calculations.summaries import (
    DailySummaryInput,
    ProjectSummaryInput,
    TeamSummaryInput,
    daily_summary,
    project_summary,
    team_summary,
)


@pytest.mark.parametrize(
    ("probability", "impact", "severity"),
    [
        (1, 1, "low"),
        (2, 2, "low"),
        (1, 5, "medium"),
        (3, 3, "medium"),
        (2, 5, "high"),
        (3, 4, "high"),
        (3, 5, "critical"),
        (5, 5, "critical"),
    ],
)
def test_risk_matrix_bands(probability: int, impact: int, severity: str) -> None:
    assert risk_severity(risk_score(probability, impact)) == severity


def test_risk_validation_and_matrix_shape() -> None:
    with pytest.raises(ValueError):
        risk_score(0, 3)
    with pytest.raises(ValueError):
        risk_severity(26)
    matrix = risk_matrix()
    assert len(matrix) == 5 and all(len(row) == 5 for row in matrix)
    assert matrix[0][4] == "critical"  # probability 5, impact 5
    assert matrix[4][0] == "low"  # probability 1, impact 1
    assert risk_severity(5, low_max=5, medium_max=9, high_max=14) == "low"


def test_overdue_rules() -> None:
    today = date(2026, 11, 20)
    assert is_overdue_date("action", "open", date(2026, 11, 19), today)
    assert not is_overdue_date("action", "done", date(2026, 11, 1), today)
    assert not is_overdue_date("action", "open", today, today)
    assert is_overdue_date("deliverable", "in_progress", date(2026, 11, 19), today)
    now = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    assert is_overdue_at("followup", "review", datetime(2026, 11, 16, 16, 30), now)
    assert not is_overdue_at("followup", "closed", datetime(2026, 11, 16, 16, 30), now)


def test_john_summary_matches_specification() -> None:
    text = daily_summary(
        DailySummaryInput(
            engineer="John",
            work_date=date(2026, 11, 16),
            project_minutes=480,
            project_count=2,
            executed=29,
            passed=13,
            failed=16,
            pending_lead_followups=1,
        )
    )
    assert text == (
        "John recorded 8 project hours across 2 projects on 16 November 2026. "
        "A total of 29 tests were executed: 13 passed and 16 failed. "
        "One failed-test follow-up is pending review."
    )


def test_summary_grammar_and_zero_values() -> None:
    text = daily_summary(
        DailySummaryInput(
            engineer="Asha",
            work_date=date(2026, 1, 5),
            project_minutes=90,
            project_count=1,
            executed=1,
            passed=1,
            failed=0,
            pending_lead_followups=2,
        )
    )
    assert "1.5 project hours across 1 project on 5 January 2026" in text
    assert "A total of 1 test was executed" in text
    assert "Two failed-test follow-ups are pending" in text
    empty = daily_summary(
        DailySummaryInput(
            engineer="",
            work_date=date(2026, 1, 5),
            project_minutes=0,
            project_count=0,
            executed=0,
            passed=0,
            failed=0,
            pending_lead_followups=0,
            on_leave=True,
        )
    )
    assert empty == "The engineer was on leave on 5 January 2026. No tests were executed."
    for forbidden in ("None", "null", "NaN", "undefined", "Infinity"):
        assert forbidden not in text and forbidden not in empty


def test_team_and_project_summaries_are_deterministic() -> None:
    team = TeamSummaryInput(
        date(2026, 11, 16),
        expected=4,
        submitted=3,
        missing=1,
        over_capacity_entries=0,
        over_capacity_engineers=0,
        utilization_pct=None,
    )
    assert team_summary(team) == team_summary(team)
    assert "3 of 4 expected daily entries have been submitted" in team_summary(team)
    assert "One engineer has not recorded an entry." in team_summary(team)
    project = project_summary(ProjectSummaryInput("P1", "amber", None, None, 1, 0, 2))
    assert project == (
        "P1 health is Amber. No progress snapshot has been recorded. There is one open risk, "
        "no active blockers and two overdue actions."
    )


def test_team_summary_with_no_expected_entries():
    from datetime import date
    from decimal import Decimal

    from app.calculations.summaries import TeamSummaryInput, team_summary

    empty = TeamSummaryInput(
        work_date=date(2026, 12, 13),
        expected=0,
        submitted=0,
        missing=0,
        over_capacity_entries=0,
        over_capacity_engineers=0,
        utilization_pct=Decimal(0),
    )
    text = team_summary(empty)
    assert "No daily entries were expected" in text
    assert "No entries are missing" not in text

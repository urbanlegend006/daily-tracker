from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.calculations.capacity import calculate_capacity, ratio_pct
from app.calculations.overdue import is_overdue_at, is_overdue_date
from app.calculations.progress import (
    calculate_planned_progress,
    evaluate_project_health,
    forecast_completion_date,
    weighted_progress,
)
from app.calculations.rates import format_percent, metric_rates
from app.calculations.risk import risk_matrix, risk_score, risk_severity
from app.calculations.summaries import (
    DailySummaryInput,
    ProjectSummaryInput,
    TeamSummaryInput,
    daily_summary,
    format_hours,
    format_long_date,
    number_word,
    plural,
    project_summary,
    team_summary,
)
from app.domain.errors import DomainError
from app.permissions.catalog import (
    PRIVILEGED_ROLE,
    ROLE_GRANTS,
    ROLE_NAMES,
    roles_granting,
)
from app.permissions.policy import Access
from app.schemas.common import parse
from app.schemas.entries import DailyEntryInput, MetricInput, WorkInput, parse_entry
from app.schemas.projects import AssignmentInput, DeliverableInput, ProjectInput
from app.schemas.raid import ActionInput, BlockerInput, DependencyInput, FollowUpInput


def test_capacity_and_ratio_boundaries() -> None:
    assert ratio_pct(0, 0) is None
    assert calculate_capacity(standard_min=0).capacity_utilization_pct is None
    totals = calculate_capacity(standard_min=60, project_min=60)
    assert totals.capacity_utilization_pct == Decimal(100)
    with pytest.raises(ValueError, match="negative"):
        calculate_capacity(standard_min=60, other_min=-1)


def test_rates_and_formatting_boundaries() -> None:
    assert metric_rates({"executed": None, "passed": 0})["pass_rate"] is None
    assert format_percent(Decimal("99.95")) == "100%"
    assert format_percent(None, empty="n/a") == "n/a"
    assert format_percent(Decimal("0.04")) == "0%"


def test_risk_custom_bands_and_invalid_inputs() -> None:
    assert risk_severity(10, low_max=10, medium_max=15, high_max=20) == "low"
    assert risk_severity(21, low_max=10, medium_max=15, high_max=20) == "critical"
    assert len(risk_matrix()) == 5
    with pytest.raises(ValueError):
        risk_score(6, 1)
    with pytest.raises(ValueError):
        risk_severity(0)


def test_progress_boundaries_and_invalid_weights() -> None:
    assert weighted_progress([(100, 10000), (0, 10000)]) == 10000
    assert weighted_progress([(100, 0)]) == 0
    with pytest.raises(ValueError):
        weighted_progress([(-1, 5000), (2, 5000)])
    with pytest.raises(ValueError):
        calculate_planned_progress(
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 1, 2),
            snapshot_date=date(2026, 1, 1),
            baseline_bp=10001,
        )
    assert (
        forecast_completion_date(snapshot_date=date(2026, 1, 1), actual_bp=10001, elapsed_days=10)
        is None
    )
    assert (
        forecast_completion_date(snapshot_date=date(2026, 1, 1), actual_bp=50, elapsed_days=0)
        is None
    )
    clamped = forecast_completion_date(
        snapshot_date=date.max - timedelta(days=5),
        actual_bp=1,
        elapsed_days=10_000,
    )
    assert clamped == date.max


def test_health_not_assessed_and_forecast_rules() -> None:
    base: dict[str, Any] = {
        "project_status": "active",
        "has_snapshot": True,
        "planned_end_date": date(2026, 6, 1),
        "as_of_date": date(2026, 6, 2),
        "planned_bp": 5000,
        "actual_bp": 4000,
        "forecast_date": date(2026, 6, 1),
    }
    assert evaluate_project_health(**{**base, "project_status": "proposed"})[0] == "not_assessed"
    assert evaluate_project_health(**{**base, "planned_end_date": None})[0] == "not_assessed"
    overdue_health, overdue_rules = evaluate_project_health(
        **{**base, "actual_bp": 5000, "forecast_date": None}
    )
    assert overdue_health == "red"
    assert [rule["code"] for rule in overdue_rules] == ["H-R5"]
    amber_health, amber_rules = evaluate_project_health(
        **{
            **base,
            "actual_bp": 5000,
            "as_of_date": date(2026, 5, 1),
            "forecast_date": date(2026, 6, 10),
        }
    )
    assert amber_health == "amber"
    assert [rule["code"] for rule in amber_rules] == ["H-A7"]


def test_summaries_cover_word_boundaries_and_branches() -> None:
    assert number_word(0) == "no"
    assert number_word(10) == "ten"
    assert number_word(11) == "11"
    assert number_word(3, capitalize=True) == "Three"
    assert plural(1, "entry has", "entries have") == "entry has"
    assert plural(2, "risk") == "risks"
    assert format_hours(90) == "1.5"
    assert format_long_date(date(2026, 12, 4)) == "4 December 2026"

    no_hours = daily_summary(
        DailySummaryInput(
            engineer=" Asha ",
            work_date=date(2026, 1, 5),
            project_minutes=0,
            project_count=0,
            executed=0,
            passed=0,
            failed=0,
            pending_lead_followups=0,
        )
    )
    assert no_hours == "Asha recorded no project hours on 5 January 2026. No tests were executed."

    team = team_summary(
        TeamSummaryInput(
            work_date=date(2026, 1, 5),
            expected=1,
            submitted=1,
            missing=0,
            over_capacity_entries=2,
            over_capacity_engineers=2,
            utilization_pct=Decimal("75"),
        )
    )
    assert "No entries are missing." in team
    assert "Two entries are over capacity across two engineers." in team
    assert "75%" in team

    with_plan = project_summary(
        ProjectSummaryInput(
            name="P1",
            health="green",
            approved_pct=Decimal(75),
            planned_pct=Decimal(50),
            open_risks=0,
            active_blockers=1,
            overdue_actions=0,
        )
    )
    assert "Progress is 75% against a plan of 50%." in with_plan
    assert "no open risks" in with_plan


def test_overdue_at_naive_and_future() -> None:
    now = datetime(2026, 1, 2, 12, 0)
    assert is_overdue_at("action", "open", datetime(2026, 1, 1, 12, 0), now)
    assert not is_overdue_at("action", "open", datetime(2026, 1, 3, 12, 0), now)
    assert not is_overdue_at("action", "open", None, now)
    assert not is_overdue_date("action", "open", None, date(2026, 1, 2))


def test_common_parse_blanks_and_errors() -> None:
    parsed = parse(
        ProjectInput,
        {
            "code": " ABC ",
            "name": "Demo",
            "description": "",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-01-02",
        },
    )
    assert parsed.code == "ABC"
    assert parsed.description is None
    with pytest.raises(DomainError) as error:
        parse(ProjectInput, {"name": "Missing code"})
    assert error.value.code == "validation_error"


def test_entry_schema_work_validators_and_errors() -> None:
    work = WorkInput(
        project_id=1,
        activity_type_id=1,
        title="Task",
        phase_id="0",
        dependency_required_by="",
        work_item_progress_pct="",
        workstream="   ",
    )
    assert work.phase_id is None
    assert work.dependency_required_by is None
    assert work.work_item_progress_pct is None
    assert work.workstream is None
    with pytest.raises(ValidationError):
        WorkInput(project_id=1, activity_type_id=1, title="   ")
    with pytest.raises(ValidationError):
        WorkInput(project_id=1, activity_type_id=1, title="Task", unknown="x")
    with pytest.raises(ValidationError):
        MetricInput(testing_category_id=1, executed=1, passed=1, blocked=1)
    with pytest.raises(ValidationError):
        DailyEntryInput(
            work_date=date(2026, 1, 1),
            job_function="Developer",
            standard_capacity_hours=Decimal(8),
        )


def test_daily_entry_hour_values_include_works() -> None:
    entry = DailyEntryInput(
        work_date=date(2026, 1, 1),
        job_function="Automation Engineer",
        standard_capacity_hours=Decimal(8),
        works=[
            {
                "project_id": 1,
                "activity_type_id": 1,
                "title": "Task",
                "hours": "1.5",
            }
        ],
    )
    values = dict(entry.hour_values())
    assert values["standard_capacity_hours"] == Decimal(8)
    assert values["works[0].hours"] == Decimal("1.5")


def test_entry_validation_details_labels_and_paths() -> None:
    with pytest.raises(DomainError) as error:
        parse_entry(
            {
                "work_date": "2026-01-01",
                "job_function": "Automation Engineer",
                "standard_capacity_hours": "8",
                "works": [{"project_id": 1, "activity_type_id": 1, "title": ""}],
            }
        )
    fields = {detail.field for detail in error.value.details}
    assert "works[0].title" in fields
    assert any("Activity title" in detail.message for detail in error.value.details)


def test_project_and_raid_schema_validation_branches() -> None:
    with pytest.raises(ValidationError):
        ProjectInput(
            code="bad code",
            name="Demo",
            start_date=date(2026, 1, 2),
            planned_end_date=date(2026, 1, 1),
        )
    with pytest.raises(ValidationError):
        ProjectInput(
            code="OK",
            name="Demo",
            start_date=date(2026, 1, 2),
            planned_end_date=date(2026, 1, 3),
            actual_end_date=date(2026, 1, 1),
        )
    with pytest.raises(ValidationError):
        AssignmentInput(user_id=1, start_date=date(2026, 1, 2), end_date=date(2026, 1, 1))
    with pytest.raises(ValidationError):
        DeliverableInput(
            name="D",
            planned_date=date(2026, 1, 1),
            status="in_progress",
            acceptance_status="accepted",
        )
    with pytest.raises(ValidationError):
        BlockerInput(
            project_id=1,
            title="B",
            identified_date=date(2026, 1, 2),
            target_resolution_date=date(2026, 1, 1),
        )
    with pytest.raises(ValidationError):
        BlockerInput(
            project_id=1,
            title="B",
            identified_date=date(2026, 1, 1),
            status="resolved",
        )
    with pytest.raises(ValidationError):
        DependencyInput(project_id=1, description="D", required_by_date=date(2026, 1, 1))
    with pytest.raises(ValidationError):
        ActionInput(
            project_id=1,
            description="A",
            owner_id=1,
            assigned_date=date(2026, 1, 2),
            due_date=date(2026, 1, 1),
        )
    with pytest.raises(ValidationError):
        ActionInput(
            project_id=1,
            description="A",
            owner_id=1,
            assigned_date=date(2026, 1, 1),
            due_date=date(2026, 1, 2),
            status="done",
        )
    with pytest.raises(ValidationError):
        FollowUpInput(
            failure_summary="A failure summary",
            failure_category="unknown",
            review_owner_id=1,
            target_review_date=date(2026, 1, 1),
        )
    with pytest.raises(ValidationError):
        FollowUpInput(
            project_id=1,
            failure_summary="A failure summary",
            failure_category="unknown",
            review_owner_id=1,
            target_review_date=date(2026, 1, 1),
            review_status="closed",
        )
    with pytest.raises(ValidationError):
        FollowUpInput(
            project_id=1,
            failure_summary="A failure summary",
            failure_category="unknown",
            review_owner_id=1,
            target_review_date=date(2026, 1, 1),
            reference_link="ftp://example",
        )
    valid = FollowUpInput(
        project_id=1,
        failure_summary="A failure summary",
        failure_category="unknown",
        review_owner_id=1,
        target_review_date=date(2026, 1, 1),
        reference_link="\\\\server\\share",
    )
    assert valid.reference_link is not None


def _access(scopes: dict[str, str], **kwargs: Any) -> Access:
    actor_id = kwargs.pop("actor_id", 7)
    actor = cast(Any, SimpleNamespace(id=actor_id, roles=[]))
    return Access(actor=actor, session=cast(Any, None), scopes=scopes, **kwargs)


def test_access_scope_helpers() -> None:
    access = _access(
        {
            "entry.view": "team",
            "project.view": "project",
            "followup.update": "own",
            "audit.view": "team",
        },
        actor_id=1,
        _team_ids={1},
        _project_ids={2},
    )
    entry = SimpleNamespace(user_id=1, team_id=1, works=[SimpleNamespace(project_id=2, id=1)])
    assert access.can("entry.view")
    assert access.scope("entry.view") == "team"
    assert not access.can("missing")
    assert not access.is_admin
    assert access.can_on_entry("entry.view", cast(Any, entry))
    assert access.can_on_project("project.view", 2)
    assert not access.can_on_project("project.view", 3)
    assert access.can_on_owned("followup.update", 2, {1})
    assert access.can_on_owned("followup.update", 2, {99}) is False

    project_access = _access(
        {"entry.view": "project", "project.view": "project"},
        actor_id=1,
        _project_ids={2},
    )
    other_entry = SimpleNamespace(user_id=2, team_id=2, works=[SimpleNamespace(project_id=2, id=9)])
    assert project_access.can_on_entry("entry.view", cast(Any, other_entry))
    with pytest.raises(HTTPException) as scope_error:
        project_access.require_on_project("project.view", 3)
    assert scope_error.value.detail["code"] == "project_out_of_scope"


def test_access_requires_and_admin_only_errors() -> None:
    access = _access({})
    with pytest.raises(HTTPException) as admin_error:
        access.require("admin.users")
    assert admin_error.value.status_code == 403
    assert admin_error.value.detail["code"] == "admin_required"

    session = SimpleNamespace(scalars=lambda *args, **kwargs: SimpleNamespace(all=lambda: []))
    role_access = Access(
        actor=cast(Any, SimpleNamespace(id=1, roles=[])),
        session=cast(Any, session),
        scopes={},
    )
    with pytest.raises(HTTPException) as role_error:
        role_access.require("entry.review")
    assert role_error.value.detail["code"] == "role_required"


def test_role_catalog_helpers() -> None:
    assert ROLE_NAMES["engineer"] == "Automation Engineer"
    assert PRIVILEGED_ROLE == "admin"
    assert "Automation Lead" in roles_granting("entry.review")
    assert "Automation Engineer" not in roles_granting("entry.review")
    assert "Admin" in roles_granting("entry.review")
    assert set(ROLE_GRANTS["admin"]) == set(ROLE_GRANTS["admin"])


def test_api_response_schemas_serialise_model_attributes() -> None:
    from app.schemas import api

    role = api.RoleOut.model_validate(SimpleNamespace(id=1, code="engineer", name="Engineer"))
    user = api.UserOut.model_validate(
        SimpleNamespace(
            id=2,
            username="john",
            display_name="John",
            job_title=None,
            is_active=True,
            standard_daily_hours_min=480,
            roles=[role],
        )
    )
    page = api.PageOut[api.UserOut](items=[user], page=1, page_size=10, total=1)
    assert user.job_title is None and user.roles[0].code == "engineer"
    assert page.items == [user] and page.total == 1
    assert api.SettingIn(value="4").value == "4"

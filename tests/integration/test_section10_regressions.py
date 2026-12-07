import re
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.domain.errors import DomainError, FieldError
from app.models import FailureFollowUp, Project, ProjectProgressSnapshot, ProjectWorkEntry, User
from app.routes.common import flash_warnings
from app.schemas.common import parse
from app.schemas.entries import MetricInput
from app.schemas.raid import FollowUpInput, RiskInput
from app.services import progress as progress_service
from app.services.admin import UserInput
from app.services.comments_history import humanize_key
from app.services.demo_seed import _backfill_work_phases
from app.utils.formatting import audit_value, number
from app.utils.timeutil import local_today
from tests.conftest import Env


def test_flash_warnings_deduplicates_and_caps_at_five() -> None:
    request = SimpleNamespace(session={})
    flash_warnings(
        request,
        [
            FieldError("same", "Repeated warning", "a"),
            FieldError("same", "Repeated warning", "b"),
            *(FieldError("unique", f"Warning {index}", str(index)) for index in range(7)),
        ],
    )
    messages = [item["message"] for item in request.session["flash"]]
    assert len(messages) == 5
    assert messages.count("Repeated warning") == 1


def test_project_forms_reject_blank_code(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        p1_id = session.execute(select(ProjectWorkEntry.project_id).limit(1)).scalar_one()

    created = env.post("/projects/onboard", {"code": "", "name": "Missing code"})
    assert created.status_code == 422
    assert "Project code is required." in created.text

    rejected = env.post(
        f"/projects/{p1_id}/edit", {"code": "", "name": "Missing code", "version": "1"}
    )
    assert rejected.status_code == 422
    assert "Project code is required." in rejected.text


def test_progress_keeps_selected_project_with_mismatched_filters(env: Env) -> None:
    with env.sessions() as session:
        p1_id = session.execute(select(ProjectWorkEntry.project_id).limit(1)).scalar_one()
    env.login("manager")
    page = env.client.get(
        "/projects/progress",
        params={"project_id": str(p1_id), "health": "red", "status": "archived"},
    )
    assert page.status_code == 200
    assert f'<option value="{p1_id}" selected>' in page.text
    assert "remains visible because it is selected" in page.text


def test_profile_mobile_round_trip(env: Env) -> None:
    env.login("john")
    page = env.client.get("/account/profile")
    assert page.status_code == 200
    assert "john.sample@pfizer.com" in page.text
    assert env.post("/account/profile", {"mobile": "+1 555 010 1234"}).status_code == 303
    with env.sessions() as session:
        mobile = session.scalar(select(User.mobile).where(User.username == "john"))
    assert mobile == "+1 555 010 1234"
    invalid = env.post("/account/profile", {"mobile": "not a phone!"})
    assert invalid.status_code == 422
    assert "valid mobile number" in invalid.text
    expired = env.client.post("/account/profile", data={"mobile": "+1 555 010 1234"})
    assert expired.status_code == 403
    assert "page expired" in expired.text.lower()


def test_admin_user_edit_page_loads(env: Env) -> None:
    with env.sessions() as session:
        john_id = session.scalar(select(User.id).where(User.username == "john"))
    env.login("admin1")
    page = env.client.get(f"/admin/users/{john_id}")
    assert page.status_code == 200
    assert "Profile" in page.text


def test_daily_snapshots_backfill_recent_days(env: Env) -> None:
    with env.sessions() as session:
        project_id = session.scalars(select(ProjectWorkEntry.project_id).limit(1)).one()
        current = session.get(Project, project_id)
        actor = session.scalar(select(User).where(User.username == "admin1"))
        created = progress_service.ensure_daily_snapshots(session, None, actor, current, days=5)
        session.commit()
        assert created >= 1
        dates = set(
            session.scalars(
                select(ProjectProgressSnapshot.snapshot_date).where(
                    ProjectProgressSnapshot.project_id == current.id
                )
            ).all()
        )
        assert len(dates) >= 2


def test_daily_snapshots_skip_project_not_started(env: Env) -> None:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        actor = session.scalar(select(User).where(User.username == "admin1"))
        project.start_date = local_today() + timedelta(days=1)
        assert progress_service.ensure_daily_snapshots(session, None, actor, project) == 0
        session.rollback()


def test_manual_snapshot_replaces_same_day(env: Env) -> None:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        actor = session.scalar(select(User).where(User.username == "admin1"))
        day = local_today() - timedelta(days=1)
        progress_service.create_snapshot(session, None, actor, project, snapshot_date=day)
        progress_service.create_snapshot(session, None, actor, project, snapshot_date=day)
        session.commit()
        count = len(
            session.scalars(
                select(ProjectProgressSnapshot).where(
                    ProjectProgressSnapshot.project_id == project.id,
                    ProjectProgressSnapshot.snapshot_date == day,
                )
            ).all()
        )
        assert count == 1


def test_backfill_work_phases_sets_missing_phase(env: Env) -> None:
    with env.sessions() as session:
        work = session.scalars(
            select(ProjectWorkEntry).where(ProjectWorkEntry.phase_id.is_not(None)).limit(1)
        ).one()
        original = work.phase_id
        work.phase_id = None
        session.commit()
        _backfill_work_phases(session)
        session.commit()
        session.refresh(work)
        assert work.phase_id is not None
        assert re.fullmatch(r"\d+", str(work.phase_id))
        assert original is not None


def test_reports_invalid_range_keeps_export_permission(env: Env) -> None:
    env.login("admin1")
    response = env.client.get("/reports?start_date=2030-01-01&end_date=2020-01-01")
    assert response.status_code == 200
    assert "cannot export CSV files" not in response.text
    assert "Fix the filters" in response.text
    assert "start date must be on or before the end" in response.text


def test_team_dashboard_uses_readable_dashes(env: Env) -> None:
    env.login("manager")
    response = env.client.get("/")
    assert response.status_code == 200
    assert "â€" not in response.text
    assert "Showing " in response.text and "—" in response.text


def test_followup_affected_tests_defaults_blank_and_is_capped(env: Env) -> None:
    env.login("manager")
    page = env.client.get("/followups/new")
    assert page.status_code == 200
    assert 'id="f-affected_tests"' in page.text
    assert 'value="1"' not in page.text.split('id="f-affected_tests"', 1)[1].split(">", 1)[0]
    capped = env.post(
        "/followups",
        {
            "project_id": "1",
            "failure_summary": "Capped follow-up",
            "priority": "high",
            "review_owner_id": "1",
            "target_review_date": local_today().isoformat(),
            "failure_category": "unknown",
            "affected_tests": "100001",
        },
    )
    assert capped.status_code == 422
    assert "Affected tests" in capped.text


def test_risk_rejects_target_before_identified() -> None:
    with pytest.raises(ValidationError):
        RiskInput(
            project_id=1,
            title="Bad dates",
            probability=3,
            impact=3,
            identified_date=date(2026, 12, 7),
            target_date=date(2026, 1, 1),
        )


def test_admin_user_hours_require_positive_capacity() -> None:
    with pytest.raises(ValidationError):
        UserInput(
            display_name="Zero Hours",
            email="zero.hours@pfizer.com",
            role_code="engineer",
            standard_daily_hours=0,
        )


def test_lookup_and_user_validation_messages_are_friendly(env: Env) -> None:
    env.login("admin1")
    lookup = env.post("/admin/lookups/activity-types", {"code": "", "label": ""})
    assert lookup.status_code == 422
    assert "Code is required." in lookup.text
    assert "Input should be a valid string" not in lookup.text
    user = env.post(
        "/admin/users",
        {
            "display_name": "   ",
            "email": "spaces.person@pfizer.com",
            "role_code": "engineer",
        },
    )
    assert user.status_code == 422
    assert "Full name is required." in user.text
    assert "String should have at least 1 character" not in user.text
    zero_hours = env.post(
        "/admin/users",
        {
            "display_name": "Zero Hours",
            "email": "zero.hours@pfizer.com",
            "role_code": "engineer",
            "standard_daily_hours": "0",
        },
    )
    assert zero_hours.status_code == 422
    assert "Standard daily hours must be at least 0.5." in zero_hours.text


def test_malformed_path_ids_use_friendly_message(env: Env) -> None:
    env.login("admin1")
    response = env.client.get("/projects/abc")
    assert response.status_code == 422
    assert "This address is not valid." in response.text
    assert "Input should be a valid integer" not in response.text


def test_audit_values_are_human_readable() -> None:
    assert humanize_key("action_owner_id") == "Action owner"
    assert audit_value(4, "owner_id", {4: "Demo Engineer 1"}, {}) == "Demo Engineer 1"
    assert audit_value(1, "project_id", {}, {1: "LIMS-MOD"}) == "LIMS-MOD"
    assert audit_value("schedule", "category") == "Schedule"
    assert audit_value(True, "is_active") == "Yes"
    assert number(1_000_000) == "1,000,000"
    assert number(True) == "True"
    assert number("12") == "12"


def test_team_leave_pluralisation(env: Env) -> None:
    env.login("manager")
    response = env.client.get("/leaves/team?view=month")
    assert response.status_code == 200
    assert "person-day(s)" not in response.text
    assert "person-days" in response.text or "person-day" in response.text


def test_test_metric_counts_are_capped() -> None:
    with pytest.raises(ValidationError):
        MetricInput(testing_category_id=1, planned=1_000_001)


def test_login_copy_no_longer_claims_offline_ready(env: Env) -> None:
    response = env.client.get("/login")
    assert response.status_code == 200
    assert "Offline-ready" not in response.text


def test_entry_submission_error_keeps_new_entry_url(env: Env) -> None:
    env.login("engineer2")
    response = env.post(
        "/entries/new", {"work_date": (local_today() + timedelta(days=10)).isoformat()}
    )
    assert response.status_code in {409, 422}
    assert response.url.path == "/entries/new"


def test_risk_rejects_closed_date_before_identified() -> None:
    with pytest.raises(ValidationError):
        RiskInput(
            project_id=1,
            title="Bad close",
            probability=3,
            impact=3,
            identified_date=date(2026, 12, 7),
            status="closed",
            closed_date=date(2026, 1, 1),
        )


def test_audit_value_handles_non_numeric_and_non_date_values() -> None:
    assert audit_value("abc", "project_id", {}, {1: "Project"}) == "abc"
    assert audit_value("abc", "owner_id", {4: "Owner"}, {}) == "abc"
    assert audit_value("not-a-date", "created_date") == "not-a-date"
    assert audit_value("not-a-time", "created_at") == "not-a-time"


def test_followup_invalid_category_has_a_readable_message() -> None:
    with pytest.raises(DomainError) as error:
        parse(
            FollowUpInput,
            {"failure_summary": "Long enough summary", "failure_category": "bogus"},
        )
    assert "Choose a valid category." in " ".join(item.message for item in error.value.details)


def test_followup_update_accepts_blank_affected_tests(env: Env) -> None:
    env.login("manager")
    with env.sessions() as session:
        followup = session.scalars(select(FailureFollowUp).limit(1)).one()
        values = {
            "project_id": str(followup.project_id or ""),
            "failure_summary": followup.failure_summary,
            "priority": followup.priority,
            "review_owner_id": str(followup.review_owner_id or ""),
            "target_review_date": followup.target_review_date.isoformat(),
            "failure_category": followup.failure_category,
            "affected_tests": "",
        }
    response = env.post(f"/followups/{followup.id}", values)
    assert response.status_code == 303

import json
from datetime import date, timedelta

from sqlalchemy import func, select

from app.audit_store import AuditEvent
from app.domain.choices import DEFAULT_PHASES
from app.models import (
    ActionItem,
    FailureFollowUp,
    Project,
    ProjectAssignment,
    ProjectHealthHistory,
    ProjectPhase,
    ProjectProgressSnapshot,
    Risk,
)
from app.utils.timeutil import local_today
from tests.conftest import Env

ONBOARD = {
    "code": "NEW1",
    "name": "New Project",
    "start_date": "2026-10-01",
    "planned_end_date": "2027-03-31",
    "status": "active",
    "priority": "high",
    "reporting_frequency": "weekly",
}


def _project(env: Env, code: str) -> Project:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == code))
    assert project is not None
    return project


def test_onboarding_creates_locked_phases_and_history(env: Env) -> None:
    admin = env.login("admin1")
    response = env.post(
        "/projects/onboard",
        {
            **ONBOARD,
            "project_manager_id": admin,
            "validation_lead_id": admin,
            "current_phase": "Ignored legacy phase",
            "planned_effort_hours": "1000",
            "planned_test_cases": "100",
            "planned_automation_candidates": "40",
        },
    )
    assert response.status_code == 303, response.text
    project = _project(env, "NEW1")
    assert project.created_by_id == admin
    assert project.project_manager_id is None and project.validation_lead_id is None
    assert project.current_phase is None
    assert project.planned_effort_min == 0 and project.planned_test_cases == 0
    with env.sessions() as session:
        phases = session.scalars(
            select(ProjectPhase)
            .where(ProjectPhase.project_id == project.id)
            .order_by(ProjectPhase.sequence)
        ).all()
        assert [phase.name for phase in phases] == list(DEFAULT_PHASES)
    with env.audit.session() as audit:
        assert (
            audit.scalar(
                select(AuditEvent.id).where(
                    AuditEvent.entity_type == "project", AuditEvent.action == "create"
                )
            )
            is not None
        )
    duplicate = env.post("/projects/onboard", ONBOARD)
    assert duplicate.status_code == 409 and "already uses this code" in duplicate.text
    bad_dates = env.post(
        "/projects/onboard",
        {**ONBOARD, "code": "BAD", "planned_end_date": "2026-01-01"},
    )
    assert bad_dates.status_code == 422 and "Planned end date" in bad_dates.text
    # Lead enforcement was removed: the actor's project.onboard permission is sufficient.
    not_mine = env.post("/projects/onboard", {**ONBOARD, "code": "X2"})
    assert not_mine.status_code == 303


def test_assignments_validate_overlap_and_allocation(env: Env) -> None:
    p1 = _project(env, "P1")
    env.login("validation-lead")
    john = env.user_id("john")
    overlap = env.post(
        f"/projects/{p1.id}/assignments",
        {
            "user_id": john,
            "start_date": "2026-06-01",
            "allocation_pct": "10",
            "is_active": "on",
            "project_role": "engineer",
        },
    )
    assert overlap.status_code == 422 and "overlapping assignment" in overlap.text
    with env.sessions() as session:
        p3 = Project(
            code="P3",
            name="P3",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="active",
            validation_lead_id=None,
            engineering_lead_id=env.user_id("validation-lead"),
        )
        session.add(p3)
        session.commit()
        p3_id = p3.id
    over = env.post(
        f"/projects/{p3_id}/assignments",
        {
            "user_id": john,
            "start_date": "2026-06-01",
            "allocation_pct": "50",
            "is_active": "on",
            "project_role": "engineer",
        },
    )
    assert over.status_code == 303
    assert "more than 100%" in env.client.get(over.headers["location"]).text
    with env.sessions() as session:
        assert (
            session.scalar(
                select(func.count(ProjectAssignment.id)).where(
                    ProjectAssignment.project_id == p3_id
                )
            )
            == 1
        )


def test_milestones_removed_and_deliverables_optional(env: Env) -> None:
    p1 = _project(env, "P1")
    env.login("validation-lead")
    removed = env.post(
        f"/projects/{p1.id}/milestones",
        {
            "name": "Extra",
            "planned_completion_date": "2026-12-15",
            "weight_pct": "10",
            "status": "not_started",
            "priority": "medium",
        },
    )
    assert removed.status_code == 404
    method = env.post(
        f"/projects/{p1.id}/progress-config",
        {
            "method": "milestone_weighted",
            **{
                f"weight_{k}": v
                for k, v in {
                    "requirements_planning": 10,
                    "test_design": 20,
                    "environment_readiness": 10,
                    "test_execution": 30,
                    "automation": 15,
                    "defect_closure": 10,
                    "final_signoff": 5,
                }.items()
            },
        },
    )
    assert method.status_code == 422 and "weighted dimensions" in method.text
    bad_weights = env.post(
        f"/projects/{p1.id}/progress-config",
        {"method": "weighted_dimensions", "weight_test_design": "50"},
    )
    assert bad_weights.status_code == 422
    deliverable = env.post(
        f"/projects/{p1.id}/deliverables",
        {
            "name": "Test report",
            "planned_date": "2026-12-20",
            "status": "in_progress",
            "acceptance_status": "accepted",
        },
    )
    assert deliverable.status_code == 422 and "Only delivered" in deliverable.text
    optional = env.client.get(f"/projects/{p1.id}?tab=plan")
    assert optional.status_code == 200
    assert "Deliverables (optional)" in optional.text
    assert "Milestones" not in optional.text


def test_snapshot_health_history_and_overrides(env: Env) -> None:
    p2 = _project(env, "P2")
    env.login("validation-lead")
    today = local_today().isoformat()
    response = env.post(
        f"/projects/{p2.id}/snapshots",
        {
            "snapshot_date": today,
            "manual_requirements_planning": "100",
            "manual_environment_readiness": "100",
            "accomplishments": "UI and API",
        },
    )
    assert response.status_code == 303, response.text
    with env.sessions() as session:
        snapshot = session.scalar(
            select(ProjectProgressSnapshot).where(ProjectProgressSnapshot.project_id == p2.id)
        )
        assert snapshot is not None
        assert snapshot.test_execution_bp == 10000  # 25 executed of 25 planned
        assert snapshot.actual_effort_min == 240 and snapshot.calculated_bp is not None
        history = session.scalar(
            select(ProjectHealthHistory).where(ProjectHealthHistory.project_id == p2.id)
        )
        assert history is not None and history.trigger_source == "snapshot"
        assert "H-A5" in [
            rule["code"] for rule in json.loads(history.triggered_rules)
        ] or history.calculated_health in {"green", "amber", "red"}
    assert env.post(f"/projects/{p2.id}/health/recalculate", {}).status_code == 303
    forbidden = env.post(
        f"/projects/{p2.id}/health-override",
        {"health": "green", "reason": "Lead says fine"},
    )
    assert forbidden.status_code == 403 and "Only the Admin" in forbidden.text

    env.login("admin1")
    short = env.post(
        f"/projects/{p2.id}/progress-override",
        {"value": "60", "reason": "short"},
    )
    assert short.status_code == 422 and "at least 10 characters" in short.text
    ok = env.post(
        f"/projects/{p2.id}/progress-override",
        {"value": "60", "reason": "Steering committee approved value"},
    )
    assert ok.status_code == 303
    health = env.post(
        f"/projects/{p2.id}/health-override",
        {"health": "amber", "reason": "Vendor delay expected"},
    )
    assert health.status_code == 303
    assert _project(env, "P2").current_health == "amber"
    assert env.post(f"/projects/{p2.id}/health/recalculate", {}).status_code == 303
    assert _project(env, "P2").current_health == "amber"
    with env.sessions() as session:
        latest = session.scalars(
            select(ProjectProgressSnapshot)
            .where(ProjectProgressSnapshot.project_id == p2.id)
            .order_by(ProjectProgressSnapshot.id.desc())
        ).first()
        assert latest is not None and latest.is_override and latest.approved_bp == 6000
        assert latest.override_review_date is None
        assert latest.calculated_bp is not None
        latest_health = session.scalars(
            select(ProjectHealthHistory)
            .where(ProjectHealthHistory.project_id == p2.id)
            .order_by(ProjectHealthHistory.id.desc())
        ).first()
        assert latest_health is not None and latest_health.effective_health == "amber"
        assert latest_health.override_expires_on is None
    with env.audit.session() as audit:
        overrides = audit.scalars(select(AuditEvent).where(AuditEvent.action == "override")).all()
        assert len(overrides) == 2 and all(o.actor_name == "Administrator 1" for o in overrides)


def test_project_status_and_archive(env: Env) -> None:
    p1 = _project(env, "P1")
    env.login("validation-lead")
    assert (
        env.post(
            f"/projects/{p1.id}/on-hold",
            {"on_hold": "1", "reason": "Waiting on external vendors"},
        ).status_code
        == 303
    )
    assert _project(env, "P1").on_hold is True
    assert env.post(f"/projects/{p1.id}/archive", {"archived": "yes"}).status_code == 403
    env.login("admin1")
    assert env.post(f"/projects/{p1.id}/archive", {"archived": "yes"}).status_code == 303
    archived = _project(env, "P1")
    assert archived.archived_at is not None and archived.status == "archived"
    assert env.post(f"/projects/{p1.id}/archive", {"archived": "no"}).status_code == 303
    assert _project(env, "P1").status == "active"


def test_risks_actions_and_overdue(env: Env) -> None:
    p1 = _project(env, "P1")
    env.login("validation-lead")
    today = local_today()
    high = env.post(
        "/raid/risks",
        {
            "project_id": p1.id,
            "title": "Env unstable",
            "probability": "4",
            "impact": "4",
            "identified_date": today.isoformat(),
            "status": "open",
        },
    )
    assert high.status_code == 422 and "need an owner and a target date" in high.text
    lead = env.user_id("validation-lead")
    created = env.post(
        "/raid/risks",
        {
            "project_id": p1.id,
            "title": "Env unstable",
            "probability": "4",
            "impact": "4",
            "owner_id": lead,
            "target_date": today.isoformat(),
            "identified_date": today.isoformat(),
            "status": "open",
        },
    )
    assert created.status_code == 303
    with env.sessions() as session:
        risk = session.scalar(select(Risk))
        assert risk is not None and (risk.risk_score, risk.severity) == (16, "critical")
    action = env.post(
        "/raid/actions",
        {
            "project_id": p1.id,
            "description": "Stabilise env",
            "owner_id": lead,
            "link": f"risk:{risk.id}",
            "assigned_date": (today - timedelta(days=5)).isoformat(),
            "due_date": (today - timedelta(days=1)).isoformat(),
            "priority": "critical",
            "status": "open",
        },
    )
    assert action.status_code == 303
    listing = env.client.get("/raid?tab=actions&overdue=yes")
    assert "Overdue" in listing.text and "Stabilise env" in listing.text
    with env.sessions() as session:
        item = session.scalar(select(ActionItem))
        assert item is not None and item.risk_id == risk.id
    matrix = env.client.get("/raid?tab=risks")
    assert "C · 1" in matrix.text
    env.post(f"/projects/{p1.id}/health/recalculate", {})
    assert _project(env, "P1").current_health in {"red", "not_assessed"}


def test_engineers_edit_only_their_own_raid_items(env: Env) -> None:
    p1 = _project(env, "P1")
    env.login("john")
    today = local_today().isoformat()
    created = env.post(
        "/raid/blockers",
        {
            "project_id": p1.id,
            "title": "No test data",
            "severity": "medium",
            "identified_date": today,
            "status": "open",
        },
    )
    assert created.status_code == 303
    item_url = created.headers["location"]
    assert "Save blocker" in env.client.get(item_url).text
    env.login("engineer2")
    other = env.client.get(item_url)
    assert other.status_code == 200 and "Save blocker" not in other.text
    env.login("validation-lead")
    assert "Save blocker" in env.client.get(item_url).text


def test_followups_from_failed_metrics(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None
        metric_id, work_id = followup.metric_id, followup.work_entry_id
    form = {
        "work_entry_id": work_id,
        "metric_id": metric_id,
        "failure_summary": "Second failure on the same suite",
        "affected_tests": "2",
        "failure_category": "script_failure",
        "review_owner_id": env.user_id("validation-lead"),
        "target_review_date": "2026-11-17",
        "target_review_time": "22:00",
        "review_status": "review",
        "priority": "medium",
    }
    too_many = env.post("/followups", form)
    assert too_many.status_code == 422 and "cannot exceed the 1 failed" in too_many.text
    form["affected_tests"] = "1"
    closing = env.post("/followups", {**form, "review_status": "closed", "resolution": "Fixed"})
    assert closing.status_code == 403 and "Automation Lead" in closing.text
    created = env.post("/followups", form)
    assert created.status_code == 303
    with env.sessions() as session:
        new = session.scalars(select(FailureFollowUp).order_by(FailureFollowUp.id.desc())).first()
        assert new is not None and new.due_at.hour == 16 and new.due_at.minute == 30
    listing = env.client.get("/followups?overdue=yes")
    assert "Overdue" in listing.text
    env.login("validation-lead")
    url = created.headers["location"]
    missing = env.post(url, {**form, "review_status": "closed", "version": "1"})
    assert missing.status_code == 422 and "Record the resolution" in missing.text
    resolved = env.post(
        url, {**form, "review_status": "closed", "resolution": "Script fixed", "version": "1"}
    )
    assert resolved.status_code == 303
    with env.sessions() as session:
        done = session.get(FailureFollowUp, int(url.rsplit("/", 1)[1]))
        assert done is not None and done.completed_at is not None


def test_standard_phases_are_read_only(env: Env) -> None:
    p1 = _project(env, "P1")
    with env.sessions() as session:
        phases = session.scalars(
            select(ProjectPhase)
            .where(ProjectPhase.project_id == p1.id)
            .order_by(ProjectPhase.sequence)
        ).all()
        assert [phase.name for phase in phases] == list(DEFAULT_PHASES)
        phase_id = phases[0].id
    env.login("validation-lead")
    create = env.post(
        f"/projects/{p1.id}/phases",
        {"name": "Injected", "sequence": "9", "status": "not_started", "progress_pct": "0"},
    )
    assert create.status_code in {404, 405}
    update = env.post(
        f"/projects/{p1.id}/phases/{phase_id}",
        {"name": "Renamed", "sequence": "1", "status": "completed", "progress_pct": "100"},
    )
    assert update.status_code in {404, 405}
    with env.sessions() as session:
        assert session.get(ProjectPhase, phase_id).name == DEFAULT_PHASES[0]

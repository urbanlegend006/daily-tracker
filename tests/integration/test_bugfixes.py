import csv
import io
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select

from app import audit_store
from app.audit_store import AuditStore
from app.models import (
    ActivityType,
    AuditEvent,
    DailyEntry,
    EntityComment,
    FailureFollowUp,
    Notification,
    Project,
    ProjectAssignment,
    ProjectMilestone,
    ProjectPhase,
    Risk,
)
from tests.conftest import Env


def test_list_history_reads_from_operational_session(env: Env, tmp_path: Path) -> None:
    from app.services.comments_history import list_history

    other_store = AuditStore(tmp_path / "other-audit.db")
    previous = audit_store.set_store(other_store)
    try:
        with env.sessions() as session:
            project = session.scalar(select(Project).where(Project.code == "P1"))
            assert project is not None
            session.add(
                AuditEvent(
                    actor_name="Tester",
                    actor_role="Admin",
                    entity_type="project",
                    entity_id=project.id,
                    action="update",
                    correlation_id="test-corr",
                    new_values={"status": "active"},
                )
            )
            session.commit()
            rows = list_history(session, "project", project.id)
        assert any(row["action"] == "update" for row in rows)
    finally:
        audit_store.set_store(previous)
        other_store.dispose()


def test_standalone_followup_visible_in_ui_api_and_csv(env: Env) -> None:
    lead_id = env.login("validation-lead")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project_id = project.id

    target_day = (date.today() + timedelta(days=1)).isoformat()
    ui_res = env.post(
        "/followups",
        {
            "project_id": str(project_id),
            "failure_summary": "Standalone UI follow-up bugfix check",
            "affected_tests": "2",
            "failure_category": "environment",
            "root_cause_status": "under_investigation",
            "review_status": "open",
            "review_owner_id": str(lead_id),
            "target_review_date": target_day,
            "priority": "high",
        },
    )
    assert ui_res.status_code == 303

    headers = {"x-csrf-token": env.token()}
    api_res = env.client.post(
        "/api/v1/follow-ups",
        json={
            "project_id": project_id,
            "failure_summary": "Standalone API follow-up bugfix check",
            "affected_tests": 1,
            "failure_category": "script_failure",
            "root_cause_status": "not_started",
            "review_status": "open",
            "review_owner_id": lead_id,
            "target_review_date": target_day,
            "priority": "medium",
        },
        headers=headers,
    )
    assert api_res.status_code == 201, api_res.text

    listing = env.client.get("/followups")
    assert listing.status_code == 200
    assert "Standalone UI follow-up bugfix check" in listing.text
    assert "Standalone API follow-up bugfix check" in listing.text

    api_listing = env.client.get("/api/v1/follow-ups").json()
    summaries = {item["failure_summary"] for item in api_listing["items"]}
    assert {
        "Standalone UI follow-up bugfix check",
        "Standalone API follow-up bugfix check",
    } <= summaries

    export_res = env.client.get(
        f"/reports/export/failure-follow-ups.csv?start_date=2026-01-01&end_date={target_day}"
    )
    assert export_res.status_code == 200
    rows = list(csv.DictReader(io.StringIO(export_res.text.lstrip("\ufeff"))))
    csv_summaries = {row["failure_summary"] for row in rows}
    assert {
        "Standalone UI follow-up bugfix check",
        "Standalone API follow-up bugfix check",
    } <= csv_summaries


def test_api_entry_update_and_user_scoping(env: Env) -> None:
    john_id = env.login("john")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        activity = session.scalar(select(ActivityType).where(ActivityType.is_active.is_(True)))
        assert project is not None and activity is not None
        project_id, activity_id = project.id, activity.id

    headers = {"x-csrf-token": env.token()}
    entry_body = {
        "work_date": "2026-11-20",
        "job_function": "Engineer",
        "standard_capacity_hours": "8",
        "works": [
            {
                "project_id": project_id,
                "activity_type_id": activity_id,
                "title": "Draft API task",
                "hours": "8",
            }
        ],
    }
    created = env.client.post("/api/v1/daily-entries", json=entry_body, headers=headers)
    assert created.status_code == 201, created.text
    entry_id = created.json()["id"]

    env.login("engineer2")
    eng_headers = {"x-csrf-token": env.token()}
    users_page = env.client.get("/api/v1/users").json()
    assert [u["username"] for u in users_page["items"]] == ["engineer2"]
    assert env.client.get(f"/api/v1/users/{john_id}").status_code == 403
    assert env.client.get("/api/v1/users/999999").status_code == 404
    assert (
        env.client.put(
            f"/api/v1/daily-entries/{entry_id}", json=entry_body, headers=eng_headers
        ).status_code
        == 403
    )

    env.login("admin1")
    admin_headers = {"x-csrf-token": env.token()}
    assert env.client.get(f"/api/v1/users/{john_id}").status_code == 200
    updated_body = {
        **entry_body,
        "general_notes": "Updated by admin non-owner",
    }
    updated = env.client.put(
        f"/api/v1/daily-entries/{entry_id}", json=updated_body, headers=admin_headers
    )
    assert updated.status_code == 200, updated.text


def test_comment_target_auth_and_entry_copy_idor(env: Env) -> None:
    john_id = env.login("john")
    with env.sessions() as session:
        john_entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john_id))
        assert john_entry is not None
        john_entry_id = john_entry.id
        unassigned = Project(
            code="PUN",
            name="Unassigned Secret Project",
            status="active",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
        )
        session.add(unassigned)
        session.commit()
        unassigned_id = unassigned.id

    env.login("engineer2")
    assert env.post("/comments/project/999999", {"body": "Hello"}).status_code == 404
    assert env.post(f"/comments/project/{unassigned_id}", {"body": "Leak"}).status_code == 403
    assert env.post("/entries/copy", {"source_id": "invalid"}).status_code == 404
    assert env.post("/entries/copy", {"source_id": str(john_entry_id)}).status_code == 403

    env.login("admin1")
    with env.sessions() as session:
        p1 = session.scalar(select(Project).where(Project.code == "P1"))
        assert p1 is not None
        fu = FailureFollowUp(
            project_id=p1.id,
            failure_summary="Check follow-up update scope",
            affected_tests=1,
            failure_category="environment",
            root_cause_status="not_started",
            review_status="open",
            review_owner_id=john_id,
            target_review_date=date.today() + timedelta(days=1),
            due_at=john_entry.created_at,
            created_by_id=john_id,
        )
        session.add(fu)
        session.commit()
        fu_id = fu.id

    env.login("engineer2")
    headers = {"x-csrf-token": env.token()}
    res = env.client.put(
        f"/api/v1/follow-ups/{fu_id}",
        json={"project_id": unassigned_id, "failure_summary": "Hijack"},
        headers=headers,
    )
    assert res.status_code == 403


def test_invalid_page_params_capacity_nan_and_milestone_mismatch(env: Env) -> None:
    env.login("admin1")
    for url in (
        "/entries?page=abc",
        "/followups?page=bad",
        "/projects?page=xyz",
        "/raid?page=nope",
        "/audit?page=oops",
    ):
        assert env.client.get(url).status_code == 200, url

    john_id = env.user_id("john")
    for bad in ("nan", "inf", "-inf"):
        res = env.post(f"/capacity/{john_id}", {"standard_daily_hours": bad})
        assert res.status_code == 422

    with env.sessions() as session:
        p1 = session.scalar(select(Project).where(Project.code == "P1"))
        p2 = session.scalar(select(Project).where(Project.code == "P2"))
        activity = session.scalar(select(ActivityType).where(ActivityType.is_active.is_(True)))
        assert p1 is not None and p2 is not None and activity is not None
        milestone = ProjectMilestone(
            project_id=p2.id,
            name="P2 Only Milestone",
            planned_completion_date=date.today() + timedelta(days=7),
        )
        session.add(milestone)
        session.commit()
        p1_id, activity_id, milestone_id = p1.id, activity.id, milestone.id

    env.login("john")
    headers = {"x-csrf-token": env.token()}
    bad_entry = env.client.post(
        "/api/v1/daily-entries",
        json={
            "work_date": "2026-11-21",
            "job_function": "Engineer",
            "standard_capacity_hours": "8",
            "works": [
                {
                    "project_id": p1_id,
                    "milestone_id": milestone_id,
                    "activity_type_id": activity_id,
                    "title": "Cross-project milestone",
                    "hours": "8",
                }
            ],
        },
        headers=headers,
    )
    assert bad_entry.status_code == 422
    assert "milestone_mismatch" in bad_entry.text


def test_data_leakage_hardening(env: Env) -> None:
    assert env.client.get("/api/openapi.json").status_code == 401

    john_id = env.login("john")
    with env.sessions() as session:
        john_entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john_id))
        assert john_entry is not None
        john_entry_id = john_entry.id
        secret_proj = Project(
            code="SEC",
            name="Restricted Project",
            status="active",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
        )
        session.add(secret_proj)
        session.flush()
        session.add(ProjectPhase(project_id=secret_proj.id, name="Secret Phase Secret", sequence=1))
        session.add(
            ProjectMilestone(
                project_id=secret_proj.id,
                name="Secret Milestone Secret",
                planned_completion_date=date(2026, 6, 1),
            )
        )
        session.add(
            Risk(
                project_id=secret_proj.id,
                title="Confidential Project Risk",
                category="technical",
                probability=3,
                impact=3,
                risk_score=9,
                severity="medium",
                status="open",
                identified_date=date(2026, 1, 2),
                owner_id=john_id,
                created_by_id=john_id,
            )
        )
        eng2_id = env.user_id("engineer2")
        session.add(
            ProjectAssignment(
                project_id=secret_proj.id,
                user_id=eng2_id,
                project_role="engineer",
                start_date=date(2026, 1, 1),
                is_active=True,
            )
        )
        session.commit()
        secret_pid = secret_proj.id

    env.login("engineer2")
    parent_res = env.post(
        f"/comments/project/{secret_pid}",
        {"body": "Initial thread comment", "next": f"/projects/{secret_pid}"},
    )
    assert parent_res.status_code == 303

    with env.sessions() as session:
        assignment = session.scalar(
            select(ProjectAssignment).where(
                ProjectAssignment.project_id == secret_pid,
                ProjectAssignment.user_id == eng2_id,
            )
        )
        assert assignment is not None
        assignment.is_active = False
        parent_comment = session.scalar(
            select(EntityComment).where(
                EntityComment.entity_type == "project",
                EntityComment.entity_id == secret_pid,
            )
        )
        assert parent_comment is not None
        parent_id = parent_comment.id
        session.commit()

    env.login("admin1")
    assert env.client.get("/api/openapi.json").status_code == 200
    assert env.client.get("/api/v1/roles").status_code == 200
    reply_res = env.post(
        f"/comments/project/{secret_pid}",
        {
            "body": "Private reply after unassignment",
            "parent_id": str(parent_id),
            "next": f"/projects/{secret_pid}",
        },
    )
    assert reply_res.status_code == 303

    with env.sessions() as session:
        leaked = session.scalar(
            select(Notification).where(
                Notification.recipient_user_id == eng2_id,
                Notification.summary.contains("Private reply after unassignment"),
            )
        )
        assert leaked is None

    env.login("engineer2")
    assert env.client.get("/api/v1/roles").status_code == 403
    assert env.client.get(f"/raid/partials/action-links?project_id={secret_pid}").status_code == 403
    entry_form = env.client.get("/entries/new")
    assert entry_form.status_code == 200
    assert "Secret Phase Secret" not in entry_form.text
    assert "Secret Milestone Secret" not in entry_form.text
    totals_probe = env.post("/entries/partials/totals", {"entry_id": str(john_entry_id)})
    assert totals_probe.status_code == 403
    peer_history = env.client.get(f"/entries/{john_entry_id}?tab=history")
    assert peer_history.status_code == 200
    assert "No history recorded yet." in peer_history.text or "Daily Entry" in peer_history.text

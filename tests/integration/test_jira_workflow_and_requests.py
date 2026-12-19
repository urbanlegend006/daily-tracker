from datetime import date, timedelta

from sqlalchemy import select

from app.models import (
    DailyEntry,
    EntityComment,
    FailureFollowUp,
    PasswordResetRequest,
    Project,
    ProjectProgressSnapshot,
    Role,
    RoleRequest,
    User,
)
from tests.conftest import Env


def test_manager_requests_role_and_admin_approves(env: Env) -> None:
    env.login("manager")
    page = env.client.get("/roles/request")
    assert page.status_code == 200

    submitted = env.post(
        "/roles/request",
        {
            "name": "QA Auditor",
            "code": "qa_auditor",
            "description": "Read-only quality auditor",
            "scope_project.view": "all",
            "scope_audit.view": "team",
        },
    )
    assert submitted.status_code == 303

    with env.sessions() as session:
        req = session.scalar(select(RoleRequest).where(RoleRequest.code == "qa_auditor"))
        assert req is not None and req.status == "pending"
        req_id = req.id

    env.login("admin1")
    roles_page = env.client.get("/admin/roles")
    assert roles_page.status_code == 200 and "QA Auditor" in roles_page.text

    approved = env.post(f"/admin/role-requests/{req_id}/approve", {"review_notes": "Approved"})
    assert approved.status_code == 303

    with env.sessions() as session:
        role = session.scalar(select(Role).where(Role.code == "qa_auditor"))
        assert role is not None and role.name == "QA Auditor" and role.is_system is False
        req_after = session.get(RoleRequest, req_id)
        assert req_after is not None and req_after.status == "approved"


def test_forgot_password_request_and_admin_approval(env: Env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None and john.email
        john_email = john.email

    page = env.client.get("/forgot-password")
    assert page.status_code == 200

    res = env.post("/forgot-password", {"identifier": john_email})
    assert res.status_code == 200 and "password reset request has been sent" in res.text

    with env.sessions() as session:
        reset_req = session.scalar(
            select(PasswordResetRequest).where(PasswordResetRequest.user_id == john.id)
        )
        assert reset_req is not None and reset_req.status == "pending"
        req_id = reset_req.id

    env.login("admin1")
    users_page = env.client.get("/admin/users")
    assert users_page.status_code == 200 and "Pending Password Reset Requests" in users_page.text

    approved = env.post(f"/admin/password-resets/{req_id}/approve", {})
    assert approved.status_code == 200 and "Temporary password" in approved.text

    with env.sessions() as session:
        refreshed = session.get(PasswordResetRequest, req_id)
        assert refreshed is not None and refreshed.status == "approved"


def test_open_entry_editing_comments_and_history(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        entry = session.scalar(
            select(DailyEntry)
            .join(User, User.id == DailyEntry.user_id)
            .where(User.username == "john", DailyEntry.status == "submitted")
        )
        assert entry is not None
        entry_id = entry.id
        work_id = entry.works[0].id

    # A submitted entry is read-only: the edit page redirects to the detail view.
    edit_page = env.client.get(f"/entries/{entry_id}/edit", follow_redirects=False)
    assert edit_page.status_code == 303
    assert edit_page.headers["location"].endswith(f"/entries/{entry_id}")

    # Peer engineer cannot view another engineer's entry; team lead can view, comment, and reply
    env.login("engineer2")
    assert env.client.get(f"/entries/{entry_id}").status_code == 403
    env.login("admin1")
    detail = env.client.get(f"/entries/{entry_id}")
    assert detail.status_code == 200

    c_res = env.post(
        f"/comments/project_work_entry/{work_id}",
        {"body": "Please double-check the API timeout logs.", "next": f"/entries/{entry_id}"},
    )
    assert c_res.status_code == 303

    with env.sessions() as session:
        parent = session.scalar(
            select(EntityComment).where(
                EntityComment.entity_type == "project_work_entry",
                EntityComment.entity_id == work_id,
            )
        )
        assert parent is not None
        parent_id = parent.id

    env.login("john")
    reply_res = env.post(
        f"/comments/project_work_entry/{work_id}",
        {
            "body": "Checked and updated the retry threshold.",
            "parent_id": str(parent_id),
            "next": f"/entries/{entry_id}",
        },
    )
    assert reply_res.status_code == 303

    detail_after = env.client.get(f"/entries/{entry_id}")
    assert "Please double-check the API timeout logs." in detail_after.text
    assert "Checked and updated the retry threshold." in detail_after.text

    history_page = env.client.get(f"/entries/{entry_id}?tab=history")
    assert history_page.status_code == 200 and "Daily Entry Change History" in history_page.text


def test_standalone_followup_new_phases_and_project_links(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project_id = project.id

    form_page = env.client.get(f"/followups/new?project_id={project_id}")
    assert form_page.status_code == 200

    created = env.post(
        "/followups",
        {
            "project_id": str(project_id),
            "failure_summary": "Standalone regression failure in nightly run",
            "affected_tests": "3",
            "failure_category": "environment",
            "root_cause_status": "under_investigation",
            "review_status": "in_progress",
            "review_owner_id": str(env.user_id("validation-lead")),
            "target_review_date": (date.today() + timedelta(days=1)).isoformat(),
            "priority": "high",
        },
    )
    assert created.status_code == 303
    followup_url = created.headers["location"]

    with env.sessions() as session:
        followup = session.scalar(
            select(FailureFollowUp).where(
                FailureFollowUp.failure_summary == "Standalone regression failure in nightly run"
            )
        )
        assert followup is not None
        assert followup.project_id == project_id and followup.review_status == "in_progress"

    view = env.client.get(followup_url)
    assert view.status_code == 200 and f"/projects/{project_id}?tab=followups" in view.text

    proj_tab = env.client.get(f"/projects/{project_id}?tab=followups")
    assert (
        proj_tab.status_code == 200
        and "Standalone regression failure in nightly run" in proj_tab.text
    )


def test_dashboard_includes_progress_trend_and_automation_velocity(env: Env) -> None:
    env.login("validation-lead")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        session.add(
            ProjectProgressSnapshot(
                project_id=project.id,
                snapshot_date=date.today(),
                planned_bp=5000,
                calculated_bp=4500,
                approved_bp=4500,
                actual_effort_min=240,
                rule_version="progress-v1",
            )
        )
        session.commit()

    page = env.client.get("/")
    assert page.status_code == 200
    assert "Portfolio average progress trend (%)" in page.text
    assert "Automation execution velocity" in page.text


def test_role_request_rejection_and_password_reset_rejection(env: Env) -> None:
    env.login("manager")
    submitted = env.post(
        "/roles/request",
        {
            "name": "Temp Guest",
            "code": "temp_guest",
            "description": "Not needed",
            "scope_project.view": "project",
        },
    )
    assert submitted.status_code == 303
    with env.sessions() as session:
        role_req = session.scalar(select(RoleRequest).where(RoleRequest.code == "temp_guest"))
        assert role_req is not None
        role_req_id = role_req.id

    env.login("admin1")
    rejected_role = env.post(
        f"/admin/role-requests/{role_req_id}/reject", {"review_notes": "Duplicate role"}
    )
    assert rejected_role.status_code == 303
    with env.sessions() as session:
        refreshed_role = session.get(RoleRequest, role_req_id)
        assert refreshed_role is not None and refreshed_role.status == "rejected"
        assert session.scalar(select(Role).where(Role.code == "temp_guest")) is None

    # Also verify rejecting a pending password reset request
    with env.sessions() as session:
        eng = session.scalar(select(User).where(User.username == "engineer2"))
        assert eng is not None
        reset_req = PasswordResetRequest(user_id=eng.id, status="pending")
        session.add(reset_req)
        session.commit()
        reset_req_id = reset_req.id

    rejected_reset = env.post(f"/admin/password-resets/{reset_req_id}/reject", {})
    assert rejected_reset.status_code == 303
    with env.sessions() as session:
        refreshed_reset = session.get(PasswordResetRequest, reset_req_id)
        assert refreshed_reset is not None and refreshed_reset.status == "rejected"


def test_followup_and_raid_comments_and_history(env: Env) -> None:
    env.login("validation-lead")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project_id = project.id

    # Create a risk and verify comments + history appear
    risk_res = env.post(
        "/raid/risks",
        {
            "project_id": str(project_id),
            "title": "Latency spike in staging",
            "category": "environment",
            "probability": "2",
            "impact": "2",
            "identified_date": date.today().isoformat(),
            "status": "open",
        },
    )
    assert risk_res.status_code == 303
    risk_url = risk_res.headers["location"]
    risk_id = int(risk_url.rsplit("/", 1)[1])

    comment_res = env.post(
        f"/comments/risk/{risk_id}",
        {"body": "Monitoring staging CPU metrics.", "next": risk_url},
    )
    assert comment_res.status_code == 303
    risk_page = env.client.get(risk_url)
    assert "Monitoring staging CPU metrics." in risk_page.text
    assert "Risk Change History" in risk_page.text


def test_structured_logging_binds_request_id(env: Env) -> None:
    response = env.client.get("/login")
    assert response.status_code == 200
    assert response.headers.get("X-Request-ID")


def test_rate_limit_forgot_password(env: Env) -> None:
    from app.rate_limit import limiter

    limiter._storage.reset()
    try:
        page = env.client.get("/forgot-password")
        assert page.status_code == 200
        csrf = env.token("/forgot-password")
        statuses = []
        for _ in range(11):
            resp = env.client.post(
                "/forgot-password",
                data={"csrf_token": csrf, "identifier": "nobody@pfizer.com"},
            )
            statuses.append(resp.status_code)
        assert statuses[:10] == [200] * 10
        assert statuses[10] == 429
    finally:
        limiter._storage.reset()


def test_cli_typer_subcommands(env: Env) -> None:
    from app.cli import main

    assert main(["--help"]) == 0
    assert main(["remove-sample-data"]) == 2
    assert main(["restore", "missing.db"]) == 2
    assert main(["reset-dev"]) == 2

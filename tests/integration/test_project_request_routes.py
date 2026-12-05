"""Request-workflow routes (REQ-UI)."""

from sqlalchemy import select

from app.models import Project, ProjectRequest
from tests.conftest import Env


def _pending(env: Env) -> list[ProjectRequest]:
    with env.sessions() as session:
        return list(
            session.scalars(select(ProjectRequest).where(ProjectRequest.status == "pending")).all()
        )


def _new_request_form(code: str) -> dict[str, str]:
    return {
        "code": code,
        "name": f"{code} project",
        "start_date": "2026-01-01",
        "planned_end_date": "2026-12-31",
        "description": "Requested via the UI",
        "reason": "We need this project",
    }


def test_manager_submits_and_admin_approves_create_request(env: Env) -> None:
    env.login("manager")
    page = env.client.get("/project-requests")
    assert page.status_code == 200
    assert "New project request" in page.text

    submitted = env.post("/project-requests", _new_request_form("REQ9"))
    assert submitted.status_code == 303
    pending = _pending(env)
    assert pending and pending[0].payload["code"] == "REQ9"

    env.login("admin1")
    queue = env.client.get("/admin/project-requests")
    assert queue.status_code == 200 and "REQ9" in queue.text
    approved = env.post(f"/admin/project-requests/{pending[0].id}/approve", {})
    assert approved.status_code == 303
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "REQ9"))
    assert project is not None and project.status == "active"


def test_invalid_request_is_rejected_gracefully(env: Env) -> None:
    env.login("manager")
    response = env.post("/project-requests", {"code": "BAD", "name": ""})
    assert response.status_code == 303
    assert not _pending(env)


def test_admin_reject_requires_reason_then_deletes(env: Env) -> None:
    env.login("manager")
    env.post("/project-requests", _new_request_form("REQ10"))
    request_row = _pending(env)[0]
    env.login("admin1")
    short = env.post(f"/admin/project-requests/{request_row.id}/reject", {"reason": "no"})
    assert short.status_code == 303
    assert _pending(env)
    ok = env.post(
        f"/admin/project-requests/{request_row.id}/reject", {"reason": "Not needed at this time"}
    )
    assert ok.status_code == 303
    assert not _pending(env)


def test_archive_request_route_and_admin_approval(env: Env) -> None:
    env.login("manager")
    with env.sessions() as session:
        p2 = session.scalar(select(Project).where(Project.code == "P2"))
    assert p2 is not None
    first = env.post(f"/project-requests/{p2.id}/archive", {"reason": "Retire P2"})
    assert first.status_code == 303
    # Repeating is caught gracefully.
    second = env.post(f"/project-requests/{p2.id}/archive", {"reason": "Retire P2 again"})
    assert second.status_code == 303

    request_row = _pending(env)[0]
    env.login("admin1")
    approved = env.post(f"/admin/project-requests/{request_row.id}/approve", {})
    assert approved.status_code == 303
    with env.sessions() as session:
        refreshed = session.get(Project, p2.id)
    assert refreshed is not None and refreshed.archived_at is not None


def test_admin_review_missing_request_is_not_found(env: Env) -> None:
    env.login("admin1")
    assert env.post("/admin/project-requests/999999/approve", {}).status_code == 404
    assert (
        env.post("/admin/project-requests/999999/reject", {"reason": "missing"}).status_code == 404
    )


def test_double_approve_is_reported(env: Env) -> None:
    env.login("manager")
    env.post("/project-requests", _new_request_form("REQ11"))
    request_row = _pending(env)[0]
    env.login("admin1")
    assert env.post(f"/admin/project-requests/{request_row.id}/approve", {}).status_code == 303
    # Approving an already-approved request is caught and redirected.
    assert env.post(f"/admin/project-requests/{request_row.id}/approve", {}).status_code == 303

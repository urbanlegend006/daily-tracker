"""On-hold flag on an active project (BE-4a)."""

from sqlalchemy import select

from app.models import Project
from tests.conftest import Env


def _project_id(env: Env, code: str = "P1") -> int:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == code))
    assert project_id is not None
    return project_id


def _project(env: Env, project_id: int) -> Project:
    with env.sessions() as session:
        project = session.get(Project, project_id)
    assert project is not None
    return project


def test_put_on_hold_requires_reason_and_can_resume(env: Env) -> None:
    env.login("validation-lead")
    project_id = _project_id(env)

    # Too short a reason is rejected and nothing changes.
    short = env.post(f"/projects/{project_id}/on-hold", {"on_hold": "1", "reason": "short"})
    assert short.status_code == 303
    assert _project(env, project_id).on_hold is False

    # A valid reason puts the project on hold.
    ok = env.post(
        f"/projects/{project_id}/on-hold",
        {"on_hold": "1", "reason": "Waiting on the staging environment"},
    )
    assert ok.status_code == 303
    project = _project(env, project_id)
    assert project.on_hold is True
    assert project.on_hold_reason == "Waiting on the staging environment"

    # Repeating the same state is a no-op.
    env.post(f"/projects/{project_id}/on-hold", {"on_hold": "1", "reason": "Another reason here"})
    assert _project(env, project_id).on_hold is True

    # Resume clears the flag and the reason.
    env.post(f"/projects/{project_id}/on-hold", {"on_hold": "0"})
    project = _project(env, project_id)
    assert project.on_hold is False
    assert project.on_hold_reason is None


def test_cannot_put_an_archived_project_on_hold(env: Env) -> None:
    from datetime import UTC, datetime

    env.login("validation-lead")
    project_id = _project_id(env)
    with env.sessions() as session:
        project = session.get(Project, project_id)
        assert project is not None
        project.archived_at = datetime(2026, 12, 1, tzinfo=UTC)
        session.commit()

    response = env.post(
        f"/projects/{project_id}/on-hold",
        {"on_hold": "1", "reason": "A sufficiently long reason"},
    )
    assert response.status_code == 303
    assert _project(env, project_id).on_hold is False

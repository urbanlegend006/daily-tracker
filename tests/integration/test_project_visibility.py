"""F3: an engineer only sees projects they are currently assigned to.

An assignment outside its date window (started in the future or already ended) must not
surface the project in the daily-entry project picker.
"""

import json
import re
from datetime import date, timedelta

from sqlalchemy import delete, select

from app.models import Project, ProjectAssignment, User
from app.utils.timeutil import local_today
from tests.conftest import Env


def _project_id(env: Env, code: str = "P1") -> int:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == code))
    assert project_id is not None
    return project_id


def _set_assignment(
    env: Env,
    code: str = "P1",
    *,
    start,
    end,  # noqa: ANN001 - test helper
) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        project_id = session.scalar(select(Project.id).where(Project.code == code))
        assignment = session.scalar(
            select(ProjectAssignment).where(
                ProjectAssignment.user_id == john.id,
                ProjectAssignment.project_id == project_id,
            )
        )
        assert assignment is not None
        assignment.start_date = start
        assignment.end_date = end
        assignment.is_active = True
        session.commit()


def _entry_project_ids(env: Env) -> list[int]:
    page = env.client.get("/entries/new")
    match = re.search(r'id="entry-options">(.*?)</script>', page.text, re.DOTALL)
    assert match, "entry-options JSON not found"
    data = json.loads(match.group(1))
    return [project["id"] for project in data["projects"]]


def test_assignment_dates_control_entry_project_visibility(env: Env) -> None:
    env.login("john")
    project_id = _project_id(env)
    today = local_today()

    _set_assignment(env, start=today - timedelta(days=30), end=None)
    assert project_id in _entry_project_ids(env)

    # Ended yesterday: no longer visible.
    _set_assignment(env, start=today - timedelta(days=30), end=today - timedelta(days=1))
    assert project_id not in _entry_project_ids(env)

    # Starts tomorrow: not visible yet.
    _set_assignment(env, start=today + timedelta(days=1), end=None)
    assert project_id not in _entry_project_ids(env)

    # Current window with a future end: visible again.
    _set_assignment(env, start=today - timedelta(days=30), end=today + timedelta(days=30))
    assert project_id in _entry_project_ids(env)


def test_entry_form_shows_empty_state_without_projects(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        session.execute(delete(ProjectAssignment).where(ProjectAssignment.user_id == john.id))
        session.commit()
    page = env.client.get("/entries/new")
    assert "No projects are available to log time against." in page.text
    assert "disabled aria-disabled" in page.text


def test_archived_and_pending_projects_are_not_offered(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        created = []
        for code, status in (("ARCHX", "archived"), ("PENDX", "pending")):
            project = Project(
                code=code,
                name=code,
                start_date=date(2026, 1, 1),
                planned_end_date=date(2026, 12, 31),
                status=status,
            )
            session.add(project)
            session.flush()
            session.add(
                ProjectAssignment(
                    project_id=project.id,
                    user_id=john.id,
                    project_role="engineer",
                    allocation_bp=1000,
                    start_date=date(2026, 1, 1),
                    is_active=True,
                )
            )
            created.append(project.id)
        session.commit()
    offered = _entry_project_ids(env)
    for project_id in created:
        assert project_id not in offered

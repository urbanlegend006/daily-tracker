"""Project capacity tab (UI-6)."""

from sqlalchemy import select

from app.models import Project
from tests.conftest import Env


def _project_id(env: Env, code: str = "P1") -> int:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == code))
    assert project_id is not None
    return project_id


def test_project_capacity_tab_renders_utilization(env: Env) -> None:
    env.login("john")
    project_id = _project_id(env)
    response = env.client.get(f"/projects/{project_id}?tab=capacity")
    assert response.status_code == 200
    assert "Capacity utilization" in response.text
    assert "Team capacity utilization" in response.text
    assert "Project allocation" in response.text
    assert "Project hours" in response.text
    assert "Available hours" in response.text
    # A member table is rendered because engineers are assigned.
    assert "Productive" in response.text


def test_project_capacity_reports_unassigned_contributors(env: Env) -> None:
    env.login("john")
    project_id = _project_id(env)
    from datetime import date

    from app.calculations.capacity import calculate_capacity
    from app.models import ActivityType, DailyEntry, ProjectWorkEntry, User

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        activity_id = session.scalar(
            select(ActivityType.id).where(ActivityType.code == "documentation")
        )
        assert john is not None and activity_id is not None
        # A second, non-member engineer logs work to the project.
        peer = session.scalar(select(User).where(User.username == "engineer2"))
        assert peer is not None
        totals = calculate_capacity(standard_min=480, project_min=240)
        entry = DailyEntry(
            user_id=peer.id,
            team_id=john.team_assignments[0].team_id,
            work_date=date(2026, 11, 18),
            job_function="Automation Engineer",
            standard_capacity_min=480,
            status="submitted",
            day_status="completed_as_planned",
            calc_project_min=totals.project_min,
            calc_non_project_min=totals.non_project_min,
            calc_total_recorded_min=totals.total_recorded_min,
            calc_available_min=totals.available_min,
            calc_productive_min=totals.productive_min,
            calc_overtime_min=totals.overtime_min,
            calc_unaccounted_min=totals.unaccounted_min,
        )
        session.add(entry)
        session.flush()
        session.add(
            ProjectWorkEntry(
                daily_entry_id=entry.id,
                project_id=project_id,
                activity_type_id=activity_id,
                title="Peer work on P1",
                hours_min=240,
                status="completed",
            )
        )
        # Remove the peer's assignment so they count as unassigned.
        from app.models import ProjectAssignment

        assignment = session.scalar(
            select(ProjectAssignment).where(
                ProjectAssignment.project_id == project_id,
                ProjectAssignment.user_id == peer.id,
            )
        )
        if assignment is not None:
            session.delete(assignment)
        session.commit()

    response = env.client.get(f"/projects/{project_id}?tab=capacity")
    assert response.status_code == 200
    assert "Unassigned contributors" in response.text

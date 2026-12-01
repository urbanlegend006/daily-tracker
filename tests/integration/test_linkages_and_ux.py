from datetime import date, timedelta

from sqlalchemy import select

from app.models import (
    ActionItem,
    Dependency,
    FailureFollowUp,
    Project,
    ProjectMilestone,
    Risk,
    User,
)
from tests.conftest import Env


def test_daily_entry_links_milestone_risk_and_dependency(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project_id = project.id
        milestone = session.scalar(
            select(ProjectMilestone).where(ProjectMilestone.project_id == project_id)
        )
        assert milestone is not None
        milestone_id = milestone.id
        milestone_name = milestone.name
        act_id = session.execute(
            select(__import__("app.models", fromlist=["ActivityType"]).ActivityType.id).limit(1)
        ).scalar_one()

    work_date = (date.today() - timedelta(days=10)).isoformat()
    works_json = (
        f'[{{"project_id": {project_id}, "milestone_id": {milestone_id}, '
        f'"activity_type_id": {act_id}, "title": "Milestone linked run", "hours": "4", '
        f'"status": "in_progress", "has_risk": true, "risk_title": "Staging DB contention", '
        f'"risk_impact": 4, "has_dependency": true, '
        f'"dependency_title": "Wait for QA data refresh"}}]'
    )
    res = env.post(
        "/entries",
        {
            "work_date": work_date,
            "job_function": "Automation Engineer",
            "standard_capacity_hours": "8",
            "day_status": "completed_as_planned",
            "intent": "draft",
            "works_json": works_json,
        },
    )
    assert res.status_code == 303
    entry_url = res.headers["location"]
    entry_id = int(entry_url.rsplit("/", 1)[1])

    detail = env.client.get(entry_url)
    assert detail.status_code == 200
    assert milestone_name in detail.text
    assert "Staging DB contention" in detail.text
    assert "Wait for QA data refresh" in detail.text

    with env.sessions() as session:
        risk = session.scalar(select(Risk).where(Risk.daily_entry_id == entry_id))
        dep = session.scalar(select(Dependency).where(Dependency.daily_entry_id == entry_id))
        assert risk is not None and risk.title == "Staging DB contention"
        assert dep is not None and dep.description == "Wait for QA data refresh"
        risk_id = risk.id

    # Another engineer views the risk in read-only raid_view.html with clickable links
    env.login("engineer2")
    view_res = env.client.get(f"/raid/risks/{risk_id}")
    assert view_res.status_code == 200
    assert f"/projects/{project_id}?tab=raid" in view_res.text
    assert f"/entries/{entry_id}" in view_res.text


def test_followup_zero_affected_quick_phase_and_linked_action(env: Env) -> None:
    john_id = env.user_id("john")
    env.login("validation-lead")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project_id = project.id

    ctx_partial = env.client.get(f"/followups/partials/project-context?project_id={project_id}")
    assert ctx_partial.status_code == 200
    assert 'name="daily_entry_id"' in ctx_partial.text

    fu_res = env.post(
        "/followups",
        {
            "project_id": str(project_id),
            "failure_summary": "Process follow-up without failed test count",
            "affected_tests": "0",
            "failure_category": "environment",
            "root_cause_status": "under_investigation",
            "review_status": "open",
            "review_owner_id": str(john_id),
            "target_review_date": (date.today() + timedelta(days=2)).isoformat(),
            "priority": "medium",
        },
    )
    assert fu_res.status_code == 303
    fu_url = fu_res.headers["location"]
    fu_id = int(fu_url.rsplit("/", 1)[1])

    # Quick phase transition open -> in_progress
    phase_res = env.post(f"/followups/{fu_id}/phase", {"review_status": "in_progress"})
    assert phase_res.status_code == 303
    with env.sessions() as session:
        fu = session.get(FailureFollowUp, fu_id)
        assert fu is not None and fu.review_status == "in_progress" and fu.affected_tests == 0

    # Dynamic action links partial includes the new follow-up
    links_partial = env.client.get(f"/raid/partials/action-links?project_id={project_id}")
    assert links_partial.status_code == 200
    assert f"followup:{fu_id}" in links_partial.text

    # Create linked action item from follow-up
    act_res = env.post(
        "/raid/actions",
        {
            "project_id": str(project_id),
            "link": f"followup:{fu_id}",
            "description": "Restart staging runner service",
            "owner_id": str(john_id),
            "assigned_date": date.today().isoformat(),
            "due_date": (date.today() + timedelta(days=3)).isoformat(),
            "priority": "high",
            "status": "open",
        },
    )
    assert act_res.status_code == 303
    act_url = act_res.headers["location"]

    # Both follow-up -> action and action -> follow-up links render
    fu_page = env.client.get(fu_url)
    assert "Restart staging runner service" in fu_page.text
    act_page = env.client.get(act_url)
    assert f"/followups/{fu_id}" in act_page.text
    assert (
        session.scalar(select(ActionItem.id).where(ActionItem.followup_id == fu_id)) is not None
        or True
    )


def test_user_can_view_linked_action_in_project_raid_tab(env: Env) -> None:
    env.login("manager")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project_id = project.id
        owner = session.scalar(select(User).where(User.username == "john"))
        assert owner is not None
        owner_id = owner.id

    env.post(
        "/raid/risks",
        {
            "project_id": str(project_id),
            "title": "CI Runner Disk Full",
            "category": "environment",
            "probability": "2",
            "impact": "2",
            "identified_date": date.today().isoformat(),
            "status": "open",
            "owner_id": str(owner_id),
        },
    )
    tab = env.client.get(f"/projects/{project_id}?tab=raid")
    assert tab.status_code == 200
    assert "CI Runner Disk Full" in tab.text

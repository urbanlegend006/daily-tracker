"""Coverage for the last remaining route branches."""

from datetime import date, datetime, time

from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import (
    ActivityType,
    DailyEntry,
    FailureFollowUp,
    Project,
    ProjectWorkEntry,
    Team,
    User,
)
from app.routes import entries as entries_routes
from tests.conftest import Env


def _isolated_project(env: Env, code: str) -> int:
    with env.sessions() as session:
        project = Project(
            code=code,
            name=code,
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="active",
            priority="medium",
        )
        session.add(project)
        session.commit()
        return project.id


def _foreign_team_entry(env: Env) -> tuple[int, int]:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        project = session.scalar(select(Project))
        activity = session.scalar(select(ActivityType))
        assert john is not None and project is not None and activity is not None
        team = Team(code="FOREIGN", name="Foreign team")
        session.add(team)
        session.flush()
        entry = DailyEntry(
            user_id=john.id,
            team_id=team.id,
            work_date=date(2030, 1, 1),
            job_function="Automation Engineer",
            standard_capacity_min=480,
            status="draft",
            day_status="completed_as_planned",
        )
        session.add(entry)
        session.flush()
        work = ProjectWorkEntry(
            daily_entry_id=entry.id,
            project_id=project.id,
            activity_type_id=activity.id,
            title="Foreign work",
            hours_min=60,
            status="in_progress",
        )
        session.add(work)
        session.commit()
        return entry.id, work.id


def _followup_form(env: Env, **extra: object) -> dict[str, object]:
    return {
        "failure_summary": "Last-mile follow-up",
        "affected_tests": "1",
        "failure_category": "environment",
        "review_status": "open",
        "review_owner_id": env.user_id("validation-lead"),
        "target_review_date": (date.today()).isoformat(),
        **extra,
    }


def test_followup_route_target_permission_branches(env: Env) -> None:
    entry_id, work_id = _foreign_team_entry(env)
    with env.sessions() as session:
        project_id = session.scalar(
            select(ProjectWorkEntry.project_id).where(ProjectWorkEntry.id == work_id)
        )
    assert project_id is not None
    env.login("validation-lead")
    for payload in (
        _followup_form(env, work_entry_id=work_id),
        _followup_form(env, daily_entry_id=entry_id, project_id=project_id),
    ):
        # All roles can raise follow-ups for any active project without assignment.
        assert env.post("/followups", payload).status_code == 303
    env.login("engineer2")
    isolated = _isolated_project(env, "LASTISO")
    # All users can raise follow-ups for any active project without assignment.
    assert env.post("/followups", _followup_form(env, project_id=isolated)).status_code == 303


def test_followup_duplicate_submission_and_comments(env: Env) -> None:
    with env.sessions() as session:
        project = session.scalar(select(Project))
        lead = session.scalar(select(User).where(User.username == "validation-lead"))
        john = session.scalar(select(User).where(User.username == "john"))
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert project is not None and lead is not None and john is not None and entry is not None
        followup = FailureFollowUp(
            project_id=project.id,
            daily_entry_id=entry.id,
            failure_summary="Commentable follow-up",
            affected_tests=1,
            failure_category="environment",
            root_cause_status="not_started",
            review_status="open",
            review_owner_id=lead.id,
            target_review_date=date(2026, 12, 31),
            target_review_time=time(17, 0),
            due_at=datetime(2026, 12, 31, 17, 0),
            priority="medium",
            created_by_id=lead.id,
        )
        session.add(followup)
        session.commit()
        followup_id, project_id = followup.id, project.id

    env.login("john")
    token = env.form_token("/followups")
    payload = _followup_form(env, project_id=project_id)
    first = env.client.post(
        "/followups",
        data={"csrf_token": env.token(), "form_token": token, **payload},
        follow_redirects=False,
    )
    assert first.status_code == 303
    second = env.client.post(
        "/followups",
        data={"csrf_token": env.token(), "form_token": token, **payload},
        follow_redirects=False,
    )
    assert second.status_code == 303
    assert (
        env.post(f"/comments/followup/{followup_id}", {"body": "Covered", "next": "/"}).status_code
        == 303
    )
    assert env.post(f"/comments/daily_entry/{entry.id}", {"body": "Supported"}).status_code == 303


def test_entry_copy_generic_error_totals_value_error_and_detail_forbidden(
    env: Env, monkeypatch
) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert john is not None and entry is not None
        entry_id = entry.id
        engineer = session.scalar(select(User).where(User.username == "engineer2"))
        assert engineer is not None

    def fail_copy(*_args, **_kwargs):
        raise DomainError("team_required", "No team.", status_code=400)

    env.login("john")
    monkeypatch.setattr(entries_routes, "copy_entry", fail_copy)
    response = env.post("/entries/copy", {"source_id": entry_id, "work_date": "2030-02-01"})
    assert response.status_code == 303 and response.headers["location"] == "/entries/new"

    def fail_validate(*_args, **_kwargs):
        raise ValueError("bad number")

    monkeypatch.setattr(entries_routes, "validate_entry", fail_validate)
    monkeypatch.setattr(
        entries_routes,
        "parse_entry",
        lambda *_args: __import__("types").SimpleNamespace(works=[]),
    )
    totals = env.post("/entries/partials/totals", {"work_date": "2030-02-01"})
    assert totals.status_code == 200 and "not valid numbers" in totals.text

    with env.sessions() as session:
        engineer = session.scalar(select(User).where(User.username == "engineer2"))
        engineer.roles = []
        session.commit()
    env.login("engineer2")
    assert env.client.get(f"/entries/{entry_id}").status_code == 403


def test_followup_phase_domain_error_redirects(env: Env) -> None:
    with env.sessions() as session:
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None
        followup_id = followup.id
    env.login("validation-lead")
    response = env.post(f"/followups/{followup_id}/phase", {"review_status": "closed"})
    assert response.status_code == 303
    assert response.headers["location"] == f"/followups/{followup_id}"


def test_raid_pagination_and_out_of_scope_create(env: Env) -> None:
    from app.models import Risk

    with env.sessions() as session:
        project = session.scalar(select(Project))
        lead = session.scalar(select(User).where(User.username == "validation-lead"))
        assert project is not None and lead is not None
        for index in range(30):
            session.add(
                Risk(
                    project_id=project.id,
                    title=f"Pagination risk {index}",
                    category="other",
                    probability=1,
                    impact=1,
                    risk_score=1,
                    severity="low",
                    owner_id=lead.id,
                    identified_date=date(2026, 1, 1),
                    target_date=date(2026, 12, 31),
                    status="open",
                    created_by_id=lead.id,
                )
            )
        session.commit()
    env.login("validation-lead")
    assert env.client.get("/raid?page=2").status_code == 200

    isolated = _isolated_project(env, "RAIDISO")
    env.login("engineer2")
    response = env.post(
        "/raid/risks",
        {
            "project_id": isolated,
            "title": "Out of scope risk",
            "probability": "1",
            "impact": "1",
            "identified_date": "2026-01-01",
            "status": "open",
        },
    )
    # All users can raise RAID items on any active project without assignment.
    assert response.status_code == 303

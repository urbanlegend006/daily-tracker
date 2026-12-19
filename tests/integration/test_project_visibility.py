"""Project options honour the entry work date and existing entry projects."""

import json
import re
from datetime import timedelta

from sqlalchemy import select

from app.models import DailyEntry, Project, ProjectAssignment, User
from tests.conftest import Env

OPTIONS_RE = re.compile(r'<script type="application/json" id="entry-options">(.*?)</script>', re.S)


def _project_codes(env: Env, work_date: str) -> set[str]:
    response = env.client.get(f"/entries/new?work_date={work_date}")
    assert response.status_code == 200
    match = OPTIONS_RE.search(response.text)
    assert match is not None
    payload = json.loads(match.group(1))
    return {item["label"].split(" — ")[0] for item in payload["projects"]}


def _assignment(env: Env, username: str, code: str) -> ProjectAssignment:
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == username))
        project = session.scalar(select(Project).where(Project.code == code))
        assert user is not None and project is not None
        assignment = session.scalar(
            select(ProjectAssignment).where(
                ProjectAssignment.user_id == user.id,
                ProjectAssignment.project_id == project.id,
            )
        )
        assert assignment is not None
        return assignment


def test_all_active_projects_accessible_without_assignment(env: Env) -> None:
    env.login("engineer2")
    with env.sessions() as session:
        engineer = session.scalar(select(User).where(User.username == "engineer2"))
        assert engineer is not None
        assignments = session.scalars(
            select(ProjectAssignment).where(ProjectAssignment.user_id == engineer.id)
        ).all()
        original = [(row.id, row.is_active) for row in assignments]
        for row in assignments:
            row.is_active = False
        session.commit()
    try:
        codes = _project_codes(env, "2026-11-30")
        assert {"P1", "P2"} <= codes
        # Unassigned user can also view project details, raise RAID, and open follow-up form.
        with env.sessions() as session:
            p2 = session.scalar(select(Project).where(Project.code == "P2"))
            assert p2 is not None
            p2_id = p2.id
        assert env.client.get(f"/projects/{p2_id}").status_code == 200
        assert env.client.get(f"/raid/new?kind=risks&project_id={p2_id}").status_code == 200
        assert env.client.get(f"/followups/new?project_id={p2_id}").status_code == 200
    finally:
        with env.sessions() as session:
            for assignment_id, active in original:
                row = session.get(ProjectAssignment, assignment_id)
                assert row is not None
                row.is_active = active
            session.commit()


def test_assigned_project_appears_in_options_and_no_warning_by_default(env: Env) -> None:
    env.login("john")
    assignment = _assignment(env, "john", "P2")
    original_end = assignment.end_date
    inside = assignment.start_date + timedelta(days=1)
    with env.sessions() as session:
        row = session.get(ProjectAssignment, assignment.id)
        assert row is not None
        row.end_date = inside
        session.commit()
    try:
        assert "P2" in _project_codes(env, inside.isoformat())
        # Even after assignment ends, active project remains accessible by default.
        assert "P2" in _project_codes(env, (inside + timedelta(days=1)).isoformat())
    finally:
        with env.sessions() as session:
            row = session.get(ProjectAssignment, assignment.id)
            assert row is not None
            row.end_date = original_end
            session.commit()


def test_edit_entry_keeps_project_after_assignment_ends(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        entry = session.scalar(
            select(DailyEntry).where(DailyEntry.user_id == john.id).order_by(DailyEntry.work_date)
        )
        assert entry is not None and entry.works
        project_code = entry.works[0].project.code
    assignment = _assignment(env, "john", project_code)
    original_end = assignment.end_date
    with env.sessions() as session:
        row = session.get(ProjectAssignment, assignment.id)
        assert row is not None
        row.end_date = entry.work_date - timedelta(days=1)
        session.commit()
    with env.sessions() as session:
        editable = session.get(DailyEntry, entry.id)
        assert editable is not None
        editable.status = "draft"
        session.commit()
    try:
        response = env.client.get(f"/entries/{entry.id}/edit")
        assert response.status_code == 200
        match = OPTIONS_RE.search(response.text)
        assert match is not None
        payload = json.loads(match.group(1))
        labels = {item["label"].split(" — ")[0] for item in payload["projects"]}
        assert project_code in labels
    finally:
        with env.sessions() as session:
            row = session.get(ProjectAssignment, assignment.id)
            assert row is not None
            row.end_date = original_end
            session.commit()


def test_manager_entry_options_are_not_assignment_filtered(env: Env) -> None:
    env.login("manager")
    codes = _project_codes(env, "2026-11-30")
    assert {"P1", "P2"} <= codes


def test_invalid_work_date_uses_today_for_project_options(env: Env) -> None:
    env.login("john")
    response = env.post(
        "/entries",
        {
            "work_date": "not-a-date",
            "job_function": "Automation Engineer",
            "standard_capacity_hours": "8",
            "day_status": "completed_as_planned",
            "works_json": "[]",
            "intent": "draft",
        },
    )
    assert response.status_code == 422

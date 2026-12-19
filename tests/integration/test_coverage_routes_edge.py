import json
from datetime import UTC, date, datetime, time, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import cli
from app.domain.errors import DomainError
from app.models import (
    DailyEntry,
    FailureFollowUp,
    Project,
    ProjectAssignment,
    Risk,
    RoleRequest,
    Team,
    User,
)
from app.routes.common import flash, parse_date, safe_page_int
from app.routes.entries import _team_for
from tests.conftest import Env


def _project(env: Env, code: str = "P3") -> Project:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == code))
        assert project is not None
        session.expunge(project)
        return project


def _make_isolated_project(env: Env, code: str = "ISO1") -> int:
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


def test_admin_edge_branches(env: Env, monkeypatch) -> None:
    env.login("admin1")
    assert env.client.get("/admin/users/999999").status_code == 404
    john_id = env.user_id("john")
    saved = env.post(
        f"/admin/users/{john_id}",
        {
            "display_name": "John Updated",
            "email": "john.sample@pfizer.com",
            "standard_daily_hours": "8",
        },
    )
    assert saved.status_code == 303 and saved.headers["location"].endswith(
        f"/admin/users/{john_id}"
    )

    env.post(
        "/admin/lookups/activity-types",
        {"code": "calendar_activity", "label": "Calendar", "sort_order": "1", "is_active": "on"},
    )
    for payload in (
        {"work_date": "", "label": "Holiday"},
        {"work_date": "2026-12-25", "label": ""},
        {"work_date": "2026-12-26", "label": "x" * 121},
    ):
        assert env.post("/admin/calendar", payload).status_code == 422
    assert env.post("/admin/calendar/999999/delete", {}).status_code == 404

    with env.sessions() as session:
        requester = session.scalar(select(User).where(User.username == "john"))
        assert requester is not None
        role_request = RoleRequest(
            code="coverage_role",
            name="Coverage Role",
            requested_permissions={},
            status="rejected",
            requested_by_id=requester.id,
        )
        session.add(role_request)
        session.commit()
        request_id = role_request.id
    rejected = env.post(f"/admin/role-requests/{request_id}/reject", {"review_notes": "coverage"})
    assert rejected.status_code == 303

    monkeypatch.setattr(cli, "create_backup", lambda: __import__("pathlib").Path("coverage.db"))
    backup = env.post("/admin/backups", {})
    assert backup.status_code == 303

    assert env.post("/capacity/999999", {"standard_daily_hours": "8"}).status_code == 403
    assert env.post(f"/capacity/{john_id}", {"standard_daily_hours": ""}).status_code == 303
    assert env.post(f"/capacity/{john_id}", {"standard_daily_hours": "25"}).status_code == 422

    audit = env.client.get(
        "/audit",
        params={
            "start_date": "2026-12-31",
            "end_date": "2026-01-01",
            "entity_type": "user",
            "entity_id": "1",
            "action": "update",
            "actor_id": "1",
        },
    )
    assert audit.status_code == 200
    requests = env.client.get(
        "/audit",
        params={"tab": "requests", "path": "/admin", "status": "200", "actor_id": "1"},
    )
    assert requests.status_code == 200


def test_auth_and_common_edge_branches(env: Env) -> None:
    from starlette.requests import Request

    from app.routes.auth import _signed_in

    request = Request(
        {
            "type": "http",
            "headers": [],
            "session": {
                "user_id": 1,
                "session_started_at": "bad",
                "session_last_activity_at": "bad",
            },
        }
    )
    with env.sessions() as session:
        assert _signed_in(request, session) is None

    env.client.cookies.set("dt_signed_in", "1")
    login = env.client.get("/login?reason=expired")
    assert "session" in login.text.lower()
    env.client.cookies.delete("dt_signed_in")

    request = Request({"type": "http", "headers": [], "session": {"flash": {}}})
    flash(request, "message")
    assert request.session["flash"] == [{"level": "success", "message": "message"}]
    assert safe_page_int("0") == 1
    assert safe_page_int("abc", default=7) == 7
    with pytest.raises(DomainError):
        parse_date("not-a-date")


def test_entry_route_edge_branches(env: Env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert entry is not None
        entry_id = entry.id
        team = session.scalar(select(Team).where(Team.is_active.is_(True)))
        assert team is not None
        from app.services.daily_entries import entry_to_form, load_entry

        entry_form = entry_to_form(load_entry(session, entry_id))
        for work in entry_form["works"]:
            work["id"] = None
            for metric in work["metrics"]:
                metric["id"] = None
        works_json = json.dumps(entry_form["works"])

        other = User(
            username="no-team-user",
            display_name="No Team",
            account_status="active",
            is_active=True,
            version=1,
        )
        session.add(other)
        session.commit()
        assert _team_for(session, other).id == team.id
        for item in session.scalars(select(Team)):
            item.is_active = False
        session.commit()
        with pytest.raises(DomainError):
            _team_for(session, other)
        for item in session.scalars(select(Team)):
            item.is_active = True
        session.commit()

    env.login("john")
    assert env.client.get("/entries?status=submitted").status_code == 200
    assert env.client.get(f"/entries/{entry_id}?tab=bad").status_code == 200
    duplicate = env.post(
        "/entries",
        {
            "work_date": "2026-11-16",
            "job_function": "Automation Engineer",
            "standard_capacity_hours": "8",
            "works_json": works_json,
            "day_status": "completed_as_planned",
            "intent": "draft",
        },
    )
    assert duplicate.status_code == 303, duplicate.text
    copy = env.post(
        "/entries/copy",
        {"source_id": str(entry_id), "work_date": "2026-11-16"},
    )
    assert copy.status_code == 303
    bad_totals = env.post(
        "/entries/partials/totals",
        {
            "work_date": "2026-11-19",
            "job_function": "Automation Engineer",
            "standard_capacity_hours": "eight",
            "works_json": "[]",
            "day_status": "completed_as_planned",
        },
    )
    assert bad_totals.status_code == 200


def test_followup_and_raid_edge_branches(env: Env) -> None:
    project_id = _make_isolated_project(env)
    with env.sessions() as session:
        lead = session.scalar(select(User).where(User.username == "validation-lead"))
        assert lead is not None
        followup = FailureFollowUp(
            project_id=project_id,
            failure_summary="Isolated follow-up",
            affected_tests=1,
            failure_category="environment",
            root_cause_status="not_started",
            review_status="open",
            review_owner_id=lead.id,
            target_review_date=date(2026, 12, 31),
            target_review_time=__import__("datetime").time(17, 0),
            due_at=__import__("datetime").datetime(2026, 12, 31, 17, 0),
            priority="medium",
            created_by_id=lead.id,
        )
        risk = Risk(
            project_id=project_id,
            title="Isolated risk",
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
        session.add_all([followup, risk])
        session.commit()
        followup_id, risk_id = followup.id, risk.id

    env.login("engineer2")
    with env.sessions() as session:
        from app.models import Role

        user = session.scalar(select(User).where(User.username == "engineer2"))
        engineer_role = session.scalar(select(Role).where(Role.code == "engineer"))
        assert user is not None and engineer_role is not None
        user.roles = []
        session.commit()
    assert (
        env.client.get(
            "/followups?mine=yes&review_status=open&overdue=yes&project_id=1"
        ).status_code
        == 200
    )
    assert env.client.get("/followups/999999").status_code == 404
    assert env.client.get(f"/followups/{followup_id}").status_code == 403
    assert env.client.get("/raid").status_code == 403
    assert env.client.get("/raid/partials/action-links").status_code == 403
    assert env.client.get(f"/raid/new?kind=risks&project_id={project_id}").status_code == 403
    assert env.client.get("/raid/risks/999999").status_code == 404
    assert env.post(
        f"/raid/risks/{risk_id}",
        {"title": "x", "probability": "1", "impact": "1", "project_id": project_id},
    ).status_code in {403, 404}
    assert env.post(f"/raid/risks/{risk_id}/archive", {"archived": "yes"}).status_code in {403, 404}
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == "engineer2"))
        engineer_role = session.scalar(select(Role).where(Role.code == "engineer"))
        assert user is not None and engineer_role is not None
        user.roles = [engineer_role]
        session.commit()

    env.login("validation-lead")
    assert (
        env.client.get(
            "/raid?tab=risks&project_id=1&mine=yes&overdue=yes&open=no&status=open"
        ).status_code
        == 200
    )
    assert env.client.get("/raid/new?kind=actions&daily_entry_id=1").status_code == 200
    updated = env.post(
        f"/followups/{followup_id}",
        {
            "project_id": project_id,
            "failure_summary": "Isolated follow-up",
            "affected_tests": "1",
            "failure_category": "environment",
            "root_cause_status": "not_started",
            "review_status": "open",
            "review_owner_id": env.user_id("validation-lead"),
            "target_review_date": "2026-12-31",
            "priority": "medium",
            "resolution": "Coverage resolution",
        },
    )
    assert updated.status_code == 303


def test_notifications_read_all_flash(env: Env) -> None:
    env.login("john")
    response = env.post("/notifications/read-all", {})
    assert response.status_code == 303


def test_pagination_helpers_are_exercised(env: Env) -> None:
    from app.models import AuditEvent, FailureFollowUp

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        source = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        team = session.scalar(select(Team).where(Team.is_active.is_(True)))
        assert john is not None and source is not None and team is not None
        from app.services.daily_entries import copy_entry

        for offset in range(1, 22):
            copy_entry(
                session,
                None,
                john,
                source,
                date(2026, 10, offset),
                team.id,
            )
        lead = session.scalar(select(User).where(User.username == "validation-lead"))
        project = session.scalar(select(Project))
        assert lead is not None and project is not None
        for index in range(26):
            session.add(
                FailureFollowUp(
                    project_id=project.id,
                    failure_summary=f"Pagination follow-up {index}",
                    affected_tests=1,
                    failure_category="environment",
                    root_cause_status="not_started",
                    review_status="open",
                    review_owner_id=lead.id,
                    target_review_date=date(2026, 12, 31),
                    target_review_time=__import__("datetime").time(17, 0),
                    due_at=__import__("datetime").datetime(2026, 12, 31, 17, 0),
                    priority="medium",
                    created_by_id=lead.id,
                )
            )
        for index in range(51):
            session.add(
                AuditEvent(
                    occurred_at=datetime.now(UTC) - timedelta(minutes=index),
                    entity_type="project",
                    entity_id=1,
                    action="update",
                    correlation_id=f"pagination-{index}",
                )
            )
        session.commit()

    env.login("john")
    assert env.client.get("/entries").status_code == 200
    assert env.client.get("/entries?page=2&status=reviewed").status_code == 200
    env.login("validation-lead")
    assert (
        env.client.get(
            "/followups?mine=yes&review_status=open&overdue=yes&project_id=1"
        ).status_code
        == 200
    )
    assert env.client.get("/followups?page=2").status_code == 200
    assert (
        env.client.get(
            "/raid?tab=risks&project_id=1&mine=yes&overdue=yes&open=no&status=open"
        ).status_code
        == 200
    )
    env.login("admin1")
    assert (
        env.client.get("/audit?start_date=2026-01-01&end_date=2026-12-31&actor_id=1").status_code
        == 200
    )
    assert env.client.get("/audit?page=2").status_code == 200


def test_comments_authorization_and_unknown_targets(env: Env) -> None:
    from app.models import FailureFollowUp, Risk

    project_id = _make_isolated_project(env, "ISO2")
    with env.sessions() as session:
        lead = session.scalar(select(User).where(User.username == "validation-lead"))
        assert lead is not None
        followup = FailureFollowUp(
            project_id=project_id,
            failure_summary="Comment authorization follow-up",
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
        risk = Risk(
            project_id=project_id,
            title="Comment authorization risk",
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
        session.add_all([followup, risk])
        session.commit()
        followup_id, risk_id = followup.id, risk.id

    env.login("engineer2")
    # Active projects are accessible to all users by default.
    assert (
        env.post(
            f"/comments/followup/{followup_id}", {"body": "open note", "next": "/"}
        ).status_code
        == 303
    )
    assert (
        env.post(f"/comments/risk/{risk_id}", {"body": "open note", "next": "/"}).status_code == 303
    )
    assert env.post("/comments/not-a-kind/1", {"body": "nope", "next": "/"}).status_code == 404


def test_common_page_context_reraises_non_sign_in_http_errors(env, monkeypatch) -> None:
    from starlette.requests import Request

    from app.routes import common

    def raise_403(_request, _session):
        raise HTTPException(status_code=403, detail={"code": "forbidden"})

    monkeypatch.setattr(common, "current_actor", raise_403)
    with env.sessions() as session, pytest.raises(HTTPException) as error:
        common.page_context(Request({"type": "http", "headers": [], "session": {}}), session)
    assert error.value.status_code == 403


def test_project_forbidden_and_duplicate_onboarding(env: Env) -> None:
    project_id = _make_isolated_project(env, "ISO3")
    env.login("engineer2")
    # Active projects are accessible to all users with a role.
    assert env.client.get(f"/projects/{project_id}").status_code == 200
    with env.sessions() as session:
        from app.models import Role

        user = session.scalar(select(User).where(User.username == "engineer2"))
        role = session.scalar(select(Role).where(Role.code == "engineer"))
        assert user is not None and role is not None
        user.roles = []
        session.commit()
    assert env.client.get(f"/projects/{project_id}").status_code == 403
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == "engineer2"))
        role = session.scalar(select(Role).where(Role.code == "engineer"))
        assert user is not None and role is not None
        user.roles = [role]
        session.commit()

    env.login("admin1")
    page = env.client.get("/projects/onboard")
    token = __import__("tests.conftest", fromlist=["csrf"]).csrf(page.text)
    payload = {
        "csrf_token": token,
        "form_token": env.form_token("/projects/onboard"),
        "code": "DUP1",
        "name": "Duplicate",
        "start_date": "2026-01-01",
        "planned_end_date": "2026-12-31",
        "status": "active",
        "priority": "medium",
    }
    first = env.client.post("/projects/onboard", data=payload, follow_redirects=False)
    assert first.status_code == 303
    second = env.client.post("/projects/onboard", data=payload, follow_redirects=False)
    assert second.status_code == 303


def test_raid_forbidden_update_archive_and_duplicate(env: Env) -> None:
    project_id = _make_isolated_project(env, "ISO4")
    with env.sessions() as session:
        engineer = session.scalar(select(User).where(User.username == "engineer2"))
        lead = session.scalar(select(User).where(User.username == "validation-lead"))
        assert engineer is not None and lead is not None
        session.add(
            ProjectAssignment(
                project_id=project_id,
                user_id=engineer.id,
                project_role="engineer",
                allocation_bp=10000,
                start_date=date(2026, 1, 1),
            )
        )
        lead_risk = Risk(
            project_id=project_id,
            title="Lead owned risk",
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
        session.add(lead_risk)
        session.commit()
        lead_risk_id = lead_risk.id
    env.login("engineer2")
    page = env.client.get(f"/raid/new?kind=risks&project_id={project_id}")
    token = __import__("tests.conftest", fromlist=["csrf"]).csrf(page.text)
    payload = {
        "csrf_token": token,
        "form_token": env.form_token("/raid/risks"),
        "project_id": project_id,
        "title": "Raid duplicate",
        "probability": "1",
        "impact": "1",
        "identified_date": "2026-01-01",
        "status": "open",
    }
    first = env.client.post("/raid/risks", data=payload, follow_redirects=False)
    assert first.status_code == 303
    second = env.client.post("/raid/risks", data=payload, follow_redirects=False)
    assert second.status_code == 303
    update_body = {
        "csrf_token": token,
        "project_id": project_id,
        "title": "Raid duplicate changed",
        "probability": "1",
        "impact": "1",
        "identified_date": "2026-01-01",
        "status": "open",
    }
    assert (
        env.client.post(
            f"/raid/risks/{lead_risk_id}", data=update_body, follow_redirects=False
        ).status_code
        == 403
    )
    assert (
        env.client.post(
            f"/raid/risks/{lead_risk_id}/archive",
            data={"csrf_token": token, "archived": "yes"},
            follow_redirects=False,
        ).status_code
        == 403
    )


def test_notifications_read_all_with_unread(env: Env) -> None:
    from app.models import Notification

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        session.add(
            Notification(
                recipient_user_id=john.id,
                category="request",
                entity_type="user",
                entity_id=john.id,
                title="Coverage unread",
                summary="Coverage",
                link_url="/",
                is_read=False,
            )
        )
        session.commit()
    env.login("john")
    response = env.post("/notifications/read-all", {})
    assert response.status_code == 303
    with env.sessions() as session:
        assert (
            session.scalar(
                select(Notification.is_read).where(Notification.title == "Coverage unread")
            )
            is True
        )

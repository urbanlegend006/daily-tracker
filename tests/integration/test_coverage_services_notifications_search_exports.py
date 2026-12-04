from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import (
    DailyEntry,
    EntityComment,
    FailureFollowUp,
    Notification,
    Project,
    ProjectAssignment,
    ProjectWorkEntry,
    Risk,
    RoleRequest,
    Team,
    User,
)
from app.permissions.catalog import PERMISSIONS
from app.permissions.policy import Access
from app.services import exports, notifications, search
from tests.conftest import Env


def _user(env: Env, username: str) -> User:
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == username))
        assert user is not None
        return user


def _project(env: Env, code: str = "P1") -> Project:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == code))
        assert project is not None
        return project


def _all_access(env: Env, actor: User) -> Access:
    return Access(actor=actor, session=env.sessions(), scopes=dict.fromkeys(PERMISSIONS, "all"))


def test_sanitize_links_and_truncation() -> None:
    assert notifications.sanitize_link_url("") == "/"
    assert notifications.sanitize_link_url(" https://evil") == "/"
    assert notifications.sanitize_link_url("//evil") == "/"
    assert notifications.sanitize_link_url("/a\\b") == "/"
    assert notifications.sanitize_link_url("/entries/1") == "/entries/1"
    assert notifications.sanitize_link_url("/" + "x" * 400) == "/" + "x" * 299
    assert notifications._truncate("  a   b  ", 10) == "a b"
    assert notifications._truncate("abcdef", 4) == "abc…"
    assert notifications._truncate(None, 4) == ""


def test_recipient_resolvers_and_notify_filtering(env: Env) -> None:
    john = _user(env, "john")
    engineer2 = _user(env, "engineer2")
    with env.sessions() as session:
        admin_ids = notifications.active_admin_ids(session)
        assert len(admin_ids) == 2
        assert notifications.team_supervisor_ids(session, None) == []
        assert notifications.team_supervisor_ids(session, 999_999) == []
        team = session.scalar(select(Team).where(Team.code == "DEFAULT"))
        assert team is not None
        assert set(notifications.team_supervisor_ids(session, team.id)) == {
            team.lead_user_id,
            team.manager_user_id,
        }
        assert notifications.project_member_ids(session, 999_999) == []
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        assert project.engineering_lead_id in notifications.project_member_ids(session, project.id)

        inactive = User(
            username="inactive-user",
            display_name="Inactive",
            is_active=False,
            account_status="active",
        )
        system = User(
            username="system-user",
            display_name="System",
            is_system=True,
            account_status="active",
        )
        session.add_all([inactive, system])
        session.flush()
        count = notifications.notify_users(
            session,
            recipients=[john.id, engineer2.id, inactive.id, system.id, None, 999_999],
            actor=john,
            category="not-a-category",
            entity_type="e" * 100,
            entity_id=1,
            title="t" * 200,
            summary="s" * 400,
            link_url="//evil",
        )
        assert count == 1
        session.flush()
        note = session.scalar(
            select(Notification).where(Notification.recipient_user_id == engineer2.id)
        )
        assert note is not None
        assert note.category == "request" and note.link_url == "/"
        assert len(note.title) == 160 and note.title.endswith("…")
        assert len(note.summary) == 300 and note.summary.endswith("…")
        assert len(note.entity_type) == 64
        session.rollback()


def test_comment_targets_cover_missing_and_existing_entities(env: Env) -> None:
    with env.sessions() as session:
        assert notifications._comment_target(session, "unknown", 1) == ("Item", "/", [])
        assert notifications._comment_target(session, "daily_entry", 999_999) == (
            "Daily entry",
            "/",
            [],
        )
        entry = session.scalar(select(DailyEntry))
        assert entry is not None
        label, link, recipients = notifications._comment_target(session, "daily_entry", entry.id)
        assert label.startswith("Daily entry (") and link == f"/entries/{entry.id}#comments"
        assert entry.user_id in recipients

        assert notifications._comment_target(session, "project_work_entry", 999_999)[1] == "/"
        work = session.scalar(select(ProjectWorkEntry))
        assert work is not None
        label, link, recipients = notifications._comment_target(
            session, "project_work_entry", work.id
        )
        assert label.startswith("Task '") and link == f"/entries/{work.daily_entry_id}#comments"
        assert entry.user_id in recipients

        assert notifications._comment_target(session, "project", 999_999) == (
            "Project",
            "/projects",
            [],
        )
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        _, link, recipients = notifications._comment_target(session, "project", project.id)
        assert link == f"/projects/{project.id}?tab=comments" and recipients

        assert notifications._comment_target(session, "followup", 999_999) == (
            "Follow-up",
            "/followups",
            [],
        )
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None
        _, link, recipients = notifications._comment_target(session, "followup", followup.id)
        assert link == f"/followups/{followup.id}#comments" and recipients

        for entity in ("risk", "blocker", "dependency", "action_item"):
            assert notifications._comment_target(session, entity, 999_999)[1] == "/raid"


def test_comment_reply_notifies_parent_author(env: Env) -> None:
    john = _user(env, "john")
    engineer2 = _user(env, "engineer2")
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry))
        assert entry is not None
        parent = EntityComment(
            entity_type="daily_entry",
            entity_id=entry.id,
            author_id=john.id,
            body="Parent comment",
        )
        session.add(parent)
        session.flush()
        reply = EntityComment(
            entity_type="daily_entry",
            entity_id=entry.id,
            parent_id=parent.id,
            author_id=john.id,
            body="Follow up from John",
        )
        session.add(reply)
        session.flush()
        count = notifications.notify_comment(session, engineer2, reply)
        assert count >= 1
        session.flush()
        note = session.scalar(
            select(Notification).where(
                Notification.recipient_user_id == john.id,
                Notification.category == "reply",
            )
        )
        assert note is not None and "replied on" in note.title
        session.rollback()


def test_followup_raid_entry_and_project_notifications(env: Env) -> None:
    manager = _user(env, "manager")
    john = _user(env, "john")
    engineer2 = _user(env, "engineer2")
    project = _project(env)
    with env.sessions() as session:
        followup = session.scalar(select(FailureFollowUp))
        entry = session.scalar(select(DailyEntry))
        assignment = session.scalar(select(ProjectAssignment))
        assert followup is not None and entry is not None and assignment is not None

        assert notifications.notify_followup(session, manager, followup, created=True) >= 1
        assert notifications.notify_followup(session, manager, followup, created=False) >= 1

        risk = Risk(
            project_id=project.id,
            title="Delivery risk",
            category="schedule",
            probability=3,
            impact=3,
            risk_score=9,
            severity="medium",
            status="open",
            identified_date=date(2026, 1, 1),
            owner_id=john.id,
            created_by_id=john.id,
        )
        session.add(risk)
        session.flush()
        assert notifications.notify_raid(session, manager, "risk", risk, created=True) >= 1
        assert notifications.notify_raid(session, manager, "risk", risk, created=False) >= 1
        assert notifications.notify_raid(session, manager, "unknown", risk, created=True) >= 1

        own_activity = notifications.notify_entry_activity(session, john, entry, action="submit")
        assert own_activity >= 1
        assert notifications.notify_entry_activity(session, engineer2, entry, action="update") >= 1
        assert (
            notifications.notify_entry_transition(
                session, manager, entry, action="review", reason=None
            )
            >= 1
        )
        assert (
            notifications.notify_entry_transition(
                session, manager, entry, action="unlock", reason="Reopening."
            )
            >= 1
        )
        assert notifications.notify_project_change(session, manager, project, action="updated") >= 1
        assert (
            notifications.notify_assignment_change(
                session, manager, project, assignment, created=True
            )
            >= 1
        )

        role_request = RoleRequest(
            code="temp_role",
            name="Temporary role",
            description=None,
            requested_permissions={},
            requested_by_id=manager.id,
        )
        session.add(role_request)
        session.flush()
        assert (
            notifications.notify_role_request(session, manager, role_request, outcome="requested")
            == 2
        )
        assert (
            notifications.notify_role_request(session, john, role_request, outcome="approved") == 1
        )
        session.rollback()


def test_notification_listing_and_read_state(env: Env) -> None:
    john = _user(env, "john")
    engineer2 = _user(env, "engineer2")
    with env.sessions() as session:
        for category in ("comment", "reply", "followup", "raid", "daily_entry", "project"):
            notifications.notify_users(
                session,
                recipients=[john.id],
                actor=None,
                category=category,
                entity_type="thing",
                entity_id=1,
                title=f"{category} title",
                summary="body",
            )
        session.flush()
        assert notifications.unread_count(session, john.id) == 6
        comments, total = notifications.list_notifications(
            session, john.id, category="comments", unread_only=True, limit=1
        )
        assert total == 2 and len(comments) == 1
        feedback, feedback_total = notifications.list_notifications(
            session, john.id, category="feedback"
        )
        assert feedback_total == 2 and feedback
        activity, activity_total = notifications.list_notifications(
            session, john.id, category="activity"
        )
        assert activity_total == 2 and activity
        exact, exact_total = notifications.list_notifications(
            session, john.id, category="raid", offset=0, limit=50
        )
        assert exact_total == 1 and exact[0].category == "raid"

        first = comments[0]
        assert notifications.mark_read(session, engineer2.id, first.id) is None
        read = notifications.mark_read(session, john.id, first.id)
        assert read is not None and read.is_read is True
        assert notifications.mark_read(session, john.id, first.id) is read
        assert notifications.mark_all_read(session, john.id) == 5
        assert notifications.unread_count(session, john.id) == 0
        session.rollback()


def test_search_filters_parse_defaults_and_errors(env: Env) -> None:
    with env.sessions() as session:
        assert session is not None
        parsed = search.ActivityFilters.from_params(
            {
                "page": "-2",
                "page_size": "999",
                "sort": "unknown",
                "has_risk": "yes",
                "has_blocker": "0",
                "work_date": "",
                "job_function": "",
            }
        )
        assert parsed.page == 1 and parsed.page_size == 25 and parsed.sort == "-date"
        assert parsed.has_risk is True and parsed.has_blocker is False
        assert parsed.as_params()["has_risk"] == "yes"
        assert "work_date" not in parsed.as_params()
        with pytest.raises(DomainError):
            search.ActivityFilters.from_params({"user_id": "abc"})
        with pytest.raises(DomainError):
            search.ActivityFilters.from_params({"start_date": "not-a-date"})
        with pytest.raises(DomainError):
            search.ActivityFilters.from_params(
                {"start_date": "2026-02-01", "end_date": "2026-01-01"}
            )
        with pytest.raises(DomainError):
            search.ActivityFilters.from_params(
                {"work_date": "2026-01-01", "start_date": "2026-01-01"}
            )
        assert not search._int(None) and not search._date("") and not search._flag("")

        filters = search.ActivityFilters(
            project_id=1,
            phase_id=2,
            activity_type_id=3,
            work_status="completed",
            has_risk=True,
            has_blocker=False,
            testing_category_id=4,
            execution_type="manual",
        )
        assert len(filters.work_conditions()) == 7
        assert len(filters.metric_conditions()) == 2


def test_search_results_pagination_and_followups(env: Env) -> None:
    john = _user(env, "john")
    with env.sessions() as session:
        access = Access(
            actor=john,
            session=session,
            scopes={"entry.view": "own", "project.view": "project"},
        )
        page = search.search_entries(session, search.ActivityFilters(), access)
        assert page.total == 1 and page.pages == 1
        assert not page.has_previous and not page.has_next
        second = search.search_entries(
            session, search.ActivityFilters(page=2, page_size=10), access
        )
        assert second.items == [] and second.has_previous
        assert search.Page([], 0, 1, 10).pages == 1

        entry = session.scalar(select(DailyEntry))
        assert entry is not None
        grouped = search.followups_by_entry(session, [entry.id])
        assert len(grouped[entry.id]) == 1
        assert search.followups_by_entry(session, []) == {}
        assert search.followups_by_entry(session, [999_999]) == {999_999: []}


def test_export_cell_helpers_and_range_errors(env: Env) -> None:
    assert exports.cell(None) == ""
    assert exports.hours(None) == ""
    assert exports.hours(90) == "1.5"
    assert exports.pct_bp(5050) == "50.5"
    assert exports.cell(Decimal("NaN")) == ""
    text = "".join(exports.stream_csv(["a"], []))
    assert text == "\ufeffa\r\n"
    with env.sessions() as session:
        with pytest.raises(DomainError):
            exports._range(
                search.ActivityFilters(start_date=date(2026, 2, 1), end_date=date(2026, 1, 1)),
                session,
            )
        with pytest.raises(DomainError):
            exports._range(
                search.ActivityFilters(start_date=date(2000, 1, 1), end_date=date(2026, 1, 1)),
                session,
            )
        start, end = exports._range(search.ActivityFilters(), session)
        assert start <= end


def test_export_invalid_dataset_permission_and_all_datasets(env: Env) -> None:
    manager = _user(env, "manager")
    with env.sessions() as session:
        manager = session.get(User, manager.id)
        access = Access(actor=manager, session=session, scopes={})
        with pytest.raises(DomainError) as unknown:
            exports.export(session, access, "not-a-dataset", search.ActivityFilters())
        assert unknown.value.status_code == 404
        with pytest.raises(HTTPException):
            list(exports.export(session, access, "daily-activity", search.ActivityFilters()))

        full = Access(
            actor=manager,
            session=session,
            scopes=dict.fromkeys(PERMISSIONS, "all"),
        )
        filters = search.ActivityFilters(start_date=date(2026, 11, 1), end_date=date(2026, 11, 30))
        for name, spec in exports.DATASETS.items():
            text = "".join(exports.export(session, full, name, filters))
            assert text.startswith("\ufeff")
            header = text.lstrip("\ufeff").split("\r\n", 1)[0].split(",")
            assert header == spec.header, name


def test_export_empty_dataset_has_header_only(env: Env) -> None:
    engineer2 = _user(env, "engineer2")
    with env.sessions() as session:
        access = Access(
            actor=engineer2,
            session=session,
            scopes={"report.export": "own", "entry.view": "own", "project.view": "project"},
        )
        text = "".join(
            exports.export(
                session,
                access,
                "daily-activity",
                search.ActivityFilters(start_date=date(2026, 11, 1), end_date=date(2026, 11, 30)),
            )
        )
        assert text.lstrip("\ufeff").strip() == ",".join(exports.DAILY_HEADER)

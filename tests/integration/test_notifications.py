from datetime import date, timedelta

from sqlalchemy import select

from app.models import DailyEntry, EntityComment, Notification, Project, RoleRequest, User
from tests.conftest import Env


def test_comment_and_reply_notifications(env: Env) -> None:
    with env.sessions() as session:
        entry = session.scalar(
            select(DailyEntry)
            .join(User, User.id == DailyEntry.user_id)
            .where(User.username == "john", DailyEntry.status == "submitted")
        )
        assert entry is not None
        entry_id = entry.id
        work_id = entry.works[0].id
        john_id = entry.user_id

    # Teammate posts a comment on John's task entry -> John receives a comment notification.
    eng2_id = env.login("engineer2")
    res = env.post(
        f"/comments/project_work_entry/{work_id}",
        {"body": "Please check the retry count in this test run.", "next": f"/entries/{entry_id}"},
    )
    assert res.status_code == 303

    with env.sessions() as session:
        parent = session.scalar(
            select(EntityComment).where(
                EntityComment.entity_type == "project_work_entry",
                EntityComment.entity_id == work_id,
            )
        )
        assert parent is not None
        parent_id = parent.id
        john_notif = session.scalar(
            select(Notification).where(
                Notification.recipient_user_id == john_id,
                Notification.category == "comment",
            )
        )
        assert john_notif is not None
        assert "retry count" in john_notif.summary
        assert f"/entries/{entry_id}#comments" == john_notif.link_url
        assert (
            session.scalar(
                select(Notification).where(
                    Notification.recipient_user_id == eng2_id,
                    Notification.entity_id == work_id,
                    Notification.category == "comment",
                )
            )
            is None
        )

    # John signs in and sees the unread badge + dropdown item next to username.
    env.login("john")
    home = env.client.get("/")
    assert home.status_code == 200
    assert 'id="notification-bell-btn"' in home.text

    dropdown = env.client.get("/notifications/dropdown")
    assert dropdown.status_code == 200
    assert "commented on Task" in dropdown.text
    assert "Please check the retry count" in dropdown.text

    # John replies to the comment -> engineer2 gets a reply notification.
    reply_res = env.post(
        f"/comments/project_work_entry/{work_id}",
        {
            "body": "Good catch, updated the retry threshold.",
            "parent_id": str(parent_id),
            "next": f"/entries/{entry_id}",
        },
    )
    assert reply_res.status_code == 303

    with env.sessions() as session:
        reply_notif = session.scalar(
            select(Notification).where(
                Notification.recipient_user_id == eng2_id,
                Notification.category == "reply",
            )
        )
        assert reply_notif is not None
        assert "replied on Task" in reply_notif.title
        assert "updated the retry threshold" in reply_notif.summary


def test_followup_and_role_request_notifications(env: Env) -> None:
    john_id = env.user_id("john")
    manager_id = env.login("manager")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project_id = project.id

    fu_res = env.post(
        "/followups",
        {
            "project_id": str(project_id),
            "failure_summary": "Flaky auth token refresh in CI",
            "affected_tests": "2",
            "failure_category": "environment",
            "root_cause_status": "under_investigation",
            "review_status": "open",
            "review_owner_id": str(john_id),
            "target_review_date": (date.today() + timedelta(days=1)).isoformat(),
            "priority": "high",
        },
    )
    assert fu_res.status_code == 303

    role_res = env.post(
        "/roles/request",
        {
            "name": "Bell Reviewer",
            "code": "bell_reviewer",
            "description": "Reviewer role for notifications test",
            "scope_project.view": "all",
        },
    )
    assert role_res.status_code == 303

    with env.sessions() as session:
        req = session.scalar(select(RoleRequest).where(RoleRequest.code == "bell_reviewer"))
        assert req is not None
        req_id = req.id
        fu_notif = session.scalar(
            select(Notification).where(
                Notification.recipient_user_id == john_id,
                Notification.category == "followup",
            )
        )
        assert fu_notif is not None
        assert "Flaky auth token refresh in CI" in fu_notif.summary

    admin_id = env.login("admin1")
    with env.sessions() as session:
        admin_notif = session.scalar(
            select(Notification).where(
                Notification.recipient_user_id == admin_id,
                Notification.category == "request",
                Notification.entity_type == "role_request",
                Notification.entity_id == req_id,
            )
        )
        assert admin_notif is not None
        assert admin_notif.link_url == "/admin/roles"

    approve_res = env.post(f"/admin/role-requests/{req_id}/approve", {"review_notes": "Approved"})
    assert approve_res.status_code == 303

    with env.sessions() as session:
        mgr_notif = session.scalar(
            select(Notification).where(
                Notification.recipient_user_id == manager_id,
                Notification.category == "request",
                Notification.entity_id == req_id,
            )
        )
        assert mgr_notif is not None
        assert "approved" in mgr_notif.title


def test_notification_mark_read_open_and_isolation(env: Env) -> None:
    john_id = env.user_id("john")
    env.login("engineer2")
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john_id))
        assert entry is not None
        entry_id = entry.id

    env.post(
        f"/comments/daily_entry/{entry_id}",
        {"body": "First note for John.", "next": f"/entries/{entry_id}"},
    )
    env.post(
        f"/comments/daily_entry/{entry_id}",
        {"body": "Second note for John.", "next": f"/entries/{entry_id}"},
    )

    with env.sessions() as session:
        john_notifs = list(
            session.scalars(
                select(Notification)
                .where(Notification.recipient_user_id == john_id)
                .order_by(Notification.id.asc())
            ).all()
        )
        assert len(john_notifs) >= 2
        first_id = john_notifs[0].id
        second_id = john_notifs[1].id

    # Engineer2 cannot mark John's notification as read
    eng2_attempt = env.post(f"/notifications/{first_id}/read", {})
    assert eng2_attempt.status_code == 303
    with env.sessions() as session:
        first_after_other = session.get(Notification, first_id)
        assert first_after_other is not None and first_after_other.is_read is False

    # John views inbox with filters
    env.login("john")
    inbox = env.client.get("/notifications?filter=comments")
    assert inbox.status_code == 200
    assert "First note for John." in inbox.text

    # Open marks notification read and redirects to target URL
    opened = env.post(f"/notifications/{first_id}/open", {})
    assert opened.status_code == 303
    assert opened.headers["location"] == f"/entries/{entry_id}#comments"
    with env.sessions() as session:
        refreshed_first = session.get(Notification, first_id)
        assert refreshed_first is not None and refreshed_first.is_read is True

    # HTMX read updates dropdown + OOB badge
    hx_read = env.post(
        f"/notifications/{second_id}/read",
        {},
        headers={"HX-Request": "true", "HX-Target": "notifications-dropdown-body"},
    )
    assert hx_read.status_code == 200
    assert 'id="nav-bell-badge"' in hx_read.text

    # Mark all remaining notifications read
    read_all = env.post("/notifications/read-all", {"next": "/notifications"})
    assert read_all.status_code == 303
    badge = env.client.get("/notifications/badge")
    assert badge.status_code == 200
    assert "d-none" in badge.text

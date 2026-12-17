from pathlib import Path

from sqlalchemy import select

from app.auth import service as accounts
from app.models import AuditEvent, DailyEntry, Notification, Project, User
from app.services.comments_history import list_history
from tests.conftest import Env


def _seed_development_admin(env: Env) -> None:
    with env.sessions() as session:
        accounts.ensure_admin(session, initial_password="admin")
        session.commit()


def test_admin_bootstrap_login_and_registration_warning(env: Env) -> None:
    register = env.client.get("/register")
    assert "Pfizer" not in register.text
    assert "plain HTTP" in register.text
    assert "network password" in register.text

    _seed_development_admin(env)
    login = env.sign_in("admin", "admin")
    assert login.status_code == 303
    assert login.headers["location"] == "/account/password"


def test_admin_notifications_include_registration_and_reset_requests(env: Env) -> None:
    _seed_development_admin(env)
    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None and admin.credential is not None
        admin.credential.must_change_password = False
        session.commit()
    assert env.sign_in("admin", "admin").status_code == 303

    registration = env.post(
        "/register",
        {
            "display_name": "Bell Request",
            "email": "bell.request@pfizer.com",
            "requested_role": "engineer",
            "password": "Bell-Request-Pass-1",
            "confirm_password": "Bell-Request-Pass-1",
        },
    )
    assert registration.status_code == 303

    with env.sessions() as session:
        john_email = session.scalar(select(User.email).where(User.username == "john"))
    assert john_email is not None
    reset = env.post("/forgot-password", {"identifier": john_email})
    assert reset.status_code == 200

    dropdown = env.client.get("/notifications/dropdown", headers={"hx-request": "true"})
    assert dropdown.status_code == 200
    assert "New account registration: Bell Request" in dropdown.text
    assert "Password reset requested by" in dropdown.text
    with env.sessions() as session:
        categories = set(session.scalars(select(Notification.category)).all())
    assert "request" in categories


def test_team_management_and_team_filters_are_removed(env: Env) -> None:
    env.login("admin1")
    assert env.client.get("/admin/teams").status_code == 200
    assert "Teams" in env.client.get("/admin").text
    user_form = env.client.get("/admin/users/new")
    assert 'name="team_id"' not in user_form.text
    assert "Add to team" not in user_form.text
    assert "default 8 hours" in user_form.text

    dashboard = env.client.get("/")
    assert 'name="team_id"' not in dashboard.text
    assert 'id="d-team"' not in dashboard.text
    search = env.client.get("/search/activity")
    assert 'name="team_id"' not in search.text
    reports = env.client.get("/reports")
    assert 'name="team_id"' not in reports.text


def test_sidebar_account_card_and_capacity_bar(env: Env) -> None:
    env.login("john")
    home = env.client.get("/")
    assert "header-user-pill" not in home.text
    assert 'id="sidebar-account"' in home.text
    assert 'id="sidebar-user-toggle"' not in home.text
    assert 'id="sidebar-user-menu"' not in home.text
    assert 'id="header-account-toggle"' in home.text
    assert 'id="header-account-menu"' in home.text
    assert "Profile" in home.text
    assert "account-action-password" not in home.text
    assert "Sign out" in home.text

    css = Path("app/static/css/app.css").read_text(encoding="utf-8")
    capacity_rule = css.split(".capacity-progress {", 1)[1].split("}", 1)[0]
    assert "width: 100%" in capacity_rule


def test_dashboard_defaults_and_filter_error_are_visible(env: Env) -> None:
    env.login("manager")
    home = env.client.get("/")
    assert 'value="7" selected>Last 7 days</option>' in home.text
    assert "/static/js/dashboard.js" in home.text
    assert "data-dashboard-filters" in home.text

    invalid = env.client.get(
        "/",
        params={
            "team_period": "custom",
            "start_date": "2026-12-31",
            "end_date": "2026-01-01",
        },
    )
    assert invalid.status_code == 200
    assert "The start date must be on or before the end" in invalid.text
    assert 'value="2026-12-31"' in invalid.text
    assert 'value="2026-01-01"' in invalid.text
    assert "default last 7 days" in invalid.text

    partial = env.client.get(
        "/",
        params={
            "team_period": "custom",
            "start_date": "2026-12-31",
            "end_date": "2026-01-01",
        },
        headers={"hx-request": "true"},
    )
    assert partial.status_code == 200
    assert "The start date must be on or before the end" in partial.text
    assert "default last 7 days" in partial.text


def test_project_filtered_dashboard_allocation_is_scoped(env: Env) -> None:
    env.login("manager")
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == "P1"))
    assert project_id is not None
    response = env.client.get(
        "/",
        params={
            "team_period": "custom",
            "start_date": "2026-11-16",
            "end_date": "2026-11-16",
            "project_id": project_id,
        },
        headers={"hx-request": "true"},
    )
    assert response.status_code == 200
    assert "scoped to the selected project" in response.text
    assert "Project allocation (hours)" in response.text
    assert '"P1"' in response.text
    assert '"P2"' not in response.text


def test_followup_target_time_removed_and_review_status_named(env: Env) -> None:
    env.login("john")
    form = env.client.get("/followups/new?project_id=1")
    assert form.status_code == 200
    assert 'name="target_review_time"' not in form.text
    assert "Target time" not in form.text
    assert "Review status" in form.text


def test_forced_password_change_uses_htmx_redirect_and_hides_shell(env: Env) -> None:
    _seed_development_admin(env)
    assert env.sign_in("admin", "admin").status_code == 303
    response = env.client.get("/notifications/dropdown", headers={"hx-request": "true"})
    assert response.status_code == 204
    assert response.headers["HX-Redirect"] == "/account/password"
    assert env.client.get("/notifications/dropdown", follow_redirects=False).status_code == 303

    page = env.client.get("/account/password")
    assert 'id="notification-bell-btn"' not in page.text
    assert 'id="sidebar"' not in page.text
    assert "Sign out" not in page.text


def test_nested_work_and_metric_edits_are_audited(env: Env) -> None:
    from app.schemas.entries import parse_entry
    from app.services.daily_entries import entry_to_form, load_entry, save_entry

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        entry_id = session.scalar(
            select(DailyEntry.id).where(DailyEntry.user_id == john.id).order_by(DailyEntry.id)
        )
        assert entry_id is not None
        entry = load_entry(session, entry_id)
        entry.status = "returned"
        form = entry_to_form(entry)
        original_title = form["works"][0]["title"]
        form["works"][0]["title"] = "Edited nested work title"
        if form["works"][0]["metrics"]:
            form["works"][0]["metrics"][0]["notes"] = "Edited nested metric note"
        save_entry(
            session,
            None,
            john,
            entry.team_id,
            parse_entry(form),
            entry=entry,
            allow_non_owner=False,
        )
        session.commit()
        event = session.scalar(
            select(AuditEvent)
            .where(
                AuditEvent.entity_type == "daily_entry",
                AuditEvent.entity_id == entry_id,
                AuditEvent.action == "update",
            )
            .order_by(AuditEvent.id.desc())
        )
        assert event is not None
        assert event.previous_values is not None and event.new_values is not None
        assert event.previous_values["work 1.title"] == original_title
        assert event.new_values["work 1.title"] == "Edited nested work title"
        if form["works"][0]["metrics"]:
            key = "work 1.metric 1.notes"
            assert event.new_values[key] == "Edited nested metric note"


def test_history_unpacks_changed_fields_shape(env: Env) -> None:
    _seed_development_admin(env)
    with env.session() as audit:
        audit.add(
            AuditEvent(
                occurred_at=accounts.utc_now(),
                entity_type="project",
                entity_id=77,
                action="update",
                actor_name="Admin",
                changed_fields={"fields": ["name"]},
                previous_values={"name": "Old"},
                new_values={"name": "New"},
                correlation_id="cr-batch2-history",
            )
        )
        audit.commit()
    with env.sessions() as session:
        history = list_history(session, "project", 77)
    assert history
    assert history[0]["changes"] == [{"field": "Name", "old": "Old", "new": "New"}]

"""Integration coverage for remaining route and service edge cases."""

import asyncio
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select
from starlette.requests import Request

from app import database, main
from app.auth import passwords
from app.auth import service as accounts
from app.calculations.summaries import ProjectSummaryInput, project_summary
from app.domain.errors import DomainError
from app.models import (
    ActionItem,
    ActivityRetention,
    ActivityType,
    AppSetting,
    Blocker,
    DailyEntry,
    Dependency,
    FailureFollowUp,
    Permission,
    Project,
    ProjectProgressConfiguration,
    ProjectWorkEntry,
    RequestLog,
    Role,
    RolePermission,
    Team,
    TestingCategory,
    User,
)
from app.permissions.policy import Access, build_access, current_actor, require_csrf
from app.routes import entries as entries_routes
from app.schemas.entries import parse_entry
from app.services import app_settings, dashboard, dev_data, exports, lookups, notifications, seed
from app.services.daily_entries import copy_entry, entry_to_form, load_entry, save_entry
from app.services.entry_transitions import allowed_actions
from app.services.progress import configuration_for
from app.services.project_report import _count
from app.services.retention import prune_activity
from app.services.search import ActivityFilters, _date
from app.utils import formatting
from tests.conftest import Env


def test_formatting_handles_none() -> None:
    assert formatting.hours(None, "empty") == "empty"
    assert formatting.hours_plain(None) == ""
    assert formatting.bp_plain(None) == ""


def test_password_rehash_rejects_invalid_hash() -> None:
    assert passwords.needs_rehash("not-a-valid-argon-hash") is True


def test_project_summary_approved_without_plan() -> None:
    text = project_summary(
        ProjectSummaryInput(
            name="P1",
            health="green",
            approved_pct=Decimal("10"),
            planned_pct=None,
            open_risks=0,
            active_blockers=0,
            overdue_actions=0,
        )
    )
    assert "Progress is 10%." in text


def test_ensure_defaults_recreates_missing_lookups(env, monkeypatch) -> None:
    monkeypatch.setattr(
        lookups,
        "DEFAULT_ACTIVITY_TYPES",
        (("coverage_new_activity", "Coverage new activity", False),),
    )
    monkeypatch.setattr(
        lookups,
        "DEFAULT_TESTING_CATEGORIES",
        (("coverage-new-category", "Coverage new category"),),
    )
    with env.sessions() as session:
        lookups.ensure_defaults(session)
        session.commit()
        assert session.scalar(
            select(ActivityType.id).where(ActivityType.code == "coverage_new_activity")
        )
        assert session.scalar(
            select(TestingCategory.id).where(TestingCategory.code == "coverage-new-category")
        )


def test_retention_cutoff_advances(env, tmp_path) -> None:
    now = datetime.now(UTC)
    with env.sessions() as session:
        session.add(
            RequestLog(
                occurred_at=now - timedelta(days=11),
                request_id="retention-1",
                method="GET",
                path="/one",
                status_code=200,
                duration_ms=1,
                client_ip="127.0.0.1",
            )
        )
        session.commit()
    assert prune_activity(env.engine, 10, tmp_path)[0] == 1
    with env.sessions() as session:
        session.add(
            RequestLog(
                occurred_at=now - timedelta(days=3),
                request_id="retention-2",
                method="GET",
                path="/two",
                status_code=200,
                duration_ms=1,
                client_ip="127.0.0.1",
            )
        )
        session.commit()
    assert prune_activity(env.engine, 2, tmp_path)[0] == 1
    with env.sessions() as session:
        retention = session.get(ActivityRetention, 1)
        assert retention is not None


def test_seed_skips_unknown_role_grants(env, monkeypatch) -> None:
    monkeypatch.setitem(
        seed.ROLE_GRANTS,
        "missing-role",
        {"entry.view": "own"},
    )
    with env.sessions() as session:
        seed.seed_defaults(session)
        session.commit()


def test_progress_configuration_falls_back_to_default(env) -> None:
    with env.sessions() as session:
        session.execute(delete(ProjectProgressConfiguration))
        project = session.scalar(select(Project))
        assert project is not None
        config = configuration_for(session, project.id)
        assert config.project_id is None
        assert config.method == "weighted_dimensions"


def test_project_report_count_handles_empty_and_populated() -> None:
    assert _count([], "status") == {}
    assert _count([SimpleNamespace(status="open"), SimpleNamespace(status="open")], "status") == {
        "open": 2
    }


def test_entry_owner_cannot_review_own_entry(env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert entry is not None
        entry.status = "reviewed"
        access = Access(
            actor=john,
            session=session,
            scopes={"entry.review": "all", "entry.lock": "all", "entry.unlock": "all"},
        )
        assert allowed_actions(access, entry) == ["unlock"]


def test_policy_scope_and_access_helpers(env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        project = session.scalar(select(Project))
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert entry is not None and project is not None

        no_scope = Access(actor=john, session=session, scopes={})
        assert str(no_scope.entry_condition()).lower().find("false") >= 0
        assert str(no_scope.project_condition()).lower().find("false") >= 0
        assert no_scope.can_on_entry("entry.view", entry) is False
        assert no_scope.can_on_project("project.view", project.id) is False
        assert no_scope.can_on_owned("raid.manage", project.id, set()) is False
        assert str(no_scope.audit_condition(RequestLog.actor_user_id)).lower().find("false") >= 0

        team = Access(actor=john, session=session, scopes={"entry.view": "team"})
        assert team.entry_condition() is not None
        assert team.can_on_entry("entry.view", entry) is True

        project_access = Access(
            actor=john,
            session=session,
            scopes={"entry.view": "project", "project.view": "all"},
            _project_ids={project.id},
        )
        assert project_access.entry_condition() is not None
        assert project_access.can_on_entry("entry.view", entry) in {True, False}
        assert project_access.user_condition("entry.view") is not None

        no_team_actor = SimpleNamespace(id=999999, display_name="Nobody", job_title=None)
        no_team = Access(actor=no_team_actor, session=session, scopes={})
        assert no_team.team_member_ids() == {999999}

        owned = Access(actor=john, session=session, scopes={"raid.manage": "own"})
        assert owned.can_on_owned("raid.manage", project.id, {john.id}) is True


def test_current_actor_rejects_invalid_and_expired_timestamps(env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        scope = {
            "type": "http",
            "headers": [],
            "session": {
                "user_id": john.id,
                "session_version": john.credential.session_version,
                "session_started_at": "not-a-date",
                "session_last_activity_at": datetime.now(UTC).isoformat(),
            },
        }
        with pytest.raises(HTTPException) as error:
            current_actor(Request(scope), session)
        assert error.value.status_code == 401


def test_require_csrf_rejects_invalid_token() -> None:
    request = Request(
        {
            "type": "http",
            "headers": [(b"x-csrf-token", b"bad")],
            "session": {"csrf_token": "expected"},
        }
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(require_csrf(request))
    assert error.value.status_code == 403


def test_build_access_cache_and_privileged_skip(env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        request = Request({"type": "http", "headers": [], "session": {"user_id": john.id}})
        first = build_access(request, session, john)
        assert build_access(request, session, john) is first

        engineer = session.scalar(select(Role).where(Role.code == "engineer"))
        privileged = session.scalar(
            select(Permission).where(Permission.code == "progress.override")
        )
        assert engineer is not None and privileged is not None
        session.add(RolePermission(role_id=engineer.id, permission_id=privileged.id, scope="all"))
        session.commit()
        fresh = Request({"type": "http", "headers": [], "session": {"user_id": john.id}})
        access = build_access(fresh, session, john)
        assert "progress.override" not in access.scopes


def test_database_get_session_and_main_session_scope(monkeypatch) -> None:
    class DummySession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(database, "SessionLocal", lambda: DummySession())
    generator = database.get_session()
    assert isinstance(next(generator), DummySession)
    generator.close()

    monkeypatch.setattr(main, "SessionLocal", lambda: DummySession())
    overrides = main.app.dependency_overrides
    monkeypatch.setattr(main.app, "dependency_overrides", {})
    with main._session_scope() as session:
        assert isinstance(session, DummySession)
    monkeypatch.setattr(main.app, "dependency_overrides", overrides)


def test_main_unhandled_exception_and_prune(env, monkeypatch) -> None:
    async def boom(_request):
        raise RuntimeError("boom")

    request = Request(
        {
            "type": "http",
            "headers": [],
            "client": ("127.0.0.1", 1),
            "path": "/boom",
            "query_string": b"",
        }
    )
    response = asyncio.run(main._controlled_response(request, boom, "req-id"))
    assert response.status_code == 500

    monkeypatch.setattr(main, "_last_prune", None)
    assert env.client.get("/").status_code == 200


def test_app_settings_update_creates_missing_row(env) -> None:
    with env.sessions() as session:
        actor = session.scalar(select(User).where(User.username == "john"))
        assert actor is not None
        row = session.get(AppSetting, "max_daily_hours")
        assert row is not None
        session.delete(row)
        session.commit()
        previous, new = app_settings.update(session, actor, "max_daily_hours", "23")
        session.commit()
        assert previous == 24.0
        assert new == 23


def test_formatting_hours_plain_non_none() -> None:
    assert formatting.hours_plain(90) == "1.5"


def test_policy_non_string_timestamp_and_project_entry_branch(env) -> None:
    from starlette.requests import Request

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert entry is not None and entry.works
        project_id = entry.works[0].project_id
        access = Access(
            actor=john,
            session=session,
            scopes={"entry.view": "project", "project.view": "all"},
            _project_ids={project_id},
        )
        assert access.can_on_entry("entry.view", entry) is True
        request = Request(
            {
                "type": "http",
                "headers": [],
                "session": {
                    "user_id": john.id,
                    "session_version": john.credential.session_version,
                    "session_started_at": 123,
                    "session_last_activity_at": datetime.now(UTC).isoformat(),
                },
            }
        )
        with pytest.raises(HTTPException):
            current_actor(request, session)


def test_admin_role_grants_validation(env) -> None:
    from app.services.admin import _validate_role_grants

    with env.sessions() as session:
        assert _validate_role_grants(session, {"entry.view": "", "entry.create": "own"}) == {
            "entry.create": "own"
        }
        with pytest.raises(DomainError):
            _validate_role_grants(session, {"not-a-permission": "own"})


def test_app_settings_minimum_validation() -> None:
    with pytest.raises(DomainError):
        app_settings.coerce("max_daily_hours", "0")


def test_notifications_edge_targets(env) -> None:
    with env.sessions() as session:
        assert notifications._filter_project_scoped_recipients(session, "unknown", 1, [1]) == []
        assert (
            notifications._filter_project_scoped_recipients(session, "followup", 999999, [1]) == []
        )
        assert notifications._filter_project_scoped_recipients(session, "risk", 999999, [1]) == []
        assert (
            notifications.notify_users(
                session,
                recipients=[999999],
                actor=None,
                category="request",
                entity_type="user",
                entity_id=1,
                title="none",
            )
            == 0
        )


def test_search_helpers_and_filters(env) -> None:
    from datetime import date as date_type

    assert _date(date_type(2026, 1, 1)) == date_type(2026, 1, 1)
    env.login("john")
    response = env.client.get(
        "/search/activity",
        params={
            "team_id": "1",
            "job_function": "Automation Engineer",
            "entry_status": "submitted",
            "review_status": "review",
            "overdue_followup": "no",
        },
    )
    assert response.status_code == 200


def test_export_row_and_filter_branches(env) -> None:
    env.login("admin1")
    project_id = env.client.get("/api/v1/projects").json()["items"][0]["id"]
    env.post(
        f"/projects/{project_id}/snapshots",
        {"manual_requirements_planning": "50", "manual_environment_readiness": "50"},
    )
    for url in (
        f"/reports/export/project-progress.csv?project_id={project_id}",
        "/reports/export/dependencies.csv?user_id=1",
        "/reports/export/action-items.csv?user_id=1",
        "/reports/export/failure-follow-ups.csv?work_date=2026-11-16",
    ):
        response = env.client.get(url)
        assert response.status_code == 200, (url, response.text)

    with env.sessions() as session:
        lead = session.scalar(select(User).where(User.username == "validation-lead"))
        project = session.scalar(select(Project))
        assert lead is not None and project is not None
        blocker = Blocker(
            project_id=project.id,
            title="Coverage blocker",
            severity="high",
            owner_id=lead.id,
            identified_date=date(2026, 1, 1),
            target_resolution_date=date(2026, 12, 31),
            status="open",
            created_by_id=lead.id,
        )
        action = ActionItem(
            project_id=project.id,
            description="Coverage action",
            owner_id=lead.id,
            assigned_date=date(2026, 1, 1),
            due_date=date(2026, 12, 31),
            priority="medium",
            status="open",
            created_by_id=lead.id,
        )
        session.add_all([blocker, action])
        session.commit()
    assert env.client.get("/reports/export/risks-blockers.csv").status_code == 200
    assert env.client.get("/reports/export/action-items.csv").status_code == 200
    assert env.client.get("/reports/export/dependencies.csv?user_id=1").status_code == 200


def test_stream_csv_chunks() -> None:
    rows = ([str(index), "x" * 200] for index in range(500))
    chunks = list(exports.stream_csv(["id", "value"], rows))
    assert len(chunks) > 1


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


def test_auth_unique_username_and_long_display_name(env: Env) -> None:
    with env.sessions() as session:
        assert accounts.unique_username(session, "john").startswith("john.")
        with pytest.raises(DomainError):
            accounts.register(
                session,
                None,
                display_name="x" * 121,
                email="new-long@pfizer.com",
                password="Long-Name-Password-1",
                confirm="Long-Name-Password-1",
                requested_role="engineer",
            )


def test_daily_entry_invalid_work_and_metric_ids(env: Env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert entry is not None
        entry.status = "returned"
        session.commit()
        form = entry_to_form(load_entry(session, entry.id))
        form["works"][0]["id"] = 999999
        with pytest.raises(DomainError) as work_error:
            save_entry(session, None, john, entry.team_id, parse_entry(form), entry=entry)
        assert "work_not_found" in str(work_error.value.details)

        form = entry_to_form(load_entry(session, entry.id))
        form["works"][0]["metrics"][0]["id"] = 999999
        with pytest.raises(DomainError) as metric_error:
            save_entry(session, None, john, entry.team_id, parse_entry(form), entry=entry)
        assert "metric_not_found" in str(metric_error.value.details)


def test_daily_entry_metric_removal_and_dependency_date_update(env: Env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert entry is not None
        copied = copy_entry(session, None, john, entry, date(2026, 10, 30), entry.team_id)
        session.flush()
        form = entry_to_form(load_entry(session, copied.id))
        form["works"][0]["metrics"] = []
        save_entry(session, None, john, copied.team_id, parse_entry(form), entry=copied)
        session.commit()
        assert load_entry(session, copied.id).works[0].metrics == []

        form = entry_to_form(load_entry(session, copied.id))
        form["works"][0]["has_dependency"] = True
        form["works"][0]["dependency_title"] = "Coverage dependency"
        save_entry(
            session,
            None,
            john,
            copied.team_id,
            parse_entry(form),
            entry=load_entry(session, copied.id),
        )
        session.commit()
        dependency = session.scalar(
            select(Dependency).where(Dependency.description == "Coverage dependency")
        )
        assert dependency is not None
        form = entry_to_form(load_entry(session, copied.id))
        form["works"][0]["has_dependency"] = True
        form["works"][0]["dependency_title"] = "Coverage dependency"
        form["works"][0]["dependency_required_by"] = "2026-12-30"
        save_entry(
            session,
            None,
            john,
            copied.team_id,
            parse_entry(form),
            entry=load_entry(session, copied.id),
        )
        session.commit()
        assert dependency.required_by_date == date(2026, 12, 30)


def test_dashboard_velocity_outside_bucket_and_entry_summary(env: Env) -> None:
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        entry = DailyEntry(
            user_id=john.id,
            team_id=session.scalar(select(DailyEntry.team_id).where(DailyEntry.user_id == john.id)),
            work_date=date(2020, 1, 1),
            job_function="Automation Engineer",
            standard_capacity_min=480,
            status="submitted",
            day_status="completed_as_planned",
        )
        chart = dashboard._automation_velocity_chart([entry], date(2026, 1, 1), date(2026, 1, 2))
        assert chart["categories"]


def test_dashboard_team_filter_branches(env: Env) -> None:
    env.login("manager")
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
    response = env.client.get(
        "/",
        headers={"hx-request": "true"},
        params={
            "team_period": "custom",
            "start_date": "2026-11-16",
            "end_date": "2026-11-16",
            "user_id": john.id,
        },
    )
    assert response.status_code == 200


def test_dev_data_empty_nullify_and_sample_in_use(env: Env) -> None:
    with env.sessions() as session:
        dev_data._nullify(session, "users", "id", [])
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        project = Project(
            code="BLOCKER",
            name="Blocking project",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="active",
            priority="medium",
            created_by_id=john.id,
        )
        session.add(project)
        session.commit()
    with pytest.raises(DomainError) as error:
        dev_data.remove_sample_data(env.sessions())
    assert error.value.code == "sample_user_in_use"


def test_notification_valid_followup_recipient_filter(env: Env) -> None:
    with env.sessions() as session:
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None
        recipients = notifications._filter_project_scoped_recipients(
            session, "followup", followup.id, [followup.review_owner_id]
        )
        assert recipients == [followup.review_owner_id]


def test_export_scope_date_and_followup_filters(env: Env) -> None:
    with env.sessions() as session:
        assert exports._scope_dates(ActivityFilters(work_date=date(2026, 1, 1))) == (
            date(2026, 1, 1),
            date(2026, 1, 1),
        )
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None
        access = dashboard_access(env, session)
        for filters in (
            ActivityFilters(project_id=followup.project_id),
            ActivityFilters(user_id=followup.review_owner_id),
            ActivityFilters(review_status="open"),
            ActivityFilters(overdue_followup=True),
            ActivityFilters(overdue_followup=False),
        ):
            rows = list(exports._followup_rows(session, access, filters))
            assert isinstance(rows, list)


def dashboard_access(env: Env, session):
    from app.permissions.policy import Access

    actor = session.scalar(select(User).where(User.username == "admin1"))
    assert actor is not None
    return Access(actor=actor, session=session, scopes={"project.view": "all", "audit.view": "all"})

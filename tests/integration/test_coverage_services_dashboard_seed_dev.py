from datetime import date, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import (
    ActivityType,
    AppSetting,
    DailyEntry,
    Permission,
    Project,
    ProjectWorkEntry,
    Role,
    Team,
    User,
)
from app.permissions.policy import Access
from app.services import dashboard, dev_data, seed
from app.utils.timeutil import local_today
from tests.conftest import Env


def _user(env: Env, username: str) -> User:
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == username))
        assert user is not None
        return user


def test_working_days_and_buckets() -> None:
    assert dashboard.working_days(date(2026, 1, 2), date(2026, 1, 1), [0]) == []
    assert dashboard.working_days(date(2026, 1, 1), date(2026, 1, 7), [0, 6]) == [
        date(2026, 1, 4),
        date(2026, 1, 5),
    ]
    assert dashboard._bucket_start(date(2026, 1, 7), daily=False) == date(2026, 1, 5)
    assert dashboard._bucket_dates(date(2026, 1, 1), date(2026, 1, 3), daily=True) == [
        date(2026, 1, 1),
        date(2026, 1, 2),
        date(2026, 1, 3),
    ]
    assert dashboard._bucket_label(date(2026, 1, 1), daily=True) == "01 Jan"
    assert dashboard._bucket_label(date(2026, 1, 1), daily=False) == "Week of 01 Jan"
    assert dashboard._bp_float(None) is None and dashboard._bp_float(7550) == 75.5


def test_personal_filter_validation(env: Env) -> None:
    today = local_today()
    with env.sessions() as session:
        with pytest.raises(DomainError):
            dashboard.PersonalFilters.from_params({"personal_period": "14"}, session)
        with pytest.raises(DomainError):
            dashboard.PersonalFilters.from_params({"personal_period": "custom"}, session)
        with pytest.raises(DomainError):
            dashboard.PersonalFilters.from_params(
                {
                    "personal_period": "custom",
                    "personal_start_date": "2026-02-01",
                    "personal_end_date": "2026-01-01",
                },
                session,
            )
        with pytest.raises(DomainError):
            dashboard.PersonalFilters.from_params(
                {
                    "personal_period": "custom",
                    "personal_start_date": today.isoformat(),
                    "personal_end_date": (today + timedelta(days=1)).isoformat(),
                },
                session,
            )
        with pytest.raises(DomainError):
            dashboard.PersonalFilters.from_params(
                {
                    "personal_period": "custom",
                    "personal_start_date": "2000-01-01",
                    "personal_end_date": today.isoformat(),
                },
                session,
            )
        with pytest.raises(DomainError):
            dashboard.PersonalFilters.from_params(
                {
                    "personal_period": "custom",
                    "personal_start_date": "bad",
                    "personal_end_date": "bad",
                },
                session,
            )
        assert (
            dashboard.PersonalFilters.from_params({"personal_period": "7"}, session).period == "7"
        )
        assert (
            dashboard.PersonalFilters.from_params({"personal_period": "30"}, session).period == "30"
        )
        assert (
            dashboard.PersonalFilters.from_params({"personal_period": "90"}, session).period == "90"
        )
        custom = dashboard.PersonalFilters.from_params(
            {
                "personal_period": "custom",
                "personal_start_date": (today - timedelta(days=4)).isoformat(),
                "personal_end_date": today.isoformat(),
            },
            session,
        )
        assert custom.start == today - timedelta(days=4)


def test_team_filter_validation(env: Env) -> None:
    today = local_today()
    with env.sessions() as session:
        with pytest.raises(DomainError):
            dashboard.TeamFilters.from_params({"start_date": "bad"}, session)
        with pytest.raises(DomainError):
            dashboard.TeamFilters.from_params({"team_period": "14"}, session)
        with pytest.raises(DomainError):
            dashboard.TeamFilters.from_params(
                {"team_period": "custom", "start_date": "2026-01-01"}, session
            )
        with pytest.raises(DomainError):
            dashboard.TeamFilters.from_params(
                {
                    "team_period": "custom",
                    "start_date": "2026-02-01",
                    "end_date": "2026-01-01",
                },
                session,
            )
        with pytest.raises(DomainError):
            dashboard.TeamFilters.from_params(
                {
                    "team_period": "custom",
                    "start_date": today.isoformat(),
                    "end_date": (today + timedelta(days=1)).isoformat(),
                },
                session,
            )
        with pytest.raises(DomainError):
            dashboard.TeamFilters.from_params(
                {
                    "team_period": "custom",
                    "start_date": "2000-01-01",
                    "end_date": today.isoformat(),
                },
                session,
            )
        exact = dashboard.TeamFilters.from_params(
            {"work_date": "2026-11-16", "team_id": "1", "user_id": "x", "health": "green"},
            session,
        )
        assert exact.start == exact.end == date(2026, 11, 16) and exact.period == "exact"
        assert exact.team_id == 1 and exact.user_id is None and exact.health == "green"
        default = dashboard.TeamFilters.from_params({}, session)
        assert default.period == "7" and default.start <= default.end


def test_personal_dashboard_with_and_without_today_entry(env: Env) -> None:
    john = _user(env, "john")
    with env.sessions() as session:
        access = Access(
            actor=john,
            session=session,
            scopes={"entry.view": "own", "project.view": "project"},
        )
        filters = dashboard.PersonalFilters(local_today() - timedelta(days=29), local_today())
        data = dashboard.personal(session, access, filters)
        assert data["entry"] is None and data["summary"] is None
        assert data["filters"] is filters and data["recent"]
        assert "effort" in data["charts"] and data["charts"]["progress_trend"]["series"]
        assert data["history"]["expected_count"] >= 1

        empty_user = User(
            username="nobody",
            display_name="Nobody",
            email="nobody@example.test",
            account_status="active",
            is_active=True,
        )
        session.add(empty_user)
        session.flush()
        empty_access = Access(
            actor=empty_user,
            session=session,
            scopes={"entry.view": "own", "project.view": "project"},
        )
        empty = dashboard.personal(session, empty_access, filters)
        assert empty["recent"] == [] and empty["history"]["recorded_min"] == 0
        assert empty["history"]["utilization"] is None
        session.rollback()


def test_team_dashboard_filters_and_project_scope(env: Env) -> None:
    manager = _user(env, "manager")
    lead = _user(env, "validation-lead")
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project.current_health = "amber"
        session.flush()
        filters = dashboard.TeamFilters(
            start=date(2026, 11, 1),
            end=date(2026, 11, 30),
            period="custom",
            health="amber",
        )
        access = Access(
            actor=manager,
            session=session,
            scopes={
                "dashboard.team": "team",
                "project.view": "all",
                "report.view": "team",
            },
        )
        data = dashboard.team(session, access, filters)
        assert data["projects"] == [project]
        assert data["health_counts"] == {"amber": 1}
        assert data["at_risk"] == [project]
        assert all(series["data"] == [] for series in data["charts"]["progress_trend"]["series"])
        assert data["summary"]

        filtered = dashboard.TeamFilters(
            start=date(2026, 11, 1),
            end=date(2026, 11, 30),
            period="custom",
            project_id=project.id,
        )
        scoped = dashboard.team(session, access, filtered)
        assert scoped["project_min"] == 240

        restricted = Access(
            actor=lead,
            session=session,
            scopes={
                "dashboard.team": "team",
                "project.view": "project",
                "report.view": "team",
            },
        )
        with pytest.raises(DomainError) as error:
            dashboard.team(
                session,
                restricted,
                dashboard.TeamFilters(
                    start=date(2026, 11, 1),
                    end=date(2026, 11, 30),
                    period="custom",
                    project_id=999_999,
                ),
            )
        assert error.value.status_code == 403

        with pytest.raises(HTTPException):
            dashboard.team(
                session,
                Access(actor=session.get(User, lead.id), session=session, scopes={}),
                dashboard.TeamFilters(start=date(2026, 11, 1), end=date(2026, 11, 30)),
            )
        session.rollback()


def test_dashboard_chart_helpers(env: Env) -> None:
    with env.sessions() as session:
        empty = dashboard._progress_trend_chart(session, [], date(2026, 11, 1), date(2026, 11, 30))
        assert empty["categories"] == [] and empty["series"] == []
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        no_snapshots = dashboard._progress_trend_chart(
            session, [project.id], date(2026, 11, 1), date(2026, 11, 30)
        )
        assert no_snapshots["categories"] == []

        entry = session.scalar(select(DailyEntry))
        assert entry is not None
        chart = dashboard._automation_velocity_chart(
            [entry], date(2026, 11, 16), date(2026, 11, 16)
        )
        assert sum(chart["series"][0]["data"]) > 0
        assert len(chart["categories"]) == 1


def test_seed_removes_obsolete_system_roles_and_permissions(env: Env) -> None:
    with env.sessions() as session:
        obsolete_role = Role(code="legacy", name="Legacy", is_system=True)
        obsolete_permission = Permission(
            code="legacy.permission", description="Old", requires_admin=False
        )
        session.add_all([obsolete_role, obsolete_permission])
        session.flush()
        marker = session.get(AppSetting, seed.CATALOG_MARKER)
        assert marker is not None
        marker.value = 0
        session.flush()
        seed.seed_defaults(session)
        assert session.scalar(select(Role).where(Role.code == "legacy")) is None
        assert (
            session.scalar(select(Permission).where(Permission.code == "legacy.permission")) is None
        )
        session.rollback()


def test_dev_data_rejects_foreign_work_and_missing_lookup(env: Env) -> None:
    with env.sessions() as session:
        outsider = User(
            username="outsider",
            display_name="Outsider",
            email="outsider@example.test",
            account_status="active",
            is_active=True,
        )
        project = session.scalar(select(Project).where(Project.code == "P1"))
        team = session.scalar(select(Team).where(Team.code == "DEFAULT"))
        assert project is not None and team is not None
        session.add(outsider)
        session.flush()
        entry = DailyEntry(
            user_id=outsider.id,
            team_id=team.id,
            work_date=date(2026, 11, 17),
            job_function="Automation Engineer",
            standard_capacity_min=480,
            status="submitted",
        )
        session.add(entry)
        session.flush()
        activity = session.scalar(select(ActivityType).where(ActivityType.code == "ui_automation"))
        assert activity is not None
        from app.models import ProjectWorkEntry

        session.add(
            ProjectWorkEntry(
                daily_entry_id=entry.id,
                project_id=project.id,
                activity_type_id=activity.id,
                title="Foreign work",
                hours_min=60,
                status="completed",
            )
        )
        session.flush()
        with pytest.raises(DomainError) as error:
            dev_data.remove_sample_data(session)
        assert error.value.code == "sample_data_in_use"
        with pytest.raises(DomainError):
            dev_data._lookup(session, ActivityType, "missing-code")
        session.rollback()


def test_personal_dashboard_with_today_entry_and_work(env: Env) -> None:
    today = local_today()
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        team_id = session.scalar(select(DailyEntry.team_id).where(DailyEntry.user_id == john.id))
        project = session.scalar(select(Project))
        activity = session.scalar(select(ActivityType))
        assert (
            john is not None
            and team_id is not None
            and project is not None
            and activity is not None
        )
        entry = DailyEntry(
            user_id=john.id,
            team_id=team_id,
            work_date=today,
            job_function="Automation Engineer",
            standard_capacity_min=480,
            status="submitted",
            day_status="completed_as_planned",
        )
        session.add(entry)
        session.flush()
        for index in range(10):
            project = Project(
                code=f"TODAY{index}",
                name=f"Today project {index}",
                start_date=date(2026, 1, 1),
                planned_end_date=date(2026, 12, 31),
                status="active",
                priority="medium",
            )
            session.add(project)
            session.flush()
            session.add(
                ProjectWorkEntry(
                    daily_entry_id=entry.id,
                    project_id=project.id,
                    activity_type_id=activity.id,
                    title=f"Dashboard today work {index}",
                    hours_min=60,
                    status="in_progress",
                )
            )
        session.commit()
        data = dashboard.personal(
            session,
            Access(
                actor=john,
                session=session,
                scopes={"entry.view": "own", "project.view": "all", "report.view": "all"},
            ),
            dashboard.PersonalFilters(start=today, end=today),
        )
        assert data["projects_today"]
        assert data["summary"]


def test_team_dashboard_other_allocation_and_team_filter(env: Env) -> None:
    from app.models import ProjectWorkEntry

    with env.sessions() as session:
        manager = session.scalar(select(User).where(User.username == "manager"))
        john = session.scalar(select(User).where(User.username == "john"))
        team = session.scalar(select(Team))
        entry = session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == john.id, DailyEntry.work_date == date(2026, 11, 16)
            )
        )
        activity = session.scalar(select(ActivityType))
        assert manager and john and team and entry and activity
        entry.status = "submitted"
        for index in range(10):
            project = Project(
                code=f"ALLOC{index}",
                name=f"Allocation {index}",
                start_date=date(2026, 1, 1),
                planned_end_date=date(2026, 12, 31),
                status="active",
                priority="medium",
            )
            session.add(project)
            session.flush()
            session.add(
                ProjectWorkEntry(
                    daily_entry_id=entry.id,
                    project_id=project.id,
                    activity_type_id=activity.id,
                    title=f"Allocation work {index}",
                    hours_min=30,
                    status="in_progress",
                )
            )
        session.flush()
        filters = dashboard.TeamFilters(
            start=date(2026, 11, 16),
            end=date(2026, 11, 16),
            period="custom",
            team_id=team.id,
            user_id=john.id,
        )
        all_access = Access(
            actor=manager,
            session=session,
            scopes={"dashboard.team": "team", "project.view": "all", "report.view": "team"},
        )
        data = dashboard.team(session, all_access, filters)
        assert data["summary"]
        scoped = Access(
            actor=manager,
            session=session,
            scopes={"dashboard.team": "team", "project.view": "project", "report.view": "project"},
        )
        filtered = dashboard.team(
            session,
            scoped,
            dashboard.TeamFilters(
                start=date(2026, 11, 16), end=date(2026, 11, 16), period="custom"
            ),
        )
        assert filtered["summary"]
        team_scoped = Access(
            actor=manager,
            session=session,
            scopes={"dashboard.team": "team", "project.view": "project", "report.view": "team"},
        )
        team_data = dashboard.team(
            session,
            team_scoped,
            dashboard.TeamFilters(
                start=date(2026, 11, 16), end=date(2026, 11, 16), period="custom"
            ),
        )
        assert team_data["summary"]

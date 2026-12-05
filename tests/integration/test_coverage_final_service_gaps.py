from datetime import date

import pytest
from sqlalchemy import select

from app.auth import service as accounts
from app.domain.errors import DomainError
from app.models import (
    DailyEntry,
    Dependency,
    FailureFollowUp,
    Project,
    User,
)
from app.schemas.entries import parse_entry
from app.services import dashboard, dev_data, exports, notifications
from app.services.daily_entries import copy_entry, entry_to_form, load_entry, save_entry
from app.services.search import ActivityFilters
from tests.conftest import Env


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

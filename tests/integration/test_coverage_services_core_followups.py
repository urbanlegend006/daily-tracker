from datetime import date, time

import pytest
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import DailyEntry, FailureFollowUp, Project, ProjectWorkEntry, TestMetricEntry, User
from app.schemas.raid import FollowUpInput
from app.services import followups as service
from app.utils.timeutil import utc_now
from tests.conftest import Env


def _user(session, username: str) -> User:
    user = session.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


def _project(session, code: str) -> Project:
    project = session.scalar(select(Project).where(Project.code == code))
    assert project is not None
    return project


def _followup_input(**overrides) -> FollowUpInput:
    data = {
        "failure_summary": "Coverage failure summary",
        "affected_tests": 0,
        "failure_category": "script_failure",
        "review_owner_id": 0,
        "target_review_date": date(2026, 12, 15),
    }
    data.update(overrides)
    return FollowUpInput(**data)


def test_followup_work_and_project_guards(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "john")
        lead = _user(session, "validation-lead")
        p1 = _project(session, "P1")
        seeded_followup = session.scalar(select(FailureFollowUp))
        assert seeded_followup is not None
        work = session.get(ProjectWorkEntry, seeded_followup.work_entry_id)
        entry = session.get(DailyEntry, seeded_followup.daily_entry_id)
        assert work is not None and entry is not None

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(
                    work_entry_id=999999,
                    review_owner_id=lead.id,
                ),
            )
        assert error.value.code == "work_not_found"

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(
                    work_entry_id=work.id,
                    daily_entry_id=entry.id + 999,
                    review_owner_id=lead.id,
                ),
            )
        assert error.value.code == "entry_work_mismatch"

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(project_id=999999, review_owner_id=lead.id),
            )
        assert error.value.code == "project_not_found"

        archived = _project(session, "P2")
        archived.archived_at = utc_now()
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(project_id=archived.id, review_owner_id=lead.id),
            )
        assert error.value.code == "project_not_found"
        archived.archived_at = None
        session.flush()

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(project_id=p1.id, daily_entry_id=999999, review_owner_id=lead.id),
            )
        assert error.value.code == "entry_not_found"

        entry.archived_at = utc_now()
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(work_entry_id=work.id, review_owner_id=lead.id),
            )
        assert error.value.code == "entry_not_found"
        entry.archived_at = None
        session.flush()


def test_followup_metric_and_owner_validation(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "john")
        lead = _user(session, "validation-lead")
        p1 = _project(session, "P1")
        seeded_followup = session.scalar(select(FailureFollowUp))
        assert seeded_followup is not None
        work = session.get(ProjectWorkEntry, seeded_followup.work_entry_id)
        metric = session.get(TestMetricEntry, seeded_followup.metric_id)
        other_work = session.scalar(select(ProjectWorkEntry).where(ProjectWorkEntry.id != work.id))
        other_metric = session.scalar(
            select(TestMetricEntry).where(TestMetricEntry.work_entry_id == other_work.id)
        )
        assert work is not None and metric is not None and other_metric is not None

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(
                    work_entry_id=work.id,
                    metric_id=other_metric.id,
                    review_owner_id=lead.id,
                ),
            )
        assert error.value.code == "metric_mismatch"

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(
                    project_id=p1.id,
                    metric_id=other_metric.id,
                    review_owner_id=lead.id,
                ),
            )
        assert error.value.code == "metric_mismatch"

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(
                    work_entry_id=work.id,
                    metric_id=metric.id,
                    affected_tests=metric.failed + 1,
                    review_owner_id=lead.id,
                ),
            )
        assert error.value.code == "affected_exceeds_failed"

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(
                    work_entry_id=work.id,
                    metric_id=metric.id,
                    affected_tests=1,
                    review_owner_id=999999,
                ),
            )
        assert error.value.code == "user_inactive"

        john = _user(session, "john")
        john.is_active = False
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(
                    work_entry_id=work.id,
                    affected_tests=1,
                    review_owner_id=lead.id,
                    action_owner_id=john.id,
                ),
            )
        assert error.value.code == "user_inactive"
        john.is_active = True
        session.flush()


def test_followup_create_update_close_and_listing(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "john")
        lead = _user(session, "validation-lead")
        seeded_followup = session.scalar(select(FailureFollowUp))
        assert seeded_followup is not None
        work = session.get(ProjectWorkEntry, seeded_followup.work_entry_id)
        metric = session.get(TestMetricEntry, seeded_followup.metric_id)
        assert work is not None and metric is not None

        followup = service.save_followup(
            session,
            None,
            actor,
            _followup_input(
                work_entry_id=work.id,
                metric_id=metric.id,
                affected_tests=1,
                review_owner_id=lead.id,
                target_review_time=time(9, 30),
            ),
        )
        session.commit()
        assert followup.due_at is not None
        assert followup.completed_at is None

        with pytest.raises(DomainError) as error:
            service.save_followup(
                session,
                None,
                actor,
                _followup_input(
                    work_entry_id=work.id,
                    version=followup.version + 1,
                    review_owner_id=lead.id,
                ),
                followup=followup,
            )
        assert error.value.code == "conflict"

        service.save_followup(
            session,
            None,
            actor,
            _followup_input(
                work_entry_id=work.id,
                metric_id=metric.id,
                affected_tests=1,
                review_owner_id=lead.id,
                review_status="closed",
                resolution="Fixed in the latest build",
                version=followup.version,
            ),
            followup=followup,
        )
        session.commit()
        assert followup.completed_at is not None

        service.save_followup(
            session,
            None,
            actor,
            _followup_input(
                work_entry_id=work.id,
                metric_id=metric.id,
                affected_tests=1,
                review_owner_id=lead.id,
                review_status="open",
                version=followup.version,
            ),
            followup=followup,
        )
        session.commit()
        assert followup.completed_at is None

        listed = service.followups_for_entry(session, followup.daily_entry_id)
        assert followup.id in [item.id for item in listed]
        followup.archived_at = utc_now()
        session.flush()
        listed = service.followups_for_entry(session, followup.daily_entry_id)
        assert followup.id not in [item.id for item in listed]

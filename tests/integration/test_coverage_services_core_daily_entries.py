from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import (
    ActivityType,
    Blocker,
    DailyEntry,
    Dependency,
    FailureFollowUp,
    Project,
    ProjectPhase,
    ProjectWorkEntry,
    Risk,
    TestingCategory,
    User,
)
from app.schemas.entries import DailyEntryInput
from app.services import app_settings
from app.services import daily_entries as service
from app.utils.timeutil import local_today
from tests.conftest import Env


def _user(session, username: str) -> User:
    user = session.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


def _lookup(session, model, code: str):
    item = session.scalar(select(model).where(model.code == code))
    assert item is not None
    return item


def _project(session, code: str) -> Project:
    project = session.scalar(select(Project).where(Project.code == code))
    assert project is not None
    return project


def _new_project(session, code: str, status: str = "active") -> Project:
    project = Project(
        code=code,
        name=code,
        start_date=date(2026, 1, 1),
        planned_end_date=date(2026, 12, 31),
        status=status,
    )
    session.add(project)
    session.flush()
    return project


def _payload(work_date, works=None, **overrides) -> DailyEntryInput:
    data = {
        "work_date": work_date,
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "day_status": "completed_as_planned",
        "works": works or [],
    }
    data.update(overrides)
    return DailyEntryInput.model_validate(data)


def _work(project_id: int, activity_type_id: int, **overrides):
    data = {
        "project_id": project_id,
        "activity_type_id": activity_type_id,
        "title": "Coverage work",
        "hours": "1",
        "status": "in_progress",
    }
    data.update(overrides)
    return data


def _metric(**overrides):
    data = {
        "testing_category_id": 0,
        "execution_type": "automated",
        "planned": 0,
        "executed": 0,
        "passed": 0,
        "failed": 0,
    }
    data.update(overrides)
    return data


def test_validate_entry_dates_hours_and_capacity(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "john")
        settings = app_settings.load(session)
        today = local_today()

        far = _payload(today + timedelta(days=int(settings.max_future_days) + 1))
        check, _ = service.validate_entry(session, actor, far, submit=False, settings=settings)
        assert "work_date_too_far_in_future" in {e.code for e in check.errors}

        old = _payload(date(2020, 1, 1))
        check, _ = service.validate_entry(session, actor, old, submit=False, settings=settings)
        assert "work_date_outside_back_entry_window" in {e.code for e in check.errors}

        odd = _payload(today, meeting_hours="0.1")
        check, _ = service.validate_entry(session, actor, odd, submit=False, settings=settings)
        assert "hours_increment" in {e.code for e in check.errors}

        too_long = _payload(
            today,
            standard_capacity_hours="24",
            meeting_hours="1",
            works=[
                _work(
                    _project(session, "P1").id,
                    _lookup(session, ActivityType, "documentation").id,
                    hours="24",
                )
            ],
        )
        check, _ = service.validate_entry(session, actor, too_long, submit=False, settings=settings)
        assert "daily_hours_exceeded" in {e.code for e in check.errors}

        no_time = _payload(today)
        check, _ = service.validate_entry(session, actor, no_time, submit=True, settings=settings)
        assert "recorded_time_required" in {e.code for e in check.errors}

        overtime = _payload(
            today,
            works=[
                _work(
                    _project(session, "P1").id,
                    _lookup(session, ActivityType, "documentation").id,
                    hours="11",
                )
            ],
        )
        check, _ = service.validate_entry(session, actor, overtime, submit=True, settings=settings)
        assert "overtime_explanation_required" in {e.code for e in check.errors}

        over = _payload(
            today,
            works=[
                _work(
                    _project(session, "P1").id,
                    _lookup(session, ActivityType, "documentation").id,
                    hours="9",
                )
            ],
        )
        check, _ = service.validate_entry(session, actor, over, submit=False, settings=settings)
        assert "over_capacity" in {w.code for w in check.warnings}

        under = _payload(
            today,
            works=[
                _work(
                    _project(session, "P1").id,
                    _lookup(session, ActivityType, "documentation").id,
                    hours="4",
                )
            ],
        )
        check, _ = service.validate_entry(session, actor, under, submit=False, settings=settings)
        assert "under_capacity" in {w.code for w in check.warnings}

        leave = _payload(
            today,
            leave_hours="8",
            day_status="on_leave",
            works=[
                _work(
                    _project(session, "P1").id,
                    _lookup(session, ActivityType, "documentation").id,
                    hours="1",
                )
            ],
        )
        check, _ = service.validate_entry(session, actor, leave, submit=False, settings=settings)
        assert "hours_on_leave_day" in {w.code for w in check.warnings}


def test_validate_entry_projects_phases_activities_and_blockers(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "john")
        settings = app_settings.load(session)
        today = local_today()
        documentation = _lookup(session, ActivityType, "documentation")
        p1 = _project(session, "P1")
        p1_phase = session.scalar(
            select(ProjectPhase).where(ProjectPhase.project_id == p1.id).order_by(ProjectPhase.id)
        )
        inactive_activity = ActivityType(
            code="coverage_inactive", label="Inactive", is_active=False, is_testing=False
        )
        session.add(inactive_activity)
        active_project = _new_project(session, "OPEN1")
        hold_project = _new_project(session, "HOLD1", "active")
        hold_project.on_hold = True
        done_project = _new_project(session, "DONE1", "pending")
        session.flush()

        works = [
            _work(999999, documentation.id),
            _work(done_project.id, documentation.id),
            _work(hold_project.id, documentation.id, phase_id=p1_phase.id),
            _work(active_project.id, 999999),
            _work(active_project.id, inactive_activity.id),
            _work(active_project.id, documentation.id, hours="0"),
            _work(active_project.id, documentation.id, status="blocked", hours="0"),
        ]
        check, _ = service.validate_entry(
            session, actor, _payload(today, works=works), submit=True, settings=settings
        )
        codes = {e.code for e in check.errors} | {w.code for w in check.warnings}
        assert {
            "project_not_found",
            "project_inactive",
            "project_on_hold",
            "phase_mismatch",
            "activity_type_invalid",
            "activity_type_inactive",
            "work_hours_required",
            "blocker_title_required",
            "not_assigned",
        } <= codes

        inactive_project = _new_project(session, "ARCH1")
        inactive_project.archived_at = service.utc_now()
        session.flush()
        check, _ = service.validate_entry(
            session,
            actor,
            _payload(today, works=[_work(inactive_project.id, documentation.id)]),
            submit=False,
            settings=settings,
        )
        assert "project_inactive" in {e.code for e in check.errors}

        existing_project_work = session.scalar(
            select(ProjectWorkEntry).where(ProjectWorkEntry.daily_entry_id.is_not(None))
        )
        assert existing_project_work is not None
        linked_blocker = Blocker(
            project_id=existing_project_work.project_id,
            work_entry_id=existing_project_work.id,
            title="Existing blocker",
            severity="medium",
            identified_date=today,
            status="open",
        )
        session.add(linked_blocker)
        session.flush()
        existing_entry = session.get(DailyEntry, existing_project_work.daily_entry_id)
        check, _ = service.validate_entry(
            session,
            actor,
            _payload(
                today,
                works=[
                    _work(
                        existing_project_work.project_id,
                        existing_project_work.activity_type_id,
                        id=existing_project_work.id,
                        hours="1",
                        status="blocked",
                    )
                ],
            ),
            submit=True,
            settings=settings,
            entry=existing_entry,
        )
        assert "blocker_title_required" not in {e.code for e in check.errors}


def test_validate_entry_metric_rules(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "john")
        settings = app_settings.load(session)
        today = local_today()
        p1 = _project(session, "P1")
        documentation = _lookup(session, ActivityType, "documentation")
        ui = _lookup(session, TestingCategory, "ui")
        metrics = [
            _metric(testing_category_id=999999),
            _metric(
                testing_category_id=ui.id,
                planned=2,
                designed=3,
                reviewed=4,
                automation_candidates=1,
                automated=2,
                executed=5,
                passed=4,
                failed=1,
            ),
            _metric(
                testing_category_id=ui.id,
                planned=3,
                designed=3,
                executed=3,
                passed=1,
            ),
        ]
        works = [_work(p1.id, documentation.id, hours="1", metrics=metrics)]

        check, _ = service.validate_entry(
            session, actor, _payload(today, works=works), submit=True, settings=settings
        )
        error_codes = {e.code for e in check.errors}
        warning_codes = {w.code for w in check.warnings}
        assert "testing_category_invalid" in error_codes
        assert "variance_explanation_required" in error_codes
        assert "followup_missing" in warning_codes
        assert {
            "designed_exceeds_planned",
            "reviewed_exceeds_designed",
            "results_not_classified",
        } <= warning_codes

        check, _ = service.validate_entry(
            session, actor, _payload(today, works=works), submit=False, settings=settings
        )
        assert "variance_explanation_required" in {w.code for w in check.warnings}
        assert "followup_missing" in {w.code for w in check.warnings}

        strict = app_settings.RuntimeSettings(
            {**settings.values, "require_followup_for_failures": True}
        )
        check, _ = service.validate_entry(
            session, actor, _payload(today, works=works), submit=True, settings=strict
        )
        assert "followup_required" in {e.code for e in check.errors}


def test_save_entry_duplicate_non_owner_and_version(env: Env) -> None:
    with env.sessions() as session:
        john = _user(session, "john")
        lead = _user(session, "validation-lead")
        seeded = session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == john.id, DailyEntry.work_date == date(2026, 11, 16)
            )
        )
        assert seeded is not None
        settings = app_settings.load(session)

        with pytest.raises(DomainError) as error:
            service.save_entry(
                session,
                None,
                john,
                seeded.team_id,
                _payload(date(2026, 11, 16), meeting_hours="8"),
                entry=None,
            )
        assert error.value.code == "duplicate_daily_entry"

        payload = _payload(
            date(2026, 11, 16),
            works=[],
            version=seeded.version,
            meeting_hours="8",
        )
        with pytest.raises(DomainError) as error:
            service.save_entry(session, None, lead, seeded.team_id, payload, entry=seeded)
        assert error.value.code == "entry_not_editable"

        with pytest.raises(DomainError) as error:
            service.save_entry(
                session,
                None,
                john,
                seeded.team_id,
                _payload(date(2026, 11, 16), works=[], version=seeded.version + 5),
                entry=seeded,
            )
        assert error.value.code == "conflict"
        assert settings is not None


def test_save_entry_blocker_risk_dependency_lifecycle(env: Env) -> None:
    with env.sessions() as session:
        john = _user(session, "john")
        p1 = _project(session, "P1")
        documentation = _lookup(session, ActivityType, "documentation")
        work_date = local_today() - timedelta(days=1)
        works = [
            _work(
                p1.id,
                documentation.id,
                hours="1",
                status="blocked",
                has_risk=True,
                has_dependency=True,
                blocker_title="Environment down",
                risk_title="Schedule risk",
                risk_impact=4,
                dependency_title="Vendor package",
            )
        ]
        result = service.save_entry(
            session,
            None,
            john,
            _user(session, "john").team_assignments[0].team_id,
            _payload(work_date, works=works),
        )
        session.commit()
        entry_id = result.entry.id
        blocker = session.scalar(select(Blocker).where(Blocker.daily_entry_id == entry_id))
        risk = session.scalar(select(Risk).where(Risk.daily_entry_id == entry_id))
        dependency = session.scalar(select(Dependency).where(Dependency.daily_entry_id == entry_id))
        assert blocker is not None and blocker.status == "open"
        assert risk is not None and risk.status == "open"
        assert dependency is not None and dependency.status == "open"

        blocker.status = "resolved"
        risk.status = "mitigated"
        dependency.status = "met"
        session.commit()

        entry = session.get(DailyEntry, entry_id)
        form = service.entry_to_form(entry)
        form["version"] = entry.version
        form["works"][0].update(
            blocker_title="Environment back",
            risk_title="Schedule risk updated",
            dependency_title="Vendor package arrived",
            has_risk=True,
            has_dependency=True,
        )
        result = service.save_entry(
            session,
            None,
            john,
            entry.team_id,
            DailyEntryInput.model_validate(form),
            entry=entry,
        )
        session.commit()
        assert blocker.status == "open"
        assert risk.status == "open"
        assert dependency.status == "open"

        form = service.entry_to_form(entry)
        form["version"] = entry.version
        form["works"][0].update(
            has_blocker=False,
            has_risk=False,
            has_dependency=False,
            blocker_title=None,
            risk_title=None,
            dependency_title=None,
            status="completed",
        )
        service.save_entry(
            session,
            None,
            john,
            entry.team_id,
            DailyEntryInput.model_validate(form),
            entry=entry,
        )
        session.commit()
        assert blocker.status == "resolved"
        assert risk.status == "mitigated"
        assert dependency.status == "met"


def test_save_entry_submit_resubmit_update_and_removal_guards(env: Env) -> None:
    with env.sessions() as session:
        john = _user(session, "john")
        p1 = _project(session, "P1")
        documentation = _lookup(session, ActivityType, "documentation")
        work_date = local_today() - timedelta(days=2)
        team_id = john.team_assignments[0].team_id
        works = [_work(p1.id, documentation.id, hours="8", title="Submitted work")]

        result = service.save_entry(
            session,
            None,
            john,
            team_id,
            _payload(work_date, works=works),
            submit=True,
        )
        session.commit()
        entry = result.entry
        assert entry.status == "submitted"

        form = service.entry_to_form(entry)
        form["version"] = entry.version
        form["works"][0]["title"] = "Updated work"
        with pytest.raises(DomainError) as error:
            service.save_entry(
                session,
                None,
                john,
                team_id,
                DailyEntryInput.model_validate(form),
                entry=entry,
                submit=False,
            )
        assert error.value.code == "entry_not_editable"

        entry.status = "returned"
        session.commit()
        form = service.entry_to_form(entry)
        form["version"] = entry.version
        form["works"][0]["title"] = "Updated work"
        service.save_entry(
            session,
            None,
            john,
            team_id,
            DailyEntryInput.model_validate(form),
            entry=entry,
            submit=False,
        )
        session.commit()
        assert entry.works[0].title == "Updated work"
        form = service.entry_to_form(entry)
        form["version"] = entry.version
        service.save_entry(
            session,
            None,
            john,
            team_id,
            DailyEntryInput.model_validate(form),
            entry=entry,
            submit=True,
        )
        session.commit()
        assert entry.status == "submitted"

        seeded = session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == john.id, DailyEntry.work_date == date(2026, 11, 16)
            )
        )
        assert seeded is not None
        seeded.status = "returned"
        session.commit()
        with pytest.raises(DomainError) as error:
            service.save_entry(
                session,
                None,
                john,
                seeded.team_id,
                _payload(date(2026, 11, 16), works=[], version=seeded.version),
                entry=seeded,
            )
        assert error.value.code == "work_has_followups"

        seeded = session.get(DailyEntry, seeded.id)
        form = service.entry_to_form(seeded)
        followup_work = next(
            work
            for work in form["works"]
            if work["metrics"]
            and session.scalar(
                select(FailureFollowUp.id).where(FailureFollowUp.work_entry_id == work["id"])
            )
        )
        followup_work["metrics"] = [
            metric
            for metric in followup_work["metrics"]
            if not session.scalar(
                select(FailureFollowUp.id).where(FailureFollowUp.metric_id == metric["id"])
            )
        ]
        form["version"] = seeded.version
        with pytest.raises(DomainError) as error:
            service.save_entry(
                session,
                None,
                john,
                seeded.team_id,
                DailyEntryInput.model_validate(form),
                entry=seeded,
            )
        assert error.value.code == "metric_has_followups"


def test_copy_discard_load_and_form(env: Env) -> None:
    with env.sessions() as session:
        john = _user(session, "john")
        lead = _user(session, "validation-lead")
        seeded = session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == john.id, DailyEntry.work_date == date(2026, 11, 16)
            )
        )
        assert seeded is not None

        with pytest.raises(DomainError) as error:
            service.load_entry(session, -1)
        assert error.value.code == "not_found"

        normal = service.entry_to_form(seeded)
        copied = service.entry_to_form(seeded, copy=True)
        assert normal["work_date"] is not None and normal["version"] is not None
        assert copied["work_date"] is None and copied["version"] is None
        assert copied["works"][0]["hours"] == "0"
        assert copied["works"][0]["status"] == "in_progress"

        with pytest.raises(DomainError) as error:
            service.copy_entry(session, None, lead, seeded, date(2026, 11, 17), seeded.team_id)
        assert error.value.code == "forbidden"

        new_date = local_today() - timedelta(days=3)
        copy = service.copy_entry(session, None, john, seeded, new_date, seeded.team_id)
        session.commit()
        assert copy.status == "draft"
        assert copy.work_date == new_date
        assert copy.calc_project_min == 0

        with pytest.raises(DomainError) as error:
            service.discard_entry(session, None, lead, copy)
        assert error.value.code == "entry_not_discardable"

        with pytest.raises(DomainError) as error:
            service.discard_entry(session, None, john, seeded)
        assert error.value.code == "entry_not_discardable"

        draft = service.save_entry(
            session,
            None,
            john,
            copy.team_id,
            _payload(
                local_today() - timedelta(days=4),
                works=[
                    _work(
                        _project(session, "P1").id,
                        _lookup(session, ActivityType, "documentation").id,
                        hours="1",
                        status="blocked",
                        blocker_title="Temporary blocker",
                    )
                ],
            ),
        ).entry
        session.flush()
        blocker = session.scalar(select(Blocker).where(Blocker.daily_entry_id == draft.id))
        assert blocker is not None
        service.discard_entry(session, None, john, draft)
        session.commit()
        assert blocker.daily_entry_id is None

        seeded.status = "draft"
        seeded.submitted_at = None
        session.commit()
        with pytest.raises(DomainError) as error:
            service.discard_entry(session, None, john, seeded)
        assert error.value.code == "entry_has_followups"

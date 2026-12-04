from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy import select

from app.domain.errors import ConflictError, DomainError
from app.models import Project, ProjectHealthHistory, ProjectPhase, User
from app.services import app_settings, health, progress
from app.services.project_report import project_report
from app.utils.timeutil import local_today
from tests.conftest import Env


def _project(env: Env, code: str = "P1") -> Project:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == code))
        assert project is not None
        return project


def _actor(env: Env, username: str = "manager") -> User:
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == username))
        assert user is not None
        return user


def test_progress_configuration_fallback_validation_and_conflict(env: Env) -> None:
    actor = _actor(env)
    project = _project(env)
    with env.sessions() as session:
        fallback = progress.configuration_for(session, 999_999)
        assert fallback.project_id is None
        with pytest.raises(DomainError):
            progress.validate_weights({"unknown": 10000})
        with pytest.raises(DomainError):
            progress.validate_weights({**progress.DEFAULT_WEIGHTS, "automation": -1})
        with pytest.raises(DomainError):
            progress.validate_weights({"test_design": 100})
        with pytest.raises(DomainError):
            progress.configure(
                session, None, actor, project, "average", dict(progress.DEFAULT_WEIGHTS)
            )
        config = progress.configure(
            session, None, actor, project, "weighted_dimensions", dict(progress.DEFAULT_WEIGHTS)
        )
        assert config.version == 1
        with pytest.raises(ConflictError):
            progress.configure(
                session,
                None,
                actor,
                project,
                "weighted_dimensions",
                dict(progress.DEFAULT_WEIGHTS),
                version=99,
            )
        updated = progress.configure(
            session,
            None,
            actor,
            project,
            "weighted_dimensions",
            dict(progress.DEFAULT_WEIGHTS),
            version=1,
        )
        assert updated.version == 2
        session.rollback()


def test_metric_totals_phase_progress_and_latest_snapshot(env: Env) -> None:
    project = _project(env)
    with env.sessions() as session:
        totals = progress.metric_totals(session, project.id, date(2026, 11, 16))
        assert totals.designed == 4 and totals.executed == 4 and totals.effort_min == 240
        assert progress.latest_snapshot(session, project.id) is None
        phases = [
            SimpleNamespace(
                status="cancelled",
                progress_bp=0,
                planned_start_date=None,
                planned_end_date=None,
            ),
            SimpleNamespace(
                status="in_progress",
                progress_bp=5000,
                planned_start_date=date(2026, 1, 1),
                planned_end_date=date(2026, 1, 11),
            ),
            SimpleNamespace(
                status="completed",
                progress_bp=10000,
                planned_start_date=date(2026, 1, 11),
                planned_end_date=date(2026, 1, 21),
            ),
        ]
        assert progress.phase_progress(cast(list[ProjectPhase], phases)) == 7500
        assert progress.phase_progress(cast(list[ProjectPhase], phases[:1])) is None


def test_compute_snapshot_manual_values_and_overrides(env: Env) -> None:
    actor = _actor(env)
    project = _project(env)
    with env.sessions() as session:
        with pytest.raises(DomainError):
            progress.compute_snapshot(session, project, date(2026, 11, 16), {"test_design": 5000})
        with pytest.raises(DomainError):
            progress.compute_snapshot(
                session, project, date(2026, 11, 16), {"requirements_planning": 10001}
            )
        first = progress.compute_snapshot(
            session,
            project,
            date(2026, 11, 16),
            {"requirements_planning": 5000, "environment_readiness": 2500},
        )
        assert first.calculated_bp is not None
        assert first.manual_dimension_values == {
            "requirements_planning": 5000,
            "environment_readiness": 2500,
            "final_signoff": 0,
        }
        with pytest.raises(DomainError):
            progress.create_snapshot(
                session, None, actor, project, snapshot_date=project.start_date - timedelta(days=1)
            )
        with pytest.raises(DomainError):
            progress.create_snapshot(
                session, None, actor, project, snapshot_date=local_today() + timedelta(days=1)
            )
        snapshot = progress.create_snapshot(
            session, None, actor, project, snapshot_date=date(2026, 11, 16)
        )
        assert snapshot.id is not None and snapshot.created_by_id == actor.id
        assert progress.latest_snapshot(session, project.id) is not None
        session.rollback()


def test_progress_override_is_carried_forward(env: Env) -> None:
    actor = _actor(env)
    project = _project(env)
    with env.sessions() as session:
        with pytest.raises(DomainError):
            progress.override_progress(
                session,
                None,
                actor,
                project,
                value_pct=Decimal(101),
                reason="Long enough reason",
            )
        with pytest.raises(DomainError):
            progress.override_progress(
                session, None, actor, project, value_pct=Decimal(50), reason="short"
            )
        override = progress.override_progress(
            session,
            None,
            actor,
            project,
            value_pct=Decimal("40.5"),
            reason="Approved recovery plan.",
        )
        assert override.is_override is True and override.approved_bp == 4050
        assert progress.active_override(session, project.id, local_today()) is not None
        carried = progress.compute_snapshot(session, project, local_today())
        assert carried.approved_bp == 4050 and carried.is_override is True
        session.rollback()


def test_health_inputs_thresholds_and_rules_parsing(env: Env) -> None:
    project = _project(env)
    with env.sessions() as session:
        inputs = health.health_inputs(session, project, date(2026, 11, 16))
        assert inputs["has_snapshot"] is False
        assert inputs["failure_rate_pct"] is not None
        used = health.thresholds(app_settings.load(session))
        assert used["amber_lag_bp"] == 500
        calculated, rules, serialized = health.calculate(session, project, date(2026, 11, 16))
        assert calculated == "not_assessed" and rules == []
        assert serialized["amber_lag_bp"] == "500"
        history = ProjectHealthHistory(triggered_rules="{bad json")
        assert health.rules_of(history) == []
        history.triggered_rules = '{"not": "a list"}'
        assert health.rules_of(history) == []
        history.triggered_rules = '[{"code": "H-A1"}]'
        assert health.rules_of(history) == [{"code": "H-A1"}]


def test_health_assessment_and_override(env: Env) -> None:
    actor = _actor(env)
    project = _project(env)
    with env.sessions() as session:
        history = health.assess_health(
            session, None, actor, project, as_of=date(2026, 11, 16), trigger_source="manual"
        )
        assert history.effective_health == "not_assessed"
        assert health.active_override(session, project.id, date(2026, 11, 16)) is None
        with pytest.raises(DomainError):
            health.override_health(
                session, None, actor, project, health="purple", reason="A valid reason."
            )
        with pytest.raises(DomainError):
            health.override_health(session, None, actor, project, health="green", reason="short")
        override = health.override_health(
            session, None, actor, project, health="green", reason="Executive decision."
        )
        assert override.is_override is True and project.current_health == "green"
        assert health.active_override(session, project.id, date(2026, 11, 16)) is not None
        reapplied = health.assess_health(session, None, actor, project, as_of=date(2026, 11, 17))
        assert reapplied.effective_health == "green" and reapplied.is_override is True
        session.rollback()


def test_project_report_empty_then_latest_snapshot(env: Env) -> None:
    actor = _actor(env)
    project = _project(env)
    with env.sessions() as session:
        empty = project_report(session, project, date(2026, 11, 1), date(2026, 11, 30))
        assert empty["snapshots"] == [] and empty["current"] is None
        assert empty["summaries"]["progress"] == "No progress snapshots in this period."
        assert empty["risks"] == [] and empty["pending_actions"] == []

        progress.create_snapshot(session, None, actor, project, snapshot_date=date(2026, 11, 16))
        report = project_report(session, project, date(2026, 11, 1), date(2026, 11, 30))
        assert len(report["snapshots"]) == 1 and report["current"] is not None
        assert "Latest (2026-11-16)" in report["summaries"]["progress"]
        assert report["health_history"]
        assert "No tests executed" not in report["summaries"]["execution"]

        filtered = project_report(
            session, project, date(2026, 11, 1), date(2026, 11, 30), phase_id=999_999
        )
        assert filtered["total_effort_min"] == 0
        session.rollback()


def test_project_report_command_helpers(env: Env) -> None:
    from app.services import project_report as module

    assert module._week(date(2026, 11, 16)) == date(2026, 11, 16)
    assert module._hours(None) == 0
    assert module._bp(None) is None
    assert module._describe({}, "severity", "none") == "none"
    assert module._describe({"critical": 1}, "severity", "none") == "Critical: 1."
    assert module._rate(1, 0) is None
    assert module._rate(1, 3) == 33.3

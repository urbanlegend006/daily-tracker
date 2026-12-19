from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import func, select

from app.domain.errors import DomainError
from app.models import ActivityType, AppSetting, Project, Role, User
from app.services import app_settings, audit, lookups, seed
from app.services.retention import prune_activity
from tests.conftest import Env


def _actor(env: Env, username: str = "john") -> User:
    with env.sessions() as session:
        user = session.scalar(select(User).where(User.username == username))
        assert user is not None
        return user


def test_runtime_settings_load_properties_and_missing_attribute(env: Env) -> None:
    with env.sessions() as session:
        settings = app_settings.load(session)
        assert settings.increment_min == 15
        assert settings.productive_flags["meeting_productive"] is True
        assert settings.productive_flags["training_productive"] is False
        with pytest.raises(AttributeError):
            _ = settings.does_not_exist


def test_setting_coercion_rejects_each_invalid_shape() -> None:
    with pytest.raises(DomainError):
        app_settings.coerce("missing_setting", "1")
    with pytest.raises(DomainError):
        app_settings.coerce("productive_training", "maybe")
    with pytest.raises(DomainError):
        app_settings.coerce("working_weekdays", "")
    with pytest.raises(DomainError):
        app_settings.coerce("working_weekdays", "0,7")
    with pytest.raises(DomainError):
        app_settings.coerce("max_future_days", "31")
    with pytest.raises(DomainError):
        app_settings.coerce("max_future_days", "1.5")
    assert app_settings.coerce("working_weekdays", " 6, 0 ") == [0, 6]


def test_setting_update_creates_then_edits_row(env: Env) -> None:
    actor = _actor(env)
    with env.sessions() as session:
        previous, new = app_settings.update(session, actor, "productive_training", "yes")
        assert previous is False and new is True
        session.commit()
        again, value = app_settings.update(session, actor, "productive_training", "off")
        assert again is True and value is False
        session.commit()
        row = session.get(AppSetting, "productive_training")
        assert row is not None and row.value is False and row.updated_by_id == actor.id
        with pytest.raises(DomainError):
            app_settings.update(session, actor, "health_amber_lag_pp", "20")


def test_setting_combination_checks_risk_bands() -> None:
    values = app_settings.defaults()
    with pytest.raises(DomainError):
        app_settings.validate_combination({**values, "risk_band_low_max": 10})
    with pytest.raises(DomainError):
        app_settings.validate_combination({**values, "risk_band_medium_max": 14})
    assert values["require_assignment_confirmation"] is False
    with pytest.raises(DomainError):
        app_settings.validate_combination(
            {
                **values,
                "health_effort_amber_overrun_pct": 15,
                "health_effort_red_overrun_pct": 15,
            }
        )


def test_audit_capture_and_sensitive_filtering(env: Env) -> None:
    actor = _actor(env)
    captured = audit.capture(
        SimpleNamespace(day=date(2026, 1, 2), amount=Decimal("1.50"), missing=None),
        ("day", "amount", "missing", "absent"),
    )
    assert captured == {"day": "2026-01-02", "amount": "1.50", "missing": None, "absent": None}

    request = cast(
        Any,
        SimpleNamespace(
            state=SimpleNamespace(request_id="req-1"),
            client=SimpleNamespace(host="10.0.0.1"),
            headers={"user-agent": "x" * 500},
        ),
    )
    with env.sessions() as session:
        row = audit.record(
            session,
            request,
            actor=actor,
            entity_type="thing",
            entity_id=1,
            action="update",
            previous_values={"a": 1, "b": 2, "password": "secret"},
            new_values={"a": 1, "b": 3, "token": "secret", "nested": {"d": date(2026, 1, 1)}},
        )
        assert row is not None
        assert row["changed_fields"] == {"fields": ["b", "nested"]}
        assert "password" not in row["previous_values"]
        assert "token" not in row["new_values"]
        assert row["new_values"]["nested"] == {"d": "2026-01-01"}
        assert row["correlation_id"] == "req-1"
        assert row["client_ip"] == "10.0.0.1"
        assert len(row["user_agent"]) == 200
        session.flush()

        unchanged = audit.record(
            session,
            None,
            actor=None,
            entity_type="thing",
            entity_id=1,
            action="update",
            previous_values={"a": 1},
            new_values={"a": 1},
        )
        assert unchanged is None

        created = audit.record(
            session,
            None,
            actor=None,
            entity_type="thing" * 20,
            entity_id=None,
            action="x" * 40,
        )
        assert created is not None
        assert len(created["action"]) == 32
        assert created["correlation_id"]
        session.rollback()


def test_lookup_defaults_are_idempotent_and_errors(env: Env) -> None:
    with env.sessions() as session:
        lookups.ensure_defaults(session)
        first_activities = session.scalar(select(func.count()).select_from(ActivityType))
        lookups.ensure_defaults(session)
        assert session.scalar(select(func.count()).select_from(ActivityType)) == first_activities
        assert lookups.active_activity_types(session)
        assert lookups.active_testing_categories(session)
        activity = lookups.activity_type_by_code(session, "ui_automation")
        assert activity.code == "ui_automation"
        category = lookups.testing_category_by_code(session, "api")
        assert category.code == "api"
        with pytest.raises(DomainError):
            lookups.activity_type_by_code(session, "does-not-exist")
        with pytest.raises(DomainError):
            lookups.testing_category_by_code(session, "does-not-exist")
        activity.is_active = False
        session.flush()
        assert activity not in lookups.active_activity_types(session)
        session.rollback()


def test_retention_requires_at_least_two_days(env: Env, tmp_path: Any) -> None:
    with pytest.raises(ValueError):
        prune_activity(env.engine, 1, tmp_path / "archive")


def test_seed_defaults_and_samples_are_idempotent(env: Env, clean_env: Env) -> None:
    with env.sessions() as session:
        counts = (
            session.scalar(select(func.count()).select_from(Role)),
            session.scalar(select(func.count()).select_from(AppSetting)),
        )
        seed.seed_defaults(session)
        assert (
            session.scalar(select(func.count()).select_from(Role)),
            session.scalar(select(func.count()).select_from(AppSetting)),
        ) == counts
        existing = session.scalar(select(User).where(User.username == "john"))
        assert existing is not None
        same = seed.ensure_user(
            session,
            username="john",
            display_name="Ignored",
            role_codes=("engineer",),
            password_hash="unused",
        )
        assert same.id == existing.id
        team = seed.default_team(session)
        assert seed.default_team(session).id == team.id
        session.rollback()

    with clean_env.sessions() as session:
        assert session.scalar(select(func.count()).select_from(Project)) == 0
        seed.seed_samples(session, password_hash="hash", include_acceptance=True)
        session.flush()
        assert session.scalar(select(func.count()).select_from(Project)) == 2
        project_count = session.scalar(select(func.count()).select_from(Project))
        seed.seed_samples(session, password_hash="hash", include_acceptance=True)
        assert session.scalar(select(func.count()).select_from(Project)) == project_count
        session.rollback()


def test_dev_data_removal_is_empty_without_sample_rows(clean_env: Env) -> None:
    from app.services import dev_data

    with clean_env.sessions() as session:
        report = dev_data.remove_sample_data(session)
        assert report.users
        assert report.projects == []
        assert session.scalar(select(func.count()).select_from(User)) == 0
        session.rollback()

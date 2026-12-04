"""Coverage for the small infrastructure modules: config, logging, rate limiting and models."""

from __future__ import annotations

import logging

import pytest
from slowapi import Limiter
from starlette.requests import Request

from app import logging_config, models, rate_limit
from app.config import Settings, get_settings


def test_settings_defaults_and_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)
    assert settings.app_env == "development"
    assert settings.app_host == "127.0.0.1"
    assert settings.app_port == 8000
    assert settings.database_path.name == "data.db"
    assert settings.audit_database_path.name == "audit.db"
    assert settings.backup_retention_days == 30
    assert settings.max_request_bytes == 1_048_576
    assert settings.login_ip_failure_limit == 60

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_PORT", "9001")
    monkeypatch.setenv("DATABASE_PATH", "somewhere/live.db")
    monkeypatch.setenv("MAX_REQUEST_BYTES", "2048")
    overridden = Settings(_env_file=None)
    assert overridden.app_env == "production"
    assert overridden.app_port == 9001
    assert overridden.database_path.name == "live.db"
    assert overridden.max_request_bytes == 2048


def test_settings_rejects_out_of_range_values() -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, login_ip_failure_limit=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, session_idle_timeout_minutes=0)


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()


def test_configure_logging_sets_root_level_and_handler() -> None:
    root = logging.getLogger()
    previous_handlers = list(root.handlers)
    previous_level = root.level
    try:
        logging_config.configure_logging("debug")
        assert root.level == logging.DEBUG
        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, logging.Formatter)

        logging_config.configure_logging("not-a-level")
        assert root.level == logging.INFO
    finally:
        root.handlers[:] = previous_handlers
        root.setLevel(previous_level)


def _request(client_host: str = "203.0.113.9") -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [],
            "client": (client_host, 1234),
        }
    )


def test_limiter_configuration_and_key_function() -> None:
    assert isinstance(rate_limit.limiter, Limiter)
    assert rate_limit.limiter._headers_enabled is False
    assert rate_limit.limiter._default_limits == []
    assert rate_limit.limiter._key_func(_request("198.51.100.4")) == "198.51.100.4"


def test_models_package_exports_every_model() -> None:
    expected = {
        "ActivityRetention",
        "ActivityType",
        "AppSetting",
        "AuditEvent",
        "AuditLog",
        "DailyEntry",
        "IdFloor",
        "Permission",
        "Project",
        "RequestLog",
        "Role",
        "RolePermission",
        "Team",
        "TestMetricEntry",
        "TestingCategory",
        "User",
        "UserCredential",
        "UserTeamAssignment",
    }
    assert expected.issubset(set(models.__all__))
    for name in models.__all__:
        assert hasattr(models, name), name
    assert (
        not hasattr(models.TestingCategory, "__test__") or models.TestingCategory.__test__ is False
    )


def test_model_modules_import_cleanly() -> None:
    from app.models import (
        base,
        daily,
        governance,
        id_allocation,
        identity,
        lookups,
        metrics,
        projects,
        system,
    )

    assert base.utc_now() is not None
    assert daily.DailyEntry.__tablename__ == "daily_entries"
    assert governance.Risk.__tablename__ == "risks"
    assert id_allocation.IdFloor is system.IdFloor
    assert identity.ACCOUNT_STATUSES == ("pending", "active", "rejected", "deactivated")
    assert lookups.ActivityType.__tablename__ == "activity_types"
    assert metrics.TestMetricEntry.__tablename__ == "test_metric_entries"
    assert projects.Project.__tablename__ == "projects"
    assert system.RequestLog.__tablename__ == "request_logs"

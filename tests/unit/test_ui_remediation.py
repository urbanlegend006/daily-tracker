"""Unit checks for UI remediation helpers: best-effort totals and audit formatting."""

from __future__ import annotations

from types import SimpleNamespace

from app.schemas.entries import validation_details
from app.services.comments_history import humanize_key
from app.services.daily_entries import best_effort_capacity_totals
from app.utils.formatting import audit_value, health_rule_value


def _settings() -> SimpleNamespace:
    return SimpleNamespace(
        standard_workday_hours=8,
        productive_flags={
            "meeting_productive": True,
            "training_productive": False,
            "admin_productive": False,
            "support_productive": True,
            "other_productive": False,
        },
    )


def test_best_effort_capacity_totals_handles_partial_and_invalid_values() -> None:
    totals = best_effort_capacity_totals(
        {
            "standard_capacity_hours": "8",
            "meeting_hours": "-2",
            "training_hours": "not-a-number",
            "works": [{"hours": "4"}, {"hours": "bad"}, "ignored", {"hours": "2"}],
        },
        _settings(),  # type: ignore[arg-type]
    )
    assert totals.project_min == 360
    assert totals.non_project_min == 0
    assert totals.available_min == 480
    assert totals.total_recorded_min == 360

    fallback = best_effort_capacity_totals({"standard_capacity_hours": "eight"}, _settings())  # type: ignore[arg-type]
    assert fallback.available_min == 480


def test_humanize_key_strips_internal_suffixes() -> None:
    assert humanize_key("blocker_id") == "Blocker"
    assert humanize_key("standard_capacity_min") == "Standard capacity"
    assert humanize_key("planned_bp") == "Planned"
    assert humanize_key("action_owner_id") == "Action owner"


def test_audit_value_humanizes_units_lists_lookup_codes_and_user_ids() -> None:
    assert health_rule_value("12.5") == "12.5"
    assert health_rule_value(42) == "42"
    assert audit_value(480, "standard_capacity_min") == "8.00 h"
    assert audit_value(7000, "planned_bp") == "70%"
    assert audit_value("['H-A2']", "rules") == "H-A2"
    assert audit_value(["H-A1", "H-A2"], "rules") == "H-A1, H-A2"
    assert audit_value("product_defect_suspected", "failure_category") == (
        "Product defect suspected"
    )
    assert audit_value(4, "action_owner_id", {4: "Demo Engineer 1"}, {}) == "Demo Engineer 1"
    assert audit_value(4, "review_owner_id", {4: "Demo Lead"}, {}) == "Demo Lead"
    assert audit_value("amber", "calculated_health") == "Amber"
    assert audit_value("not-a-number", "planned_bp") == "not-a-number"
    assert audit_value("not-a-number", "standard_capacity_min") == "not-a-number"
    assert audit_value("[,]", "rules") == "[,]"
    assert audit_value("—") == "-"
    assert audit_value("plain") == "plain"


def test_validation_details_formats_url_errors_for_people() -> None:
    from pydantic import BaseModel, HttpUrl, ValidationError

    class LinkModel(BaseModel):
        url: HttpUrl

    try:
        LinkModel(url="not a url")  # type: ignore[arg-type]
    except ValidationError as error:
        details = validation_details(error)
    else:  # pragma: no cover - pydantic always raises for an invalid URL
        raise AssertionError("expected validation failure")
    assert details[0].message == "Enter a valid URL."

"""Unit tests for small helpers introduced by the UI/UX improvement plan."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

from app.routes.common import build_query_url
from app.routes.dashboard import _team_redirect_url
from app.routes.raid import _cell_filter
from app.services.dashboard import build_next_actions


def _entry(entry_id: int, code: str, work_date: date = date(2026, 11, 16)) -> Any:
    return SimpleNamespace(id=entry_id, entry_code=code, user_id=7, work_date=work_date)


def _action_item(item_id: int, description: str, due: date = date(2026, 11, 10)) -> Any:
    return SimpleNamespace(id=item_id, description=description, due_date=due)


def _followup(item_id: int, summary: str, due: datetime | None = None) -> Any:
    return SimpleNamespace(id=item_id, failure_summary=summary, due_at=due)


def _project(project_id: int, code: str, name: str, health: str) -> Any:
    return SimpleNamespace(id=project_id, code=code, name=name, current_health=health)


def test_build_next_actions_personal_orders_and_caps() -> None:
    personal: dict[str, Any] = {
        "today": date(2026, 11, 20),
        "overdue_actions": [_action_item(1, "Fix overdue item")],
        "pending_followups": [_followup(2, "Investigate failure")],
    }
    team: dict[str, Any] = {
        "names": {7: "Jane Doe"},
        "awaiting_review": [_entry(3, "DE-000003")],
        "overdue_actions": [],
        "pending_followups": [],
        "project_names": {},
        "at_risk": [],
        "blockers": [],
    }
    actions = build_next_actions(personal, team, scope="personal", can_review=True)
    assert [action["kind"] for action in actions] == ["review", "overdue_action", "followup"]
    assert actions[0]["title"] == "Review DE-000003"
    assert actions[0]["meta"] == "Jane Doe · 16 Nov 2026 · 4 d old"
    assert actions[0]["tone"] == "blue"
    assert actions[1]["label"] == "Overdue"
    assert actions[1]["tone"] == "red"
    assert actions[2]["meta"] == "Failed-test follow-up · due No due date"
    # Without review permission the review entry is excluded.
    filtered = build_next_actions(personal, team, scope="personal", can_review=False)
    assert [action["kind"] for action in filtered] == ["overdue_action", "followup"]
    assert (
        build_next_actions(personal, team, scope="personal", can_review=True, limit=1)[0]["kind"]
        == "review"
    )


def test_build_next_actions_team_priority_and_tones() -> None:
    personal: dict[str, Any] = {"today": date(2026, 11, 20)}
    team: dict[str, Any] = {
        "names": {7: "Jane Doe"},
        "awaiting_review": [_entry(3, "DE-000003")],
        "overdue_actions": [_action_item(1, "Team overdue")],
        "pending_followups": [_followup(2, "Team follow-up", datetime(2026, 11, 21, 9, 30))],
        "project_names": {10: "P10", 11: "P11"},
        "at_risk": [
            _project(10, "P10", "Amber project", "amber"),
            _project(11, "P11", "Unknown health", "not_assessed"),
        ],
        "blockers": [
            SimpleNamespace(id=4, title="Critical blocker", project_id=10, severity="critical"),
            SimpleNamespace(id=5, title="Low blocker", project_id=11, severity="low"),
        ],
    }
    actions = build_next_actions(personal, team, scope="team", can_review=True, limit=10)
    assert [action["kind"] for action in actions] == [
        "review",
        "overdue_action",
        "followup",
        "at_risk",
        "at_risk",
        "blocker",
        "blocker",
    ]
    assert actions[2]["meta"] == "Failed-test follow-up · due 21 Nov 2026 09:30"
    assert actions[3]["tone"] == "amber"
    assert actions[4]["tone"] == "amber"
    assert actions[5]["tone"] == "red"
    assert actions[5]["meta"] == "Active blocker · P10"
    assert actions[6]["tone"] == "amber"
    assert actions[6]["meta"] == "Active blocker · P11"


def test_build_next_actions_empty_when_no_data() -> None:
    assert build_next_actions({"today": date(2026, 11, 20)}, None) == []
    team: dict[str, Any] = {
        "names": {},
        "awaiting_review": [],
        "overdue_actions": [],
        "pending_followups": [],
        "project_names": {},
        "at_risk": [],
        "blockers": [],
    }
    assert build_next_actions({"today": date(2026, 11, 20)}, team, scope="team") == []


def test_build_query_url_preserves_drops_and_overrides() -> None:
    params = {"q": "test", "status": "active", "empty": "", "none": None, "multi": ["a", "b"]}
    url = build_query_url("/projects", params, drop=["status"])
    assert url == "/projects?q=test&multi=a&multi=b"
    assert build_query_url("/projects", params, drop=["q"], page=2) == (
        "/projects?status=active&multi=a&multi=b&page=2"
    )
    # Passing None as an override removes an existing key.
    assert build_query_url("/projects", {"page": "2", "q": "x"}, page=None) == "/projects?q=x"
    assert build_query_url("/projects") == "/projects"
    assert build_query_url("/projects", {"q": "x"}) == "/projects?q=x"


def test_build_query_url_accepts_callable_params_and_empty_overrides() -> None:
    assert build_query_url("/raid", lambda: {"tab": "risks", "page": "3"}, page=None) == (
        "/raid?tab=risks"
    )
    assert build_query_url("/raid", lambda: {"tab": "risks"}, probability=None) == "/raid?tab=risks"
    assert build_query_url("/raid", {"tab": "risks"}, impact=[1, 2]) == (
        "/raid?tab=risks&impact=1&impact=2"
    )


def test_team_redirect_url_preserves_only_allowlisted_filters() -> None:
    form = {
        "team_period": "custom",
        "start_date": "2026-11-01",
        "end_date": "2026-11-30",
        "user_id": "5",
        "evil": "../outside",
        "project_id": "  ",
    }
    assert _team_redirect_url(form) == (
        "/?team_tab=1&team_period=custom&start_date=2026-11-01&end_date=2026-11-30&user_id=5"
        "#team-heading"
    )
    assert _team_redirect_url(object()) == "/?team_tab=1#team-heading"


def test_raid_cell_filter_validation() -> None:
    assert _cell_filter("1") == 1
    assert _cell_filter("5") == 5
    assert _cell_filter("0") is None
    assert _cell_filter("6") is None
    assert _cell_filter("abc") is None
    assert _cell_filter("") is None
    assert _cell_filter(None) is None

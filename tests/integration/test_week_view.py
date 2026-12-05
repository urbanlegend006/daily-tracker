"""Read-only week grid at /entries?week= (UI-5)."""

from datetime import date

from sqlalchemy import select

from app.models import DailyEntry, User
from tests.conftest import Env


def _john_entry_id(env: Env, work_date: date) -> int:
    with env.sessions() as session:
        entry_id = session.scalar(
            select(DailyEntry.id)
            .join(User, User.id == DailyEntry.user_id)
            .where(User.username == "john", DailyEntry.work_date == work_date)
        )
    assert entry_id is not None
    return entry_id


def test_week_view_shows_entries_and_navigation(env: Env) -> None:
    env.login("john")
    entry_id = _john_entry_id(env, date(2026, 11, 16))

    response = env.client.get("/entries?week=2026-11-16")
    assert response.status_code == 200
    assert "Read-only overview" in response.text
    assert f"/entries/{entry_id}" in response.text
    assert "This week" in response.text
    assert "List view" in response.text
    assert "week=" in response.text
    assert "Week total" in response.text


def test_week_view_flags_missing_weekdays_and_links_to_add(env: Env) -> None:
    env.login("john")
    response = env.client.get("/entries?week=2026-11-16")
    assert response.status_code == 200
    assert "Missing" in response.text
    assert "/entries/new?work_date=" in response.text


def test_week_view_falls_back_on_invalid_anchor(env: Env) -> None:
    env.login("john")
    response = env.client.get("/entries?week=not-a-date")
    assert response.status_code == 200
    assert "Read-only overview" in response.text

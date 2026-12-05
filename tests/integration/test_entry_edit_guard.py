"""E1: only Draft and Returned entries may be edited or (re)submitted.

Regression guard for the data-integrity gap where an owner could overwrite a Submitted,
Reviewed or Locked entry (and resubmit it) through the shared ``save_entry`` path used by
both the HTML form and ``/api/v1``.
"""

from sqlalchemy import select

from app.models import ActivityType, DailyEntry, Project
from tests.conftest import Env


def _headers(env: Env) -> dict[str, str]:
    return {"x-csrf-token": env.token()}


def _ids(env: Env) -> tuple[int, int]:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == "P1"))
        activity_id = session.scalar(
            select(ActivityType.id).where(ActivityType.code == "documentation")
        )
    assert project_id is not None and activity_id is not None
    return project_id, activity_id


def _body(env: Env, work_date: str) -> dict[str, object]:
    project_id, activity_id = _ids(env)
    return {
        "work_date": work_date,
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "works": [
            {
                "project_id": project_id,
                "activity_type_id": activity_id,
                "title": "Guard work",
                "hours": "8",
            }
        ],
    }


def _set_status(env: Env, entry_id: int, status: str) -> int:
    with env.sessions() as session:
        entry = session.get(DailyEntry, entry_id)
        assert entry is not None
        entry.status = status
        session.commit()
        return entry.version


def _edit(env: Env, entry_id: int, body: dict[str, object], version: int, *, submit: bool = False):
    suffix = "?submit=true" if submit else ""
    return env.client.put(
        f"/api/v1/daily-entries/{entry_id}{suffix}",
        json={**body, "version": version},
        headers=_headers(env),
    )


def _create_draft(env: Env, work_date: str) -> int:
    created = env.client.post(
        "/api/v1/daily-entries", json=_body(env, work_date), headers=_headers(env)
    )
    assert created.status_code == 201, created.text
    return int(created.json()["id"])


def test_owner_cannot_edit_or_resubmit_non_editable_entry(env: Env) -> None:
    env.login("john")
    entry_id = _create_draft(env, "2026-12-01")
    body = _body(env, "2026-12-01")

    # A Draft stays editable.
    draft_version = _set_status(env, entry_id, "draft")
    assert _edit(env, entry_id, body, draft_version).status_code == 200

    for status in ("submitted", "reviewed", "locked"):
        version = _set_status(env, entry_id, status)
        blocked = _edit(env, entry_id, body, version)
        assert blocked.status_code == 409, (status, blocked.text)
        assert blocked.json()["error"]["code"] == "entry_not_editable", (status, blocked.json())

        resubmit = _edit(env, entry_id, body, version, submit=True)
        assert resubmit.status_code == 409, (status, resubmit.text)
        assert resubmit.json()["error"]["code"] == "entry_not_editable", (status, resubmit.json())


def test_owner_can_edit_returned_entry(env: Env) -> None:
    env.login("john")
    entry_id = _create_draft(env, "2026-12-02")
    version = _set_status(env, entry_id, "returned")
    response = _edit(env, entry_id, _body(env, "2026-12-02"), version)
    assert response.status_code == 200, response.text

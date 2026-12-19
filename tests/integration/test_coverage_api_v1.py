"""Extra coverage for the versioned JSON API (/api/v1)."""

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.models import Project, ProjectWorkEntry
from tests.conftest import Env


def _project(env: Env, code: str) -> int:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == code))
        assert project_id is not None
        return project_id


def _headers(env: Env, **extra: str) -> dict[str, str]:
    return {"x-csrf-token": env.token(), **extra}


def _project_body(env: Env, code: str = "API1") -> dict[str, str]:
    return {
        "code": code,
        "name": f"{code} project",
        "start_date": "2026-01-01",
        "planned_end_date": "2026-12-31",
        "engineering_lead_id": str(env.user_id("validation-lead")),
    }


def test_api_identity_projects_children_and_scope(env: Env) -> None:
    assert env.client.get("/api/v1/users").status_code == 401
    env.login("admin1")
    assert env.client.get("/api/v1/users?active=true&page_size=200").status_code == 200
    assert env.client.get("/api/v1/users?page=0").status_code == 422
    assert env.client.get("/api/v1/users?page_size=201").status_code == 422
    assert env.client.get(f"/api/v1/users/{env.user_id('john')}").status_code == 200
    assert env.client.get("/api/v1/users/999999").status_code == 404
    assert env.client.get("/api/v1/teams").status_code == 200
    assert env.client.get("/api/v1/roles").status_code == 200

    admin_headers = _headers(env)
    created = env.client.post("/api/v1/projects", json=_project_body(env), headers=admin_headers)
    assert created.status_code == 201, created.text
    project = created.json()
    project_id, version = project["id"], project["version"]
    assert created.headers["location"] == f"/api/v1/projects/{project_id}"
    duplicate = env.client.post("/api/v1/projects", json=_project_body(env), headers=admin_headers)
    assert duplicate.status_code == 409
    missing = env.client.post("/api/v1/projects", json={"code": "BAD"}, headers=admin_headers)
    assert missing.status_code == 422
    too_long = env.client.post(
        "/api/v1/projects",
        json=_project_body(env, "API2"),
        headers={**admin_headers, "idempotency-key": "k" * 129},
    )
    assert too_long.status_code == 422
    key = {"idempotency-key": "api-project-key"}
    first = env.client.post(
        "/api/v1/projects", json=_project_body(env, "API2"), headers={**admin_headers, **key}
    )
    assert first.status_code == 201, first.text
    unassigned_project_id = first.json()["id"]
    repeat = env.client.post(
        "/api/v1/projects", json=_project_body(env, "API2"), headers={**admin_headers, **key}
    )
    assert repeat.status_code == 409 and repeat.json()["error"]["code"] == "already_processed"

    env.login("engineer2")
    assert env.client.get("/api/v1/roles").status_code == 403
    assert env.client.get("/api/v1/audit-logs").status_code == 403
    assert env.client.get("/api/v1/settings").status_code == 403

    env.login("validation-lead")
    headers = _headers(env)
    for url in (
        "/api/v1/projects?status=active&health=not_assessed&sort=-code",
        "/api/v1/projects?sort=not-a-column&page_size=10",
    ):
        assert env.client.get(url).status_code == 200, url
    assert env.client.get("/api/v1/projects/999999").status_code == 404

    updated = env.client.put(
        f"/api/v1/projects/{project_id}",
        json={**_project_body(env), "name": "API1 updated", "version": version},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    stale = env.client.put(
        f"/api/v1/projects/{project_id}",
        json={**_project_body(env), "version": 0},
        headers=headers,
    )
    assert stale.status_code == 409

    assert env.client.get(f"/api/v1/projects/{project_id}/assignments").status_code == 200
    assert env.client.get(f"/api/v1/projects/{project_id}/not-a-kind").status_code == 404
    bad_assignment = env.client.post(
        f"/api/v1/projects/{project_id}/assignments",
        json={"user_id": 999999, "start_date": "2026-01-02"},
        headers=headers,
    )
    assert bad_assignment.status_code == 422
    assignment = env.client.post(
        f"/api/v1/projects/{project_id}/assignments",
        json={"user_id": env.user_id("engineer2"), "start_date": "2026-01-02"},
        headers=headers,
    )
    assert assignment.status_code == 201, assignment.text
    assignment_data = assignment.json()
    missing_item = env.client.put(
        f"/api/v1/projects/{project_id}/assignments/999999",
        json={"user_id": env.user_id("engineer2"), "start_date": "2026-01-02"},
        headers=headers,
    )
    assert missing_item.status_code == 404
    assignment_update = env.client.put(
        f"/api/v1/projects/{project_id}/assignments/{assignment_data['id']}",
        json={
            "user_id": env.user_id("engineer2"),
            "start_date": "2026-01-02",
            "version": assignment_data["version"],
        },
        headers=headers,
    )
    assert assignment_update.status_code == 200, assignment_update.text

    assert env.client.get(f"/api/v1/projects/{project_id}/deliverables").status_code == 200
    bad_deliverable = env.client.post(
        f"/api/v1/projects/{project_id}/deliverables",
        json={
            "name": "Bad",
            "planned_date": "2026-03-01",
            "status": "not_started",
            "acceptance_status": "accepted",
        },
        headers=headers,
    )
    assert bad_deliverable.status_code == 422
    deliverable = env.client.post(
        f"/api/v1/projects/{project_id}/deliverables",
        json={
            "name": "Coverage deliverable",
            "planned_date": "2026-03-01",
            "status": "delivered",
            "acceptance_status": "accepted",
        },
        headers=headers,
    )
    assert deliverable.status_code == 201, deliverable.text
    deliverable_data = deliverable.json()
    deliverable_update = env.client.put(
        f"/api/v1/projects/{project_id}/deliverables/{deliverable_data['id']}",
        json={
            "name": "Coverage deliverable updated",
            "planned_date": "2026-03-01",
            "status": "delivered",
            "acceptance_status": "accepted",
            "version": deliverable_data["version"],
        },
        headers=headers,
    )
    assert deliverable_update.status_code == 200

    env.login("engineer2")
    # Active projects are readable by all users by default.
    assert env.client.get(f"/api/v1/projects/{unassigned_project_id}").status_code == 200


def test_api_entries_followups_and_raid(env: Env) -> None:
    john_id = env.login("john")
    headers = _headers(env)
    p1 = _project(env, "P1")
    with env.sessions() as session:
        from app.models import ActivityType

        activity_id = session.scalar(
            select(ActivityType.id).where(ActivityType.code == "documentation")
        )
        assert activity_id is not None
    body = {
        "work_date": "2026-11-17",
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "works": [
            {
                "project_id": p1,
                "activity_type_id": activity_id,
                "title": "API coverage work",
                "hours": "8",
            }
        ],
    }
    assert env.client.post("/api/v1/daily-entries", json=body).status_code == 403
    created = env.client.post("/api/v1/daily-entries", json=body, headers=headers)
    assert created.status_code == 201, created.text
    entry = created.json()
    entry_id, version = entry["id"], entry["version"]
    assert entry["entry_code"] == f"DE-{entry_id:06d}"
    assert entry["works"][0]["work_code"].startswith("WT-")
    assert created.headers["location"] == f"/api/v1/daily-entries/{entry_id}"
    duplicate = env.client.post("/api/v1/daily-entries", json=body, headers=headers)
    assert duplicate.status_code == 409
    invalid = env.client.post(
        "/api/v1/daily-entries",
        json={**body, "work_date": "2026-11-19", "meeting_hours": "-1"},
        headers=headers,
    )
    assert invalid.status_code == 422
    empty_submit = env.client.post(
        "/api/v1/daily-entries?submit=true",
        json={
            "work_date": "2026-11-20",
            "job_function": "Automation Engineer",
            "standard_capacity_hours": "8",
            "works": [],
        },
        headers=headers,
    )
    assert empty_submit.status_code == 422
    assert env.client.get("/api/v1/daily-entries/999999").status_code == 404
    stale = env.client.put(
        f"/api/v1/daily-entries/{entry_id}",
        json={**body, "version": 0},
        headers=headers,
    )
    assert stale.status_code == 409
    updated = env.client.put(
        f"/api/v1/daily-entries/{entry_id}",
        json={**body, "general_notes": "updated", "version": version},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert env.client.get(f"/api/v1/daily-entries/{entry_id}/work-entries").status_code == 200
    work_id = updated.json()["works"][0]["id"]
    assert env.client.get(f"/api/v1/work-entries/{work_id}/metrics").status_code == 200
    assert env.client.get("/api/v1/work-entries/999999/metrics").status_code == 404

    submitted = env.client.post(
        "/api/v1/daily-entries?submit=true",
        json={**body, "work_date": "2026-11-18"},
        headers=headers,
    )
    assert submitted.status_code == 201, submitted.text
    submitted_id = submitted.json()["id"]
    invalid_transition = env.client.post(
        f"/api/v1/daily-entries/{submitted_id}/transitions",
        json={"action": "not-an-action"},
        headers=headers,
    )
    assert invalid_transition.status_code == 422
    env.login("validation-lead")
    lead_headers = _headers(env)
    reviewed = env.client.post(
        f"/api/v1/daily-entries/{submitted_id}/transitions",
        json={"action": "review"},
        headers=lead_headers,
    )
    assert reviewed.status_code == 200 and reviewed.json()["status"] == "reviewed"
    assert (
        env.client.post(
            f"/api/v1/daily-entries/{submitted_id}/transitions",
            json={"action": "review"},
            headers=lead_headers,
        ).status_code
        == 409
    )
    env.login("john")
    assert env.client.get(f"/api/v1/daily-entries/{submitted_id}").status_code == 200
    env.login("engineer2")
    # Out-of-scope entries look missing so their existence is not revealed.
    assert env.client.get(f"/api/v1/daily-entries/{submitted_id}").status_code == 404

    env.login("john")
    headers = _headers(env)
    followups = env.client.get("/api/v1/follow-ups?review_status=review&overdue=true&page_size=10")
    assert followups.status_code == 200
    no_target = env.client.post(
        "/api/v1/follow-ups",
        json={
            "failure_summary": "No project selected",
            "failure_category": "environment",
            "review_owner_id": john_id,
            "target_review_date": date.today().isoformat(),
        },
        headers=headers,
    )
    assert no_target.status_code == 422
    missing_work = env.client.post(
        "/api/v1/follow-ups",
        json={
            "work_entry_id": 999999,
            "failure_summary": "Missing work reference",
            "failure_category": "environment",
            "review_owner_id": john_id,
            "target_review_date": date.today().isoformat(),
        },
        headers=headers,
    )
    assert missing_work.status_code == 404
    missing_entry = env.client.post(
        "/api/v1/follow-ups",
        json={
            "daily_entry_id": 999999,
            "failure_summary": "Missing entry reference",
            "failure_category": "environment",
            "review_owner_id": john_id,
            "target_review_date": date.today().isoformat(),
        },
        headers=headers,
    )
    assert missing_entry.status_code == 422
    followup_body = {
        "project_id": p1,
        "failure_summary": "API standalone coverage follow-up",
        "affected_tests": 1,
        "failure_category": "environment",
        "review_status": "open",
        "review_owner_id": john_id,
        "target_review_date": (date.today() + timedelta(days=1)).isoformat(),
    }
    followup = env.client.post("/api/v1/follow-ups", json=followup_body, headers=headers)
    assert followup.status_code == 201, followup.text
    followup_id, followup_version = followup.json()["id"], followup.json()["version"]
    missing_followup = env.client.put(
        "/api/v1/follow-ups/999999", json=followup_body, headers=headers
    )
    assert missing_followup.status_code == 404
    stale_followup = env.client.put(
        f"/api/v1/follow-ups/{followup_id}",
        json={**followup_body, "version": 99},
        headers=headers,
    )
    assert stale_followup.status_code == 409
    updated_followup = env.client.put(
        f"/api/v1/follow-ups/{followup_id}",
        json={**followup_body, "version": followup_version, "comments": "updated"},
        headers=headers,
    )
    assert updated_followup.status_code == 200, updated_followup.text
    env.login("engineer2")
    assert (
        env.client.put(
            f"/api/v1/follow-ups/{followup_id}",
            json={**followup_body, "version": followup_version + 1},
            headers=_headers(env),
        ).status_code
        == 403
    )

    env.login("john")
    headers = _headers(env)
    assert env.client.get("/api/v1/raid/not-a-kind").status_code == 404
    assert env.client.get(f"/api/v1/raid/risks?project_id={p1}&status=open").status_code == 200
    risk_body = {
        "project_id": p1,
        "title": "API coverage risk",
        "probability": 1,
        "impact": 1,
        "identified_date": date.today().isoformat(),
        "status": "open",
    }
    invalid_risk = env.client.post(
        "/api/v1/raid/risks",
        json={**risk_body, "probability": 5, "impact": 5},
        headers=headers,
    )
    assert invalid_risk.status_code == 422
    risk = env.client.post("/api/v1/raid/risks", json=risk_body, headers=headers)
    assert risk.status_code == 201, risk.text
    risk_id, risk_version = risk.json()["id"], risk.json()["version"]
    missing_risk = env.client.put("/api/v1/raid/risks/999999", json=risk_body, headers=headers)
    assert missing_risk.status_code == 404
    env.login("engineer2")
    assert (
        env.client.put(
            f"/api/v1/raid/risks/{risk_id}", json=risk_body, headers=_headers(env)
        ).status_code
        == 403
    )
    env.login("john")
    headers = _headers(env)
    stale_risk = env.client.put(
        f"/api/v1/raid/risks/{risk_id}",
        json={**risk_body, "version": 99},
        headers=headers,
    )
    assert stale_risk.status_code == 409
    updated_risk = env.client.put(
        f"/api/v1/raid/risks/{risk_id}",
        json={**risk_body, "version": risk_version},
        headers=headers,
    )
    assert updated_risk.status_code == 200, updated_risk.text


def test_api_dashboards_exports_settings_audit_and_validation(env: Env) -> None:
    env.login("manager")
    assert env.client.get("/api/v1/dashboards/personal").status_code == 200
    assert env.client.get("/api/v1/dashboards/team?work_date=2026-11-16").status_code == 200
    assert env.client.get("/api/v1/exports/daily-activity").status_code == 200
    assert env.client.get("/api/v1/exports/not-a-dataset").status_code == 404
    assert (
        env.client.get(
            "/api/v1/exports/project-effort?start_date=2020-01-01&end_date=2026-11-30"
        ).status_code
        == 422
    )
    assert env.client.get("/api/v1/audit-logs?entity_type=user&entity_id=1").status_code == 200
    assert env.client.get("/api/v1/audit-logs?page=0").status_code == 422
    assert env.client.get("/api/v1/settings").status_code == 403

    env.login("admin1")
    headers = _headers(env)
    assert env.client.get("/api/v1/settings").status_code == 200
    unknown = env.client.put("/api/v1/settings/not-a-setting", json={"value": "x"}, headers=headers)
    assert unknown.status_code == 422
    invalid = env.client.put(
        "/api/v1/settings/standard_workday_hours", json={"value": "99"}, headers=headers
    )
    assert invalid.status_code == 422
    saved = env.client.put(
        "/api/v1/settings/standard_workday_hours", json={"value": "7.5"}, headers=headers
    )
    assert saved.status_code == 200 and saved.json() == {
        "key": "standard_workday_hours",
        "value": 7.5,
    }
    assert env.client.get("/api/v1/audit-logs?page_size=200").status_code == 200
    assert env.client.get("/api/openapi.json").status_code == 200

    env.login("john")
    assert env.client.get("/api/v1/audit-logs").status_code == 403
    assert env.client.get("/api/v1/settings").status_code == 403


def test_api_project_metrics_health_and_child_error_paths(env: Env) -> None:
    env.login("engineer2")
    assert env.client.get("/api/v1/teams").status_code == 200

    env.login("admin1")
    headers = _headers(env)
    p1 = _project(env, "P1")
    assert env.client.get(f"/api/v1/projects/{p1}/snapshots").status_code == 200
    snapshot = env.client.post(
        f"/api/v1/projects/{p1}/snapshot",
        json={"manual_values_pct": {"requirements_planning": 50}},
        headers=headers,
    )
    assert snapshot.status_code == 201, snapshot.text
    assert env.client.get(f"/api/v1/projects/{p1}/health-history").status_code == 200
    assert (
        env.client.post(f"/api/v1/projects/{p1}/health/recalculate", headers=headers).status_code
        == 201
    )
    override = env.client.post(
        f"/api/v1/projects/{p1}/progress-override",
        json={"value_pct": 55, "reason": "Coverage override", "until": date.today().isoformat()},
        headers=headers,
    )
    assert override.status_code == 201, override.text
    missing_value = env.client.post(
        f"/api/v1/projects/{p1}/progress-override",
        json={"reason": "Coverage override", "until": date.today().isoformat()},
        headers=headers,
    )
    assert missing_value.status_code == 422
    health = env.client.post(
        f"/api/v1/projects/{p1}/health-override",
        json={
            "health": "amber",
            "reason": "Coverage health override",
            "until": date.today().isoformat(),
        },
        headers=headers,
    )
    assert health.status_code == 201, health.text

    assert (
        env.client.post(f"/api/v1/projects/{p1}/not-a-kind", json={}, headers=headers).status_code
        == 404
    )
    assert (
        env.client.put(f"/api/v1/projects/{p1}/not-a-kind/1", json={}, headers=headers).status_code
        == 404
    )
    assert env.client.get("/api/v1/search/activity?work_date=2026-11-16").status_code == 200
    assert env.client.post("/api/v1/raid/not-a-kind", json={}, headers=headers).status_code == 404
    assert env.client.put("/api/v1/raid/not-a-kind/1", json={}, headers=headers).status_code == 404


def test_api_followup_update_branches(env: Env) -> None:
    from app.models import FailureFollowUp

    env.login("admin1")
    headers = _headers(env)
    with env.sessions() as session:
        followup = session.scalar(
            select(FailureFollowUp).where(FailureFollowUp.daily_entry_id.is_not(None))
        )
        assert followup is not None
        followup_id = followup.id
        project_id = followup.project_id
    body = {
        "project_id": project_id,
        "failure_summary": "Admin updated coverage follow-up",
        "affected_tests": 1,
        "failure_category": "environment",
        "review_status": "open",
        "review_owner_id": env.user_id("validation-lead"),
        "target_review_date": (date.today() + timedelta(days=1)).isoformat(),
    }
    updated = env.client.put(f"/api/v1/follow-ups/{followup_id}", json=body, headers=headers)
    assert updated.status_code == 200, updated.text

    env.login("john")
    headers = _headers(env)
    closed = env.client.post(
        "/api/v1/follow-ups",
        json={
            **body,
            "failure_summary": "Closed follow-up without review permission",
            "review_status": "closed",
            "resolution": "Coverage resolution",
        },
        headers=headers,
    )
    assert closed.status_code == 403


def test_api_direct_permission_edges(env: Env, monkeypatch) -> None:
    from types import SimpleNamespace

    from app.api import v1
    from app.domain.errors import DomainError
    from app.models import DailyEntry, FailureFollowUp, ProjectWorkEntry, User

    class Access:
        def __init__(
            self, *, entry: bool = True, project: bool = True, deny: set[str] | None = None
        ):
            self.entry = entry
            self.project = project
            self.deny = deny or set()

        def require(self, code: str) -> None:
            if code in self.deny:
                raise DomainError("forbidden", "Denied by coverage.", status_code=403)

        def can_on_entry(self, _code: str, _entry: object) -> bool:
            return self.entry

        def can_on_project(self, _code: str, _project_id: int) -> bool:
            return self.project

        def scope(self, _code: str) -> str:
            return "own"

    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        work = session.scalar(select(ProjectWorkEntry))
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == john.id))
        assert work is not None and entry is not None
        standalone = FailureFollowUp(
            project_id=work.project_id,
            failure_summary="Direct standalone follow-up",
            affected_tests=1,
            failure_category="environment",
            root_cause_status="not_started",
            review_status="open",
            review_owner_id=john.id,
            target_review_date=date.today() + timedelta(days=1),
            target_review_time=time(17, 0),
            due_at=datetime.now(),
            priority="medium",
            created_by_id=john.id,
        )
        session.add(standalone)
        session.flush()
        ctx = SimpleNamespace(
            session=session, request=None, actor=john, access=Access(deny={"entry.submit"})
        )
        with pytest.raises(DomainError):
            v1.update_entry(entry.id, {}, submit=True, ctx=ctx)

        body = {
            "project_id": standalone.project_id,
            "failure_summary": "API permission coverage",
            "affected_tests": 1,
            "failure_category": "environment",
            "review_status": "open",
            "review_owner_id": john.id,
            "target_review_date": (date.today() + timedelta(days=1)).isoformat(),
        }
        ctx = SimpleNamespace(session=session, request=None, actor=john, access=Access(entry=False))
        with pytest.raises(DomainError) as work_error:
            v1.create_followup({**body, "work_entry_id": work.id}, ctx)
        assert work_error.value.code == "forbidden"

        with pytest.raises(DomainError) as entry_error:
            v1.create_followup({**body, "daily_entry_id": entry.id}, ctx)
        assert entry_error.value.code == "forbidden"
        with pytest.raises(DomainError) as missing_entry:
            v1.create_followup({**body, "daily_entry_id": 999999}, ctx)
        assert missing_entry.value.code == "entry_not_found"

        ctx = SimpleNamespace(
            session=session, request=None, actor=john, access=Access(project=False)
        )
        with pytest.raises(DomainError):
            v1.create_followup(body, ctx)

        original_parse = v1.parse
        monkeypatch.setattr(
            v1,
            "parse",
            lambda *_args: SimpleNamespace(
                work_entry_id=None, daily_entry_id=None, project_id=None, review_status="open"
            ),
        )
        with pytest.raises(DomainError) as missing_project:
            v1.create_followup(body, ctx)
        assert missing_project.value.code == "project_not_found"
        monkeypatch.setattr(v1, "parse", original_parse)

        ctx = SimpleNamespace(
            session=session,
            request=None,
            actor=john,
            access=Access(deny={"followup.review"}),
        )
        with pytest.raises(DomainError):
            v1.create_followup({**body, "review_status": "closed"}, ctx)

        update_body = {
            **body,
            "version": standalone.version,
            "review_status": "closed",
            "resolution": "Coverage resolved",
        }
        with pytest.raises(DomainError):
            v1.update_followup(standalone.id, update_body, ctx)


def test_api_followup_update_standalone_and_work_branches(env: Env) -> None:
    from app.models import FailureFollowUp

    env.login("admin1")
    headers = _headers(env)
    with env.sessions() as session:
        work = session.scalar(select(ProjectWorkEntry))
        lead_id = env.user_id("validation-lead")
        assert work is not None
        common = {
            "project_id": work.project_id,
            "failure_summary": "Created for API update coverage",
            "affected_tests": 1,
            "failure_category": "environment",
            "root_cause_status": "not_started",
            "review_status": "open",
            "review_owner_id": lead_id,
            "target_review_date": date.today() + timedelta(days=1),
            "target_review_time": time(17, 0),
            "due_at": datetime.now(),
            "priority": "medium",
            "created_by_id": lead_id,
        }
        standalone = FailureFollowUp(**common)
        work_followup = FailureFollowUp(
            **common,
            daily_entry_id=work.daily_entry_id,
            work_entry_id=work.id,
        )
        session.add_all([standalone, work_followup])
        session.commit()
        standalone_id, project_id = standalone.id, standalone.project_id
        work_id = work_followup.id
        owner_id = lead_id
    body = {
        "project_id": project_id,
        "failure_summary": "Standalone admin update",
        "affected_tests": 1,
        "failure_category": "environment",
        "review_status": "open",
        "review_owner_id": owner_id,
        "target_review_date": (date.today() + timedelta(days=1)).isoformat(),
    }
    assert (
        env.client.put(
            f"/api/v1/follow-ups/{standalone_id}", json=body, headers=headers
        ).status_code
        == 200
    )

    no_project = {key: value for key, value in body.items() if key != "project_id"}
    no_project["failure_summary"] = "Work follow-up without project"
    response = env.client.put(f"/api/v1/follow-ups/{work_id}", json=no_project, headers=headers)
    assert response.status_code == 200, response.text


def test_api_entry_outside_scope_is_not_found(env: Env) -> None:
    from app.models import DailyEntry

    env.login("admin1")
    with env.sessions() as session:
        other_entry = session.scalar(
            select(DailyEntry.id).where(DailyEntry.user_id == env.user_id("john"))
        )
    assert other_entry is not None
    env.logout()
    env.login("engineer2")
    assert env.client.get(f"/api/v1/daily-entries/{other_entry}").status_code == 404
    assert (
        env.client.post(
            f"/api/v1/daily-entries/{other_entry}/transitions",
            json={"action": "review"},
            headers=_headers(env),
        ).status_code
        == 404
    )

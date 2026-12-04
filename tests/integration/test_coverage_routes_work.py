"""Extra route coverage for entries, projects, RAID, follow-ups, comments, notifications,
search and exports."""

from datetime import date, timedelta

from sqlalchemy import select

from app.models import (
    ActionItem,
    DailyEntry,
    FailureFollowUp,
    Notification,
    Project,
    ProjectAssignment,
    ProjectDeliverable,
    ProjectWorkEntry,
    Risk,
)
from tests.conftest import Env
from tests.integration.test_entry_workflow import (
    created_entry,
    entry_form,
    lookup,
)


def _project(env: Env, code: str) -> Project:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == code))
        assert project is not None
        session.expunge(project)
        return project


def _entry(env: Env, username: str) -> DailyEntry:
    with env.sessions() as session:
        user_id = env.user_id(username)
        entry = session.scalar(
            select(DailyEntry).where(DailyEntry.user_id == user_id).order_by(DailyEntry.id)
        )
        assert entry is not None
        session.expunge(entry)
        return entry


def test_entry_pages_validation_and_permission_branches(env: Env) -> None:
    env.login("john")
    assert env.client.get("/entries?status=draft&page=bad").status_code == 200
    existing = env.client.get("/entries/new?work_date=2026-11-16", follow_redirects=False)
    assert existing.status_code == 303 and existing.headers["location"].startswith("/entries/")

    broken = entry_form("2026-11-19", [], works_json="{not json")
    invalid = env.post("/entries", broken)
    assert invalid.status_code == 422 and "could not be read" in invalid.text
    partial = env.post("/entries/partials/totals", broken)
    assert partial.status_code == 200 and "could not be read" in partial.text

    seeded = _entry(env, "john")
    assert env.client.get(f"/entries/{seeded.id}?tab=history").status_code == 200
    assert env.client.get("/entries/999999").status_code == 404

    env.login("engineer2")
    assert env.client.get(f"/entries/{seeded.id}/edit").status_code == 403
    denied = env.post(
        f"/entries/{seeded.id}",
        entry_form("2026-11-16", [], meeting_hours="8"),
    )
    assert denied.status_code == 403

    env.login("validation-lead")
    assert env.post(f"/entries/{seeded.id}/transition", {"action": "bogus"}).status_code == 422
    env.login("john")
    assert env.post(f"/entries/{seeded.id}/transition", {"action": "review"}).status_code == 403
    assert env.post(f"/entries/{seeded.id}/discard", {}).status_code == 409


def test_entry_review_confirmation_copy_duplicate_and_totals_scope(env: Env) -> None:
    lead = env.user_id("validation-lead")
    with env.sessions() as session:
        project = Project(
            code="COV1",
            name="Coverage unassigned",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="active",
            engineering_lead_id=lead,
        )
        session.add(project)
        session.commit()
        project_id = project.id
    ids = lookup(env)
    env.login("john")
    work = [
        {
            "project_id": project_id,
            "activity_type_id": ids["documentation"],
            "title": "Unassigned project coverage",
            "hours": "8",
        }
    ]
    submitted = env.post("/entries", entry_form("2026-11-17", work, intent="submit"))
    assert submitted.status_code == 303
    entry = created_entry(env, "john", date(2026, 11, 17))
    assert entry is not None and entry.assignment_warning
    with env.sessions() as session:
        work_id = session.scalar(
            select(ProjectWorkEntry.id).where(ProjectWorkEntry.daily_entry_id == entry.id)
        )
        assert work_id is not None

    env.login("validation-lead")
    confirm = env.post(
        f"/entries/{entry.id}/transition",
        {"action": "review", "confirmed_work_ids": [str(work_id)]},
    )
    assert confirm.status_code == 303
    with env.sessions() as session:
        assert session.get(DailyEntry, entry.id).status == "reviewed"

    source = _entry(env, "john")
    env.login("john")
    duplicate = env.post(
        "/entries/copy", {"source_id": source.id, "work_date": source.work_date.isoformat()}
    )
    assert duplicate.status_code == 303
    assert duplicate.headers["location"] == f"/entries/{source.id}"

    env.login("engineer2")
    denied = env.post("/entries/partials/totals", {"entry_id": source.id})
    assert denied.status_code == 403


def test_project_listing_progress_detail_and_edit_branches(env: Env) -> None:
    env.login("validation-lead")
    for url in (
        "/projects?q=P&status=active&health=not_assessed&sort=-code&page=bad",
        "/projects?archived=yes&sort=not-a-sort",
        "/projects/progress?status=active&health=not_assessed",
        "/projects/progress?project_id=999999",
        "/projects/progress?project_id=1&start_date=2026-12-01&end_date=2026-11-01",
        "/projects/999999",
    ):
        response = env.client.get(url)
        assert response.status_code in {200, 404}, url

    p1 = _project(env, "P1")
    assert env.client.get(f"/projects/{p1.id}?tab=bogus").status_code == 200
    for tab in ("team", "plan", "progress", "health", "raid", "followups", "activity", "history"):
        assert env.client.get(f"/projects/{p1.id}?tab={tab}").status_code == 200, tab
    assert env.client.get(f"/projects/{p1.id}/edit").status_code == 200

    edit = env.post(
        f"/projects/{p1.id}/edit",
        {
            "code": "P1",
            "name": "Project 1 renamed",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-12-31",
            "status": "active",
            "priority": "high",
            "reporting_frequency": "weekly",
            "engineering_lead_id": str(env.user_id("validation-lead")),
            "version": str(p1.version),
        },
    )
    assert edit.status_code == 303
    duplicate = env.post(
        f"/projects/{p1.id}/edit",
        {
            "code": "P2",
            "name": "Duplicate",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-12-31",
            "status": "active",
            "engineering_lead_id": str(env.user_id("validation-lead")),
            "version": str(p1.version + 1),
        },
    )
    assert duplicate.status_code == 409
    stale = env.post(
        f"/projects/{p1.id}/edit",
        {
            "code": "P1",
            "name": "Stale",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-12-31",
            "status": "active",
            "engineering_lead_id": str(env.user_id("validation-lead")),
            "version": "1",
        },
    )
    assert stale.status_code == 409

    assert env.post(f"/projects/{p1.id}/status", {"status": "not-a-status"}).status_code == 422
    assert env.post(f"/projects/{p1.id}/status", {"status": "active"}).status_code == 303
    assert env.post(f"/projects/{p1.id}/archive", {"archived": "yes"}).status_code == 403


def test_project_children_progress_snapshots_and_health_branches(env: Env) -> None:
    env.login("validation-lead")
    lead = env.user_id("validation-lead")
    p1, p2 = _project(env, "P1"), _project(env, "P2")
    with env.sessions() as session:
        p3 = Project(
            code="COV2",
            name="Coverage project",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="active",
            engineering_lead_id=lead,
        )
        session.add(p3)
        session.commit()
        p3_id = p3.id
        p1_assignment = session.scalar(
            select(ProjectAssignment).where(ProjectAssignment.project_id == p1.id)
        )
        assert p1_assignment is not None
        p1_assignment_id = p1_assignment.id

    assert (
        env.post(
            f"/projects/{p3_id}/assignments",
            {
                "user_id": 999999,
                "start_date": "2026-11-01",
                "allocation_pct": "10",
                "is_active": "on",
                "project_role": "engineer",
            },
        ).status_code
        == 422
    )
    assignment = env.post(
        f"/projects/{p3_id}/assignments",
        {
            "user_id": env.user_id("john"),
            "start_date": "2026-11-01",
            "allocation_pct": "10",
            "is_active": "on",
            "project_role": "engineer",
        },
    )
    assert assignment.status_code == 303
    assert (
        env.post(
            f"/projects/{p2.id}/assignments/{p1_assignment_id}",
            {
                "user_id": env.user_id("john"),
                "start_date": "2026-11-01",
                "allocation_pct": "10",
                "project_role": "engineer",
            },
        ).status_code
        == 404
    )

    bad_deliverable = env.post(
        f"/projects/{p1.id}/deliverables",
        {
            "name": "Bad deliverable",
            "planned_date": "2026-12-20",
            "status": "not_started",
            "acceptance_status": "accepted",
        },
    )
    assert bad_deliverable.status_code == 422
    deliverable = env.post(
        f"/projects/{p1.id}/deliverables",
        {
            "name": "Coverage deliverable",
            "planned_date": "2026-12-20",
            "status": "delivered",
            "acceptance_status": "accepted",
        },
    )
    assert deliverable.status_code == 303
    with env.sessions() as session:
        p2_deliverable = session.scalar(
            select(ProjectDeliverable).where(ProjectDeliverable.project_id == p2.id)
        )
        assert p2_deliverable is None
        created_deliverable = session.scalar(
            select(ProjectDeliverable).where(ProjectDeliverable.project_id == p1.id)
        )
        assert created_deliverable is not None
        deliverable_id = created_deliverable.id

    assert (
        env.post(
            f"/projects/{p2.id}/deliverables/{deliverable_id}",
            {"name": "Hijack", "planned_date": "2026-12-20", "status": "delivered"},
        ).status_code
        == 404
    )
    assert (
        env.post(
            f"/projects/{p1.id}/progress-config",
            {"method": "weighted_dimensions", "weight_test_design": "abc"},
        ).status_code
        == 422
    )
    assert (
        env.post(f"/projects/{p1.id}/progress-config", {"method": "milestone_weighted"}).status_code
        == 422
    )
    weights = {
        "weight_requirements_planning": "10",
        "weight_test_design": "20",
        "weight_environment_readiness": "10",
        "weight_test_execution": "30",
        "weight_automation": "15",
        "weight_defect_closure": "10",
        "weight_final_signoff": "5",
    }
    assert (
        env.post(
            f"/projects/{p1.id}/progress-config",
            {"method": "weighted_dimensions", **weights},
        ).status_code
        == 303
    )

    assert (
        env.post(
            f"/projects/{p1.id}/snapshots",
            {"snapshot_date": "2025-12-31"},
        ).status_code
        == 422
    )
    assert (
        env.post(
            f"/projects/{p1.id}/snapshots",
            {"snapshot_date": "2027-01-01"},
        ).status_code
        == 422
    )
    assert (
        env.post(
            f"/projects/{p1.id}/snapshots",
            {"snapshot_date": "2026-11-20", "manual_requirements_planning": "150"},
        ).status_code
        == 422
    )
    assert (
        env.post(
            f"/projects/{p1.id}/snapshots",
            {"snapshot_date": "2026-11-20", "manual_requirements_planning": "100"},
        ).status_code
        == 303
    )
    assert env.post(f"/projects/{p1.id}/health/recalculate", {}).status_code == 303
    assert (
        env.post(
            f"/projects/{p1.id}/health-override",
            {"health": "green", "reason": "Lead cannot override health"},
        ).status_code
        == 403
    )

    env.login("admin1")
    assert (
        env.post(
            f"/projects/{p1.id}/progress-override", {"value": "abc", "reason": "long enough"}
        ).status_code
        == 422
    )
    assert (
        env.post(
            f"/projects/{p1.id}/progress-override", {"value": "150", "reason": "long enough"}
        ).status_code
        == 422
    )
    assert (
        env.post(
            f"/projects/{p1.id}/progress-override", {"value": "50", "reason": "short"}
        ).status_code
        == 422
    )
    assert (
        env.post(
            f"/projects/{p1.id}/progress-override",
            {"value": "50", "reason": "Steering committee decision"},
        ).status_code
        == 303
    )
    assert (
        env.post(
            f"/projects/{p1.id}/health-override",
            {"health": "not-a-health", "reason": "Steering committee decision"},
        ).status_code
        == 422
    )
    assert (
        env.post(
            f"/projects/{p1.id}/health-override", {"health": "green", "reason": "short"}
        ).status_code
        == 422
    )
    assert (
        env.post(
            f"/projects/{p1.id}/health-override",
            {"health": "amber", "reason": "Vendor delay expected"},
        ).status_code
        == 303
    )


def test_raid_listing_create_update_and_archive_branches(env: Env) -> None:
    env.login("validation-lead")
    lead = env.user_id("validation-lead")
    p1, p2 = _project(env, "P1"), _project(env, "P2")
    assert env.client.get("/raid?tab=bogus").status_code == 404
    for url in (
        "/raid?tab=risks&archived=yes&mine=yes&project_id=1&status=open&overdue=yes&open=no",
        "/raid?tab=actions&mine=yes&page=bad",
        "/raid?tab=dependencies&open=no",
        "/raid?tab=blockers&archived=yes",
        f"/raid?project_id={p1.id}&overdue=yes",
    ):
        assert env.client.get(url).status_code == 200, url
    assert env.client.get("/raid/partials/action-links").status_code == 200
    assert env.client.get("/raid/partials/action-links?project_id=abc").status_code == 200
    assert env.client.get("/raid/new?kind=bogus").status_code == 404
    assert env.client.get(f"/raid/new?kind=risks&project_id={p1.id}").status_code == 200

    today = date.today().isoformat()
    high = env.post(
        "/raid/risks",
        {
            "project_id": p1.id,
            "title": "High risk without owner",
            "probability": "4",
            "impact": "4",
            "identified_date": today,
            "status": "open",
        },
    )
    assert high.status_code == 422 and "need an owner and a target date" in high.text
    low = env.post(
        "/raid/risks",
        {
            "project_id": p1.id,
            "title": "Low coverage risk",
            "probability": "1",
            "impact": "1",
            "identified_date": today,
            "status": "open",
        },
    )
    assert low.status_code == 303
    with env.sessions() as session:
        risk = session.scalar(select(Risk).where(Risk.title == "Low coverage risk"))
        assert risk is not None
        risk_id = risk.id

    missing_owner = env.post(
        "/raid/dependencies",
        {
            "project_id": p1.id,
            "description": "External data feed",
            "required_by_date": today,
            "status": "open",
        },
    )
    assert missing_owner.status_code == 422
    external = env.post(
        "/raid/dependencies",
        {
            "project_id": p1.id,
            "description": "External data feed",
            "owner_text": "Vendor team",
            "is_external": "on",
            "required_by_date": today,
            "status": "open",
        },
    )
    assert external.status_code == 303
    bad_link = env.post(
        "/raid/actions",
        {
            "project_id": p1.id,
            "description": "Bad linked action",
            "owner_id": lead,
            "link": "risk:999999",
            "assigned_date": today,
            "due_date": today,
            "status": "open",
            "priority": "medium",
        },
    )
    assert bad_link.status_code == 422
    bad_dates = env.post(
        "/raid/actions",
        {
            "project_id": p1.id,
            "description": "Bad dates",
            "owner_id": lead,
            "assigned_date": today,
            "due_date": (date.today() - timedelta(days=1)).isoformat(),
            "status": "open",
            "priority": "medium",
        },
    )
    assert bad_dates.status_code == 422
    done_missing = env.post(
        "/raid/actions",
        {
            "project_id": p1.id,
            "description": "Done without date",
            "owner_id": lead,
            "assigned_date": today,
            "due_date": today,
            "status": "done",
            "priority": "medium",
        },
    )
    assert done_missing.status_code == 422
    linked = env.post(
        "/raid/actions",
        {
            "project_id": p1.id,
            "description": "Linked coverage action",
            "owner_id": lead,
            "link": f"risk:{risk_id}",
            "assigned_date": today,
            "due_date": today,
            "status": "open",
            "priority": "medium",
        },
    )
    assert linked.status_code == 303
    with env.sessions() as session:
        assert (
            session.scalar(
                select(ActionItem).where(ActionItem.description == "Linked coverage action")
            )
            is not None
        )

    missing = env.post(
        f"/raid/risks/{risk_id}", {**env_risk_form(p1.id, today), "project_id": p2.id}
    )
    assert missing.status_code == 422 and "cannot move between projects" in missing.text
    stale = env.post(f"/raid/risks/{risk_id}", {**env_risk_form(p1.id, today), "version": "99"})
    assert stale.status_code == 409
    assert env.post(f"/raid/risks/{risk_id}", env_risk_form(p1.id, today)).status_code == 303
    assert env.post(f"/raid/risks/{risk_id}/archive", {"archived": "yes"}).status_code == 303
    assert env.post(f"/raid/risks/{risk_id}", env_risk_form(p1.id, today)).status_code == 409
    assert env.post(f"/raid/risks/{risk_id}/archive", {"archived": "no"}).status_code == 303
    assert env.client.get(f"/raid/risks/{risk_id}").status_code == 200

    env.login("engineer2")
    viewed = env.client.get(f"/raid/risks/{risk_id}")
    assert viewed.status_code == 200 and "Save risk" not in viewed.text


def env_risk_form(project_id: int, identified: str) -> dict[str, object]:
    return {
        "project_id": str(project_id),
        "title": "Low coverage risk",
        "probability": "1",
        "impact": "1",
        "identified_date": identified,
        "status": "open",
    }


def test_followup_listing_creation_update_phase_and_archive(env: Env) -> None:
    env.login("john")
    entry = _entry(env, "john")
    with env.sessions() as session:
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None
        followup_id = followup.id
        metric_id = followup.metric_id
        work_id = followup.work_entry_id
        project_id = followup.project_id
    for url in (
        "/followups?mine=yes&review_status=review&overdue=yes&page=bad",
        f"/followups?project_id={project_id}",
        f"/followups/partials/project-context?project_id={project_id}"
        f"&daily_entry_id={entry.id}&work_entry_id={work_id}",
        f"/followups/new?metric_id={metric_id}",
        f"/followups/new?project_id={project_id}",
        "/followups/new",
    ):
        assert env.client.get(url).status_code == 200, url

    no_target = env.post(
        "/followups",
        {
            "failure_summary": "No project or work selected",
            "failure_category": "environment",
            "review_owner_id": env.user_id("john"),
            "target_review_date": date.today().isoformat(),
        },
    )
    assert no_target.status_code == 422
    missing_work = env.post(
        "/followups",
        {
            "work_entry_id": "999999",
            "failure_summary": "Missing work entry",
            "failure_category": "environment",
            "review_owner_id": env.user_id("john"),
            "target_review_date": date.today().isoformat(),
        },
    )
    assert missing_work.status_code == 404
    closed = env.post(
        "/followups",
        {
            "project_id": project_id,
            "failure_summary": "Close without review permission",
            "failure_category": "environment",
            "review_status": "closed",
            "resolution": "Fixed",
            "review_owner_id": env.user_id("validation-lead"),
            "target_review_date": date.today().isoformat(),
        },
    )
    assert closed.status_code == 403
    created = env.post(
        "/followups",
        {
            "project_id": project_id,
            "failure_summary": "Standalone coverage follow-up",
            "affected_tests": "1",
            "failure_category": "environment",
            "review_status": "open",
            "review_owner_id": env.user_id("validation-lead"),
            "target_review_date": (date.today() + timedelta(days=1)).isoformat(),
        },
    )
    assert created.status_code == 303
    new_id = int(created.headers["location"].rsplit("/", 1)[1])

    env.login("engineer2")
    assert (
        env.post(
            f"/followups/{new_id}",
            {
                "project_id": project_id,
                "failure_summary": "Hijack attempt",
                "failure_category": "environment",
                "review_owner_id": env.user_id("validation-lead"),
                "target_review_date": date.today().isoformat(),
            },
        ).status_code
        == 403
    )
    assert env.client.get(f"/followups/{new_id}").status_code == 200
    assert env.post(f"/followups/{new_id}/phase", {"review_status": "closed"}).status_code == 403

    env.login("validation-lead")
    assert (
        env.post(
            f"/followups/{followup_id}/phase",
            {"review_status": "closed", "resolution": "Coverage resolved"},
        ).status_code
        == 303
    )
    assert env.post(f"/followups/{followup_id}/archive", {}).status_code == 303
    assert env.client.get(f"/followups/{followup_id}").status_code == 200


def test_comment_routes_validate_targets_and_notifications(env: Env) -> None:
    entry = _entry(env, "john")
    env.login("engineer2")
    for url in (
        "/comments/not-a-target/1",
        "/comments/daily_entry/999999",
        "/comments/project_work_entry/999999",
        "/comments/project/999999",
        "/comments/followup/999999",
        "/comments/risk/999999",
        "/comments/action_item/999999",
    ):
        assert env.post(url, {"body": "Hello"}).status_code == 404, url

    blank = env.post(
        f"/comments/daily_entry/{entry.id}",
        {"body": "   ", "next": f"/entries/{entry.id}"},
    )
    assert blank.status_code == 303
    assert "Enter a comment" in env.client.get(blank.headers["location"]).text
    unsafe = env.post(f"/comments/daily_entry/{entry.id}", {"body": "Hi", "next": "//evil"})
    assert unsafe.status_code == 303 and unsafe.headers["location"] == "/#comments"
    posted = env.post(
        f"/comments/daily_entry/{entry.id}",
        {"body": "Coverage comment", "next": f"/entries/{entry.id}"},
    )
    assert posted.status_code == 303

    with env.sessions() as session:
        john_id = env.user_id("john")
        notification = session.scalar(
            select(Notification)
            .where(
                Notification.recipient_user_id == john_id,
                Notification.category == "comment",
            )
            .order_by(Notification.id.desc())
        )
        assert notification is not None
        notification_id = notification.id

    env.login("john")
    assert env.client.get("/notifications/badge").status_code == 200
    assert env.client.get("/notifications/dropdown").status_code == 200
    assert env.client.get("/notifications?filter=not-a-filter").status_code == 200
    assert env.client.get("/notifications?page=0").status_code == 422
    missing_open = env.post("/notifications/999999/open", {})
    assert missing_open.status_code == 303 and missing_open.headers["location"] == "/notifications"
    missing_read = env.post("/notifications/999999/read", {"next": "//evil"})
    assert missing_read.status_code == 303
    assert missing_read.headers["location"] == "/notifications"
    hx_read = env.post(
        f"/notifications/{notification_id}/read",
        {},
        headers={"HX-Request": "true"},
    )
    assert hx_read.status_code == 200 and 'id="nav-bell-badge"' in hx_read.text
    hx_all = env.post(
        "/notifications/read-all",
        {"next": "/notifications"},
        headers={"HX-Request": "true", "HX-Target": "notifications-dropdown-body"},
    )
    assert hx_all.status_code == 200
    normal_all = env.post("/notifications/read-all", {"next": "/notifications"})
    assert normal_all.status_code == 303


def test_search_reports_export_and_dashboard_branches(env: Env) -> None:
    env.login("validation-lead")
    for url in (
        "/search/activity?work_date=2026-11-16&start_date=2026-11-01",
        "/search/activity?user_id=not-a-number",
        "/search/activity?has_risk=yes&has_blocker=no&sort=engineer&page_size=10",
        "/search/activity?start_date=2026-11-01&end_date=2026-11-30&page_size=50",
    ):
        response = env.client.get(url)
        assert response.status_code == 200, url
    partial = env.client.get(
        "/search/activity?work_date=2026-11-16", headers={"hx-request": "true"}
    )
    assert partial.status_code == 200 and "<html" not in partial.text

    assert env.client.get("/reports").status_code == 200
    invalid = env.client.get("/reports?start_date=not-a-date")
    assert invalid.status_code == 200 and "YYYY-MM-DD" in invalid.text
    assert env.client.get("/reports/export/not-a-dataset.csv").status_code == 404
    too_large = env.client.get(
        "/reports/export/project-effort.csv?start_date=2020-01-01&end_date=2026-11-30"
    )
    assert too_large.status_code == 422
    assert env.client.get("/reports/export/daily-activity.csv").status_code == 200

    env.login("john")
    assert env.client.get("/api/v1/dashboards/personal").status_code == 200
    env.login("manager")
    assert env.client.get("/api/v1/dashboards/team?work_date=2026-11-16").status_code == 200

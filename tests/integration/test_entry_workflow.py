import json
import re
from datetime import date
from typing import Any

from sqlalchemy import func, select

from app.audit_store import AuditEvent
from app.models import (
    ActivityType,
    DailyEntry,
    FailureFollowUp,
    Project,
    ProjectWorkEntry,
    TestingCategory,
    TestMetricEntry,
)
from tests.conftest import Env


def lookup(env: Env) -> dict[str, int]:
    with env.sessions() as session:
        return {
            "P1": session.scalar(select(Project.id).where(Project.code == "P1")) or 0,
            "P2": session.scalar(select(Project.id).where(Project.code == "P2")) or 0,
            "ui_automation": session.scalar(
                select(ActivityType.id).where(ActivityType.code == "ui_automation")
            )
            or 0,
            "regression": session.scalar(
                select(ActivityType.id).where(ActivityType.code == "regression_testing")
            )
            or 0,
            "documentation": session.scalar(
                select(ActivityType.id).where(ActivityType.code == "documentation")
            )
            or 0,
            "ui": session.scalar(select(TestingCategory.id).where(TestingCategory.code == "ui"))
            or 0,
            "api": session.scalar(select(TestingCategory.id).where(TestingCategory.code == "api"))
            or 0,
        }


def entry_form(work_date: str, works: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "work_date": work_date,
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "day_status": "completed_as_planned",
        "works_json": json.dumps(works),
        "intent": "draft",
    }
    data.update(fields)
    return data


def two_project_works(ids: dict[str, int]) -> list[dict[str, Any]]:
    return [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["ui_automation"],
            "title": "P1 run",
            "hours": "4",
            "status": "completed",
            "metrics": [
                {
                    "testing_category_id": ids["ui"],
                    "execution_type": "automated",
                    "planned": 4,
                    "executed": 4,
                    "passed": 3,
                    "failed": 1,
                }
            ],
        },
        {
            "project_id": ids["P2"],
            "activity_type_id": ids["regression"],
            "title": "P2 run",
            "hours": "4",
            "status": "completed",
            "metrics": [
                {
                    "testing_category_id": ids["ui"],
                    "execution_type": "automated",
                    "planned": 20,
                    "executed": 20,
                    "passed": 5,
                    "failed": 15,
                },
                {
                    "testing_category_id": ids["api"],
                    "execution_type": "automated",
                    "planned": 5,
                    "executed": 5,
                    "passed": 5,
                },
            ],
        },
    ]


def created_entry(env: Env, username: str, work_date: date) -> DailyEntry | None:
    with env.sessions() as session:
        return session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == env.user_id(username), DailyEntry.work_date == work_date
            )
        )


def test_draft_with_multiple_projects_and_separate_metric_groups(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    response = env.post("/entries", entry_form("2026-11-17", two_project_works(ids)))
    assert response.status_code == 303, response.text
    entry = created_entry(env, "john", date(2026, 11, 17))
    assert entry is not None and entry.status == "draft"
    assert entry.calc_project_min == 480 and entry.calc_available_min == 480
    with env.sessions() as session:
        works = session.scalars(
            select(ProjectWorkEntry)
            .where(ProjectWorkEntry.daily_entry_id == entry.id)
            .order_by(ProjectWorkEntry.id)
        ).all()
        assert [w.title for w in works] == ["P1 run", "P2 run"]
        p2_metrics = session.scalars(
            select(TestMetricEntry).where(TestMetricEntry.work_entry_id == works[1].id)
        ).all()
        assert sorted(m.testing_category_id for m in p2_metrics) == sorted([ids["ui"], ids["api"]])
        entry_id = entry.id
    with env.audit.session() as audit:
        assert (
            audit.scalar(
                select(AuditEvent.id).where(
                    AuditEvent.entity_type == "daily_entry",
                    AuditEvent.entity_id == entry_id,
                    AuditEvent.action == "create",
                )
            )
            is not None
        )


def test_submit_then_resubmit_after_return(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    form = entry_form("2026-11-18", two_project_works(ids), intent="submit")
    assert env.post("/entries", form).status_code == 303
    entry = created_entry(env, "john", date(2026, 11, 18))
    assert entry is not None and entry.status == "submitted" and entry.submitted_at

    env.login("validation-lead")
    returned = env.post(
        f"/entries/{entry.id}/transition",
        {"action": "return", "reason": "Please add the defect identifiers."},
    )
    assert returned.status_code == 303

    env.login("john")
    edit = env.client.get(f"/entries/{entry.id}/edit")
    assert edit.status_code == 200 and "Please add the defect identifiers." in edit.text
    initial = json.loads(re.search(r'id="entry-initial">(.*?)</script>', edit.text, re.S).group(1))
    resubmit = entry_form("2026-11-18", initial, intent="submit", version=str(entry.version + 1))
    assert env.post(f"/entries/{entry.id}", resubmit).status_code == 303
    assert created_entry(env, "john", date(2026, 11, 18)).status == "submitted"


def test_validation_errors_are_shown_and_values_preserved(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    works = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["ui_automation"],
            "title": "Keep this title",
            "hours": "2",
            "metrics": [
                {"testing_category_id": ids["ui"], "executed": 2, "passed": 2, "failed": 1}
            ],
        }
    ]
    response = env.post(
        "/entries", entry_form("2026-11-19", works, general_notes="My preserved note")
    )
    assert response.status_code == 422
    assert "cannot exceed executed" in response.text
    assert "My preserved note" in response.text and "Keep this title" in response.text
    assert created_entry(env, "john", date(2026, 11, 19)) is None


def test_hour_limits_and_negative_values(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    too_many = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["documentation"],
            "title": "Long day",
            "hours": "20",
        }
    ]
    response = env.post("/entries", entry_form("2026-11-19", too_many, meeting_hours="5"))
    assert response.status_code == 422 and "cannot exceed 24 hours" in response.text
    negative = env.post("/entries", entry_form("2026-11-19", [], meeting_hours="-1"))
    assert negative.status_code == 422
    odd = env.post("/entries", entry_form("2026-11-19", [], meeting_hours="0.1"))
    assert odd.status_code == 422 and "15-minute increments" in odd.text


def test_duplicate_entry_redirects_and_double_submit_is_rejected(env: Env) -> None:
    env.login("john")
    page = env.client.get("/entries/new?work_date=2026-11-20")
    token = re.search(r'name="form_token" value="([^"]+)"', page.text).group(1)
    form = entry_form("2026-11-20", [], meeting_hours="8", form_token=token)
    first = env.post("/entries", form)
    assert first.status_code == 303
    second = env.post("/entries", form)
    assert second.status_code == 303 and second.headers["location"] in {
        "/entries",
        first.headers["location"],
    }
    with env.sessions() as session:
        count = session.scalar(
            select(func.count(DailyEntry.id)).where(
                DailyEntry.user_id == env.user_id("john"),
                DailyEntry.work_date == date(2026, 11, 20),
            )
        )
    assert count == 1
    existing = env.client.get("/entries/new?work_date=2026-11-20", follow_redirects=False)
    assert existing.status_code == 303 and existing.headers["location"] == first.headers["location"]


def test_archived_project_is_rejected_and_unassigned_project_is_flagged(env: Env) -> None:
    ids = lookup(env)
    with env.sessions() as session:
        p3 = Project(
            code="P3",
            name="Project 3",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="active",
        )
        archived = Project(
            code="OLD",
            name="Archived",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="archived",
        )
        session.add_all([p3, archived])
        session.commit()
        p3_id, old_id = p3.id, archived.id
    env.login("john")
    work = {"activity_type_id": ids["documentation"], "title": "Docs", "hours": "2"}
    rejected = env.post("/entries", entry_form("2026-11-19", [{**work, "project_id": old_id}]))
    assert rejected.status_code == 422 and "not open for activity" in rejected.text
    flagged = env.post("/entries", entry_form("2026-11-19", [{**work, "project_id": p3_id}]))
    assert flagged.status_code == 303
    entry = created_entry(env, "john", date(2026, 11, 19))
    assert entry is not None and entry.assignment_warning
    detail = env.client.get(flagged.headers["location"])
    assert "not assigned to P3" in detail.text


def test_edits_keep_followup_links(env: Env) -> None:
    john_entry = created_entry(env, "john", date(2026, 11, 16))
    assert john_entry is not None
    with env.sessions() as session:
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None
        work_id, metric_id = followup.work_entry_id, followup.metric_id
    env.login("validation-lead")
    assert (
        env.post(
            f"/entries/{john_entry.id}/transition",
            {"action": "return", "reason": "Add the defect id to the notes."},
        ).status_code
        == 303
    )
    env.login("john")
    edit = env.client.get(f"/entries/{john_entry.id}/edit")
    initial = json.loads(re.search(r'id="entry-initial">(.*?)</script>', edit.text, re.S).group(1))
    initial[0]["comments"] = "Defect DEF-101"
    version = re.search(r'name="version" value="(\d+)"', edit.text).group(1)
    form = entry_form("2026-11-16", initial, version=version, general_notes="Updated")
    assert env.post(f"/entries/{john_entry.id}", form).status_code == 303
    with env.sessions() as session:
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None
        assert (followup.work_entry_id, followup.metric_id) == (work_id, metric_id)
        assert session.get(ProjectWorkEntry, work_id).comments == "Defect DEF-101"
    stale = env.post(f"/entries/{john_entry.id}", form)
    assert stale.status_code == 303
    assert "changed by someone else" in env.client.get(stale.headers["location"]).text


def test_copy_previous_entry_resets_hours_counts_and_status(env: Env) -> None:
    source = created_entry(env, "john", date(2026, 11, 16))
    assert source is not None
    env.login("john")
    response = env.post("/entries/copy", {"source_id": source.id, "work_date": "2026-11-17"})
    assert response.status_code == 303 and response.headers["location"].endswith("/edit")
    copy = created_entry(env, "john", date(2026, 11, 17))
    assert copy is not None and copy.status == "draft" and copy.calc_project_min == 0
    with env.sessions() as session:
        works = session.scalars(
            select(ProjectWorkEntry).where(ProjectWorkEntry.daily_entry_id == copy.id)
        ).all()
        assert len(works) == 2 and all(
            w.hours_min == 0 and w.status == "in_progress" for w in works
        )
        metrics = session.scalars(
            select(TestMetricEntry)
            .join(ProjectWorkEntry)
            .where(ProjectWorkEntry.daily_entry_id == copy.id)
        ).all()
        assert len(metrics) == 3 and all(m.executed == 0 for m in metrics)
        assert (
            session.scalar(
                select(func.count(FailureFollowUp.id)).where(
                    FailureFollowUp.daily_entry_id == copy.id
                )
            )
            == 0
        )


def test_discard_never_submitted_draft(env: Env) -> None:
    env.login("john")
    env.post("/entries", entry_form("2026-11-19", [], meeting_hours="8"))
    entry = created_entry(env, "john", date(2026, 11, 19))
    assert entry is not None
    assert env.post(f"/entries/{entry.id}/discard", {}).status_code == 303
    assert created_entry(env, "john", date(2026, 11, 19)) is None
    seeded = created_entry(env, "john", date(2026, 11, 16))
    assert env.post(f"/entries/{seeded.id}/discard", {}).status_code == 409


def test_totals_partial_uses_server_calculations(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    form = entry_form("2026-11-19", two_project_works(ids))
    response = env.post("/entries/partials/totals", form)
    assert response.status_code == 200
    assert 'data-total="utilization">100%' in response.text
    assert 'data-total="allocation">100%' in response.text
    assert "pass 75%" in response.text and "failure 75%" in response.text
    bad = env.post("/entries/partials/totals", entry_form("2026-11-19", [], meeting_hours="-2"))
    assert "Must be fixed before submission" in bad.text


def test_totals_mode_draft_skips_submit_only_rules(env: Env) -> None:
    env.login("john")
    empty = entry_form("2026-11-20", [])
    submitted = env.post("/entries/partials/totals", {**empty, "mode": "submit"})
    assert "Record project or non-project hours" in submitted.text
    drafted = env.post("/entries/partials/totals", {**empty, "mode": "draft"})
    assert "Record project or non-project hours" not in drafted.text


def test_totals_flags_duplicate_date_but_not_when_editing_that_entry(env: Env) -> None:
    env.login("john")
    existing = created_entry(env, "john", date(2026, 11, 16))
    assert existing is not None
    form = entry_form("2026-11-16", [])
    duplicate = env.post("/entries/partials/totals", {**form, "mode": "draft"})
    assert "An entry already exists for this date." in duplicate.text
    own = env.post(
        "/entries/partials/totals",
        {**form, "mode": "draft", "entry_id": str(existing.id)},
    )
    assert "An entry already exists for this date." not in own.text


def test_overtime_requires_explanation_and_full_leave_can_be_submitted(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    long_day = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["documentation"],
            "title": "Release",
            "hours": "11",
        }
    ]
    rejected = env.post("/entries", entry_form("2026-11-19", long_day, intent="submit"))
    assert rejected.status_code == 422 and "Explain the overtime" in rejected.text
    accepted = env.post(
        "/entries",
        entry_form(
            "2026-11-19", long_day, intent="submit", overtime_explanation="Production release"
        ),
    )
    assert accepted.status_code == 303
    leave = env.post(
        "/entries",
        entry_form("2026-11-20", [], leave_hours="8", day_status="on_leave", intent="submit"),
    )
    assert leave.status_code == 303
    entry = created_entry(env, "john", date(2026, 11, 20))
    assert entry is not None and entry.status == "submitted" and entry.calc_available_min == 0

import json
from typing import Any

from sqlalchemy import select

from app.domain.choices import DEFAULT_PHASES
from app.models import (
    ActivityType,
    DailyEntry,
    Project,
    ProjectPhase,
    ProjectWorkEntry,
    TestingCategory,
)
from tests.conftest import Env


def _lookup(env: Env) -> dict[str, int]:
    with env.sessions() as session:
        return {
            "P1": session.scalar(select(Project.id).where(Project.code == "P1")) or 0,
            "P2": session.scalar(select(Project.id).where(Project.code == "P2")) or 0,
            "ui_automation": session.scalar(
                select(ActivityType.id).where(ActivityType.code == "ui_automation")
            )
            or 0,
            "ui": session.scalar(select(TestingCategory.id).where(TestingCategory.code == "ui"))
            or 0,
        }


def _entry_form(work_date: str, works: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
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


def test_project_filter_label_and_onboarding_pattern(env: Env) -> None:
    env.login("admin1")
    projects = env.client.get("/projects")
    assert "Project name" in projects.text
    assert "Code or name" not in projects.text

    form = env.client.get("/projects/onboard")
    assert 'pattern="[A-Za-z0-9_.\\-]+"' in form.text
    rejected = env.post(
        "/projects/onboard",
        {
            "code": "bad code!",
            "name": "Bad",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-12-31",
        },
    )
    assert rejected.status_code == 422
    assert "Code: use only letters, numbers, dots, dashes or underscores." in rejected.text


def test_automation_roles_and_actual_end_date_visibility(env: Env) -> None:
    env.login("admin1")
    form = env.client.get("/projects/onboard")
    assert "Automation Lead" in form.text
    assert 'id="f-project_manager_id"' not in form.text
    assert 'id="f-validation_lead_id"' not in form.text
    assert 'id="f-current_phase"' not in form.text
    assert "Additional metadata" not in form.text
    assert 'id="actual-end-wrapper" hidden' in form.text

    entry = env.client.get("/entries/new")
    assert '<select class="form-select" id="f-job_function"' in entry.text
    assert "Automation Engineer" in entry.text
    assert "Automation Lead" in entry.text
    assert "Automation Manager" in entry.text
    assert '<option value="Engineer"' not in entry.text


def test_standard_phases_are_seeded_and_locked(env: Env) -> None:
    project = _project_id(env, "P1")
    with env.sessions() as session:
        names = session.scalars(
            select(ProjectPhase.name)
            .where(ProjectPhase.project_id == project)
            .order_by(ProjectPhase.sequence)
        ).all()
    assert names == list(DEFAULT_PHASES)
    env.login("admin1")
    page = env.client.get(f"/projects/{project}?tab=plan")
    assert f"/projects/{project}/phases/" in page.text
    assert "Deliverables (optional)" in page.text
    assert "Milestones" not in page.text


def test_comment_redirects_keep_their_section_anchor(env: Env) -> None:
    env.login("john")
    with env.sessions() as session:
        entry = session.scalar(select(DailyEntry).order_by(DailyEntry.id))
        assert entry is not None
        work = session.scalar(
            select(ProjectWorkEntry)
            .where(ProjectWorkEntry.daily_entry_id == entry.id)
            .order_by(ProjectWorkEntry.id)
        )
        assert work is not None
        entry_id, work_id = entry.id, work.id
    page = env.client.get(f"/entries/{entry_id}")
    assert page.text.count('id="comments-heading"') == 0
    assert f"/entries/{entry_id}#comments-work-{work_id}" in page.text
    response = env.post(
        f"/comments/project_work_entry/{work_id}",
        {"body": "Task-level note", "next": f"/entries/{entry_id}"},
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith(f"#comments-work-{work_id}")
    response = env.post(
        f"/comments/daily_entry/{entry_id}",
        {"body": "Entry-level note", "next": f"/entries/{entry_id}"},
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith("#comments")


def test_project_metrics_help_and_no_milestone_or_weight_controls(env: Env) -> None:
    project = _project_id(env, "P1")
    env.login("validation-lead")
    page = env.client.get(f"/projects/{project}?tab=progress")
    assert "Project Metrics" in page.text
    assert page.text.count('class="metric-help"') >= 8
    assert "Calculated progress" in page.text
    assert "Forecast completion" in page.text
    assert "Progress method and weights" not in page.text
    assert "Milestone progress" not in page.text
    assert 'name="review_date"' not in page.text
    assert 'name="expires_on"' not in page.text


def test_activity_search_invalid_dates_do_not_show_fallback_results(env: Env) -> None:
    env.login("john")
    response = env.client.get(
        "/search/activity", params={"start_date": "2026-12-31", "end_date": "2026-01-01"}
    )
    assert response.status_code == 200
    assert "The start date must be on or before the end date." in response.text
    assert 'value="2026-12-31"' in response.text and 'value="2026-01-01"' in response.text
    assert 'Results <span class="text-secondary">(0)' in response.text
    assert "/reports/export/" not in response.text

    both = env.client.get(
        "/search/activity",
        params={"work_date": "2026-11-16", "start_date": "2026-11-01"},
    )
    assert both.status_code == 200
    assert "Choose either Exact date or a Start date / End date range" in both.text

    partial = env.client.get(
        "/search/activity",
        params={"start_date": "2026-12-31", "end_date": "2026-01-01"},
        headers={"hx-request": "true"},
    )
    assert partial.status_code == 200
    assert "The start date must be on or before the end date." in partial.text
    assert "/reports/export/" not in partial.text


def test_project_progress_phase_options_history_and_archived_filter(env: Env) -> None:
    p1 = _project_id(env, "P1")
    p2 = _project_id(env, "P2")
    env.login("admin1")
    page = env.client.get(f"/projects/progress?project_id={p1}")
    assert page.status_code == 200
    assert "data-phase-map=" in page.text
    assert "/static/js/project-progress.js" in page.text
    assert '"name"' in page.text
    assert "Calculated" in page.text and "Forecast" in page.text
    assert "Dependencies and pending actions" in page.text
    assert "Milestone" not in page.text
    assert env.post(f"/projects/{p2}/archive", {"archived": "yes"}).status_code == 303
    filtered = env.client.get("/projects/progress")
    assert f'value="{p2}"' not in filtered.text


def test_entry_and_search_summaries_include_blocked_and_skipped(env: Env) -> None:
    ids = _lookup(env)
    env.login("john")
    works = [
        {
            "project_id": ids["P1"],
            "activity_type_id": ids["ui_automation"],
            "title": "Blocked and skipped run",
            "hours": "4",
            "status": "completed",
            "metrics": [
                {
                    "testing_category_id": ids["ui"],
                    "execution_type": "automated",
                    "executed": 5,
                    "passed": 1,
                    "failed": 1,
                    "blocked": 2,
                    "skipped": 1,
                }
            ],
        }
    ]
    totals = env.post("/entries/partials/totals", _entry_form("2026-11-19", works))
    assert totals.status_code == 200
    assert "2 blocked, 1 skipped" in totals.text

    created = env.post("/entries", _entry_form("2026-11-19", works, intent="submitted"))
    assert created.status_code == 303
    search = env.client.get("/search/activity", params={"work_date": "2026-11-19"})
    assert search.status_code == 200
    assert 'data-entry-id="' in search.text
    entry_id = search.text.split('data-entry-id="', 1)[1].split('"', 1)[0]
    detail = env.client.get(
        "/search/activity",
        params={"work_date": "2026-11-19", "selected_entry": entry_id},
    )
    assert "5 / 1 / 1 / 2 / 1" in detail.text


def _project_id(env: Env, code: str) -> int:
    with env.sessions() as session:
        project_id = session.scalar(select(Project.id).where(Project.code == code))
    assert project_id is not None
    return int(project_id)

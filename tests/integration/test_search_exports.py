import csv
import io
from datetime import date

from sqlalchemy import select

from app.models import DailyEntry, Project, ProjectWorkEntry, TestingCategory
from tests.conftest import Env
from tests.integration.test_entry_workflow import entry_form, lookup


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))


def test_search_by_date_and_engineer_returns_full_detail(env: Env) -> None:
    env.login("validation-lead")
    john = env.user_id("john")
    page = env.client.get(f"/search/activity?work_date=2026-11-16&user_id={john}")
    assert page.status_code == 200
    assert 'data-entry-id="' in page.text
    assert "Select <strong>Inspect</strong> to review an entry" in page.text
    entry_id = page.text.split('data-entry-id="', 1)[1].split('"', 1)[0]
    detail = env.client.get(
        f"/search/activity?work_date=2026-11-16&user_id={john}&selected_entry={entry_id}"
    ).text
    assert 'data-work-project="P1"' in detail and 'data-work-project="P2"' in detail
    assert detail.count('data-metric="ui"') == 2 and detail.count('data-metric="api"') == 1
    assert 'data-total="tests">29 / 13 / 16' in detail
    assert 'data-followup="review"' in detail
    assert 'data-total="utilization">100%' in detail


def test_search_filters_sorting_pagination_and_empty_state(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    for day in ("2026-11-17", "2026-11-18"):
        env.post("/entries", entry_form(day, [], leave_hours="8", day_status="on_leave"))
    env.login("validation-lead")
    with env.sessions() as session:
        api = session.scalar(select(TestingCategory.id).where(TestingCategory.code == "api"))
    by_category = env.client.get(f"/search/activity?testing_category_id={api}")
    assert by_category.text.count("data-entry-id=") == 1
    leave_days = env.client.get("/search/activity?start_date=2026-11-17&end_date=2026-11-18")
    assert leave_days.text.count("data-entry-id=") == 2, "entries without project work must appear"
    paged = env.client.get("/search/activity?page_size=10&sort=date")
    assert "data-entry-id" in paged.text and 'aria-sort="ascending"' in paged.text
    overdue = env.client.get("/search/activity?overdue_followup=yes")
    assert overdue.text.count("data-entry-id=") == 1
    by_project = env.client.get(f"/search/activity?project_id={ids['P2']}&work_status=completed")
    assert by_project.text.count("data-entry-id=") == 1
    none = env.client.get("/search/activity?work_date=2020-01-01")
    assert "No activity matches" in none.text
    reverse = env.client.get("/search/activity?start_date=2026-11-20&end_date=2026-11-01")
    assert "start date must be on or before" in reverse.text
    partial = env.client.get(
        "/search/activity?work_date=2026-11-16", headers={"hx-request": "true"}
    )
    assert "<html" not in partial.text and "data-entry-id" in partial.text


def test_engineers_search_only_their_own_activity(env: Env) -> None:
    env.login("engineer2")
    response = env.client.get("/search/activity?work_date=2026-11-16")
    assert response.text.count("data-entry-id=") == 0
    env.login("john")
    assert env.client.get("/search/activity?work_date=2026-11-16").text.count("data-entry-id=") == 1


def test_csv_exports_match_recorded_values(env: Env) -> None:
    env.login("validation-lead")
    query = "start_date=2026-11-01&end_date=2026-11-30"
    daily = env.client.get(f"/reports/export/daily-activity.csv?{query}")
    assert daily.status_code == 200 and daily.headers["content-type"].startswith("text/csv")
    row = _rows(daily.text)[0]
    assert row["engineer"] == "John" and row["work_date"] == "2026-11-16"
    assert row["project_hours"] == "8" and row["capacity_utilization_pct"] == "100"
    assert row["entry_code"].startswith("DE-")
    metrics = _rows(env.client.get(f"/reports/export/test-metrics.csv?{query}").text)
    rates = {
        (r["project_code"], r["testing_category"]): (r["pass_rate_pct"], r["failure_rate_pct"])
        for r in metrics
    }
    assert rates == {
        ("P1", "UI"): ("75", "25"),
        ("P2", "UI"): ("25", "75"),
        ("P2", "API"): ("100", "0"),
    }
    effort = _rows(env.client.get(f"/reports/export/project-effort.csv?{query}").text)
    assert {(r["project_code"], r["hours"]) for r in effort} == {("P1", "4"), ("P2", "4")}
    utilization = _rows(env.client.get(f"/reports/export/engineer-utilization.csv?{query}").text)
    assert utilization[0]["capacity_utilization_pct"] == "100"
    followups = _rows(env.client.get(f"/reports/export/failure-follow-ups.csv?{query}").text)
    assert followups[0]["review_status"] == "review"
    work = _rows(env.client.get(f"/reports/export/project-work.csv?{query}").text)
    assert work and work[0]["work_code"].startswith("WT-")
    assert work[0]["entry_code"].startswith("DE-")
    for dataset in (
        "project-progress",
        "risks-blockers",
        "dependencies",
        "action-items",
    ):
        assert env.client.get(f"/reports/export/{dataset}.csv?{query}").status_code == 200
    too_long = env.client.get(
        "/reports/export/project-effort.csv?start_date=2020-01-01&end_date=2026-11-30"
    )
    assert too_long.status_code == 422


def test_engineers_export_only_their_own_records(env: Env) -> None:
    env.login("engineer2")
    assert _rows(env.client.get("/reports/export/daily-activity.csv").text) == []
    env.login("john")
    rows = _rows(env.client.get("/reports/export/daily-activity.csv").text)
    assert [row["engineer"] for row in rows] == ["John"]


def test_project_search_and_progress_view(env: Env) -> None:
    with env.sessions() as session:
        p1 = session.scalar(select(Project.id).where(Project.code == "P1"))
    env.login("validation-lead")
    page = env.client.get(
        f"/projects/progress?project_id={p1}&start_date=2026-11-01"
        f"&end_date={date(2026, 11, 30).isoformat()}"
    )
    assert page.status_code == 200
    assert 'data-total="executed">4' in page.text
    assert 'data-recent-work="' in page.text
    assert "c-progress-data" in page.text and "c-actions-data" in page.text


def test_search_text_filter_matches_work_titles(env: Env) -> None:
    env.login("validation-lead")
    hits = env.client.get("/search/activity?q=automated test execution")
    assert hits.status_code == 200
    assert hits.text.count("data-entry-id=") == 1
    miss = env.client.get("/search/activity?q=no-such-needle-xyz")
    assert "No activity matches" in miss.text


def test_search_fts_stays_synced_on_updates_and_deletes(env: Env) -> None:
    ids = lookup(env)
    env.login("john")
    created = env.post(
        "/entries",
        entry_form(
            "2026-11-21",
            [
                {
                    "project_id": ids["P1"],
                    "activity_type_id": ids["ui_automation"],
                    "title": "Zebraphant calibration",
                    "description": "Quokka migration notes",
                    "hours": "2",
                    "status": "completed",
                }
            ],
            general_notes="Platypus general note",
        ),
    )
    assert created.status_code == 303
    with env.sessions() as session:
        entry = session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == env.user_id("john"),
                DailyEntry.work_date == date(2026, 11, 21),
            )
        )
        assert entry is not None and entry.works
        entry_id, work_id = entry.id, entry.works[0].id

    env.login("validation-lead")
    # Long queries use the trigram FTS index (case-insensitive substring matching),
    # and newly inserted entries/work are indexed by the migration triggers.
    for query in (
        "Zebraphant",
        "zebraphant",
        "phant calibr",
        "Quokka migration",
        "Platypus",
    ):
        response = env.client.get("/search/activity", params={"q": query})
        assert response.status_code == 200
        assert f'data-entry-id="{entry_id}"' in response.text, query

    # Short queries fall back to ILIKE because trigram needs at least 3 characters.
    short = env.client.get("/search/activity", params={"q": "Pl"})
    assert f'data-entry-id="{entry_id}"' in short.text

    with env.sessions() as session:
        work = session.get(ProjectWorkEntry, work_id)
        assert work is not None
        work.title = "Capybara replacement"
        work.description = None
        work.daily_entry.general_notes = "Narwhal replacement note"
        session.commit()

    old = env.client.get("/search/activity", params={"q": "Zebraphant"})
    assert f'data-entry-id="{entry_id}"' not in old.text
    new = env.client.get("/search/activity", params={"q": "Capybara"})
    assert f'data-entry-id="{entry_id}"' in new.text
    replaced_note = env.client.get("/search/activity", params={"q": "Narwhal"})
    assert f'data-entry-id="{entry_id}"' in replaced_note.text

    env.login("john")
    assert env.post(f"/entries/{entry_id}/discard", {}).status_code == 303
    env.login("validation-lead")
    for query in ("Capybara", "Narwhal"):
        deleted = env.client.get("/search/activity", params={"q": query})
        assert f'data-entry-id="{entry_id}"' not in deleted.text

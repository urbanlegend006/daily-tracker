"""Automated end-to-end acceptance test for the worked scenario (spec §21 and §34)."""

import csv
import io
import json
import re

from sqlalchemy import select

from app.models import ActivityType, DailyEntry, FailureFollowUp, Project, TestingCategory
from tests.conftest import Env

DATE = "2026-11-16"


def _id(env: Env, model: type, **where: str) -> int:
    with env.sessions() as session:
        statement = select(model.id)  # type: ignore[attr-defined]
        for key, value in where.items():
            statement = statement.where(getattr(model, key) == value)
        found = session.scalar(statement)
    assert found is not None, where
    return int(found)


def test_john_acceptance_scenario(clean_env: Env) -> None:
    env = clean_env
    # 1. John is seeded as an Automation Engineer.
    john = env.user_id("john")
    # 2-3. The Admin onboards Project 1 and Project 2.
    admin = env.login("admin1")
    for code, name, planned in (("P1", "Project 1", "4"), ("P2", "Project 2", "25")):
        response = env.post(
            "/projects/onboard",
            {
                "code": code,
                "name": name,
                "start_date": "2026-01-01",
                "planned_end_date": "2026-12-31",
                "status": "active",
                "priority": "high",
                "reporting_frequency": "weekly",
                "planned_test_cases": planned,
                "project_manager_id": admin,
                "create_default_phases": "on",
            },
        )
        assert response.status_code == 303, response.text
    p1, p2 = _id(env, Project, code="P1"), _id(env, Project, code="P2")
    # 4. Assign John to both projects.
    for project_id in (p1, p2):
        response = env.post(
            f"/projects/{project_id}/assignments",
            {
                "user_id": john,
                "project_role": "engineer",
                "allocation_pct": "50",
                "start_date": "2026-01-01",
                "is_active": "on",
            },
        )
        assert response.status_code == 303, response.text

    # 5-10. John records the 2026-11-16 entry with both projects and saves it as a draft.
    env.login("john")
    ui = _id(env, TestingCategory, code="ui")
    api = _id(env, TestingCategory, code="api")
    works = [
        {
            "project_id": p1,
            "activity_type_id": _id(env, ActivityType, code="ui_automation"),
            "title": "Project 1 automated test execution",
            "hours": "4",
            "status": "completed",
            "metrics": [
                {
                    "testing_category_id": ui,
                    "execution_type": "automated",
                    "executed": 4,
                    "passed": 3,
                    "failed": 1,
                }
            ],
        },
        {
            "project_id": p2,
            "activity_type_id": _id(env, ActivityType, code="regression_testing"),
            "title": "Project 2 UI and API test execution",
            "hours": "4",
            "status": "completed",
            "metrics": [
                {
                    "testing_category_id": ui,
                    "execution_type": "automated",
                    "executed": 20,
                    "passed": 5,
                    "failed": 15,
                },
                {
                    "testing_category_id": api,
                    "execution_type": "automated",
                    "executed": 5,
                    "passed": 5,
                    "failed": 0,
                },
            ],
        },
    ]
    form = {
        "work_date": DATE,
        "job_function": "Automation Engineer",
        "standard_capacity_hours": "8",
        "leave_hours": "0",
        "holiday_hours": "0",
        "day_status": "completed_as_planned",
        "works_json": json.dumps(works),
        "intent": "draft",
    }
    draft = env.post("/entries", form)
    assert draft.status_code == 303, draft.text
    entry_id = int(draft.headers["location"].rsplit("/", 1)[1])

    # 7. Failed-test follow-up for Project 1, pending validation-lead review, due end of day.
    detail = env.client.get(f"/entries/{entry_id}")
    metric_link = re.search(r"/followups/new\?metric_id=(\d+)", detail.text)
    assert metric_link, "a follow-up link is offered for failed tests"
    new_followup = env.client.get(f"/followups/new?metric_id={metric_link.group(1)}")
    work_id = re.search(r'name="work_entry_id" value="(\d+)"', new_followup.text).group(1)
    token = re.search(r'name="form_token" value="([^"]+)"', new_followup.text).group(1)
    response = env.post(
        "/followups",
        {
            "form_token": token,
            "work_entry_id": work_id,
            "metric_id": metric_link.group(1),
            "failure_summary": "One automated UI test fails on the expected results assertion.",
            "affected_tests": "1",
            "failure_category": "product_defect_suspected",
            "root_cause_status": "under_investigation",
            "review_status": "review",
            "review_owner_id": env.user_id("validation-lead"),
            "action_owner_id": john,
            "target_review_date": DATE,
            "target_review_time": "22:00",
            "priority": "high",
        },
    )
    assert response.status_code == 303, response.text

    # 11. Submit.
    edit = env.client.get(f"/entries/{entry_id}/edit")
    initial = json.loads(re.search(r'id="entry-initial">(.*?)</script>', edit.text, re.S).group(1))
    version = re.search(r'name="version" value="(\d+)"', edit.text).group(1)
    submitted = env.post(
        f"/entries/{entry_id}",
        {**form, "works_json": json.dumps(initial), "version": version, "intent": "submit"},
    )
    assert submitted.status_code == 303, submitted.text
    with env.sessions() as session:
        entry = session.get(DailyEntry, entry_id)
        assert entry is not None and entry.status == "submitted"
        followup = session.scalar(select(FailureFollowUp))
        assert followup is not None and followup.due_at.hour == 16  # 22:00 IST in UTC

    detail = env.client.get(f"/entries/{entry_id}").text
    assert (
        "John recorded 8 project hours across 2 projects on 16 November 2026. A total of 29 "
        "tests were executed: 13 passed and 16 failed. One failed-test follow-up is pending "
        "review."
    ) in detail

    # 12-16. The validation lead searches by date and engineer.
    env.login("validation-lead")
    page = env.client.get(f"/search/activity?work_date={DATE}&user_id={john}").text
    assert page.count("data-entry-id=") == 1
    entry_id = page.split('data-entry-id="', 1)[1].split('"', 1)[0]
    detail = env.client.get(
        f"/search/activity?work_date={DATE}&user_id={john}&selected_entry={entry_id}"
    ).text
    assert 'data-work-project="P1"' in detail and 'data-work-project="P2"' in detail
    rates = re.findall(
        r'data-metric="(\w+)">.*?data-rate="pass">([^<]+)</td>'
        r'<td class="num" data-rate="failure">([^<]+)</td>',
        detail,
        re.S,
    )
    assert rates == [("ui", "75%", "25%"), ("ui", "25%", "75%"), ("api", "100%", "0%")]
    assert 'data-total="utilization">100%' in detail
    assert 'data-total="allocation">100%' in detail
    assert 'data-total="tests">29 / 13 / 16 / 0 / 0' in detail
    assert 'data-followup="review"' in detail

    # 17-18. Project progress views show the recorded effort.
    for project_id in (p1, p2):
        view = env.client.get(f"/projects/progress?project_id={project_id}").text
        assert re.search(r"Effort consumed.*?4\.00 h", view, re.S)

    # 19-20. CSV export of the search returns the same values.
    export = env.client.get(f"/reports/export/test-metrics.csv?work_date={DATE}&user_id={john}")
    rows = list(csv.DictReader(io.StringIO(export.text.lstrip("\ufeff"))))
    assert [
        (
            r["project_code"],
            r["testing_category"],
            r["executed"],
            r["passed"],
            r["failed"],
            r["pass_rate_pct"],
            r["failure_rate_pct"],
        )
        for r in rows
    ] == [
        ("P1", "UI", "4", "3", "1", "75", "25"),
        ("P2", "UI", "20", "5", "15", "25", "75"),
        ("P2", "API", "5", "5", "0", "100", "0"),
    ]
    daily = list(
        csv.DictReader(
            io.StringIO(
                env.client.get(f"/reports/export/daily-activity.csv?work_date={DATE}").text.lstrip(
                    "\ufeff"
                )
            )
        )
    )
    assert (
        daily[0]["project_hours"],
        daily[0]["available_capacity_hours"],
        daily[0]["capacity_utilization_pct"],
        daily[0]["project_allocation_utilization_pct"],
    ) == ("8", "8", "100", "100")

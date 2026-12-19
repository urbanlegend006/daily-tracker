import re
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.calculations.rates import automation_savings_hours, defect_density_per_100
from app.models import ProjectWorkEntry, TestingCategory, TestMetricEntry
from app.services.leaves import working_leave_days
from tests.conftest import Env


def test_project_dashboard_kpis_and_rename(env: Env) -> None:
    assert defect_density_per_100(5, 100) == Decimal("5.0")
    assert defect_density_per_100(5, 0) is None
    saved = automation_savings_hours(10, manual_minutes_per_case=15, automated_minutes_per_case=3)
    assert saved == Decimal("2.0")
    assert automation_savings_hours(0) == Decimal("0.0")

    env.login("john")
    landing = env.client.get("/projects/progress")
    assert landing.status_code == 200
    assert "Project dashboard" in landing.text
    assert "Project Search and Progress" not in landing.text

    detail = env.client.get("/projects/progress?project_id=1")
    assert detail.status_code == 200
    assert "Automation savings" in detail.text
    assert "Defect density" in detail.text
    assert "c-automation-savings" in detail.text
    assert "c-test-dev-exec" in detail.text
    assert "c-execution-velocity" in detail.text
    assert "c-defect-density" in detail.text

    with env.sessions() as session:
        work = session.scalar(select(ProjectWorkEntry).where(ProjectWorkEntry.project_id == 1))
        cat = session.scalar(select(TestingCategory))
        assert work is not None and cat is not None
        session.add_all(
            [
                TestMetricEntry(
                    work_entry_id=work.id,
                    testing_category_id=cat.id,
                    execution_type="manual",
                    executed=4,
                    passed=4,
                ),
                TestMetricEntry(
                    work_entry_id=work.id,
                    testing_category_id=cat.id,
                    execution_type="manual",
                    executed=6,
                    passed=5,
                    failed=1,
                ),
            ]
        )
        session.commit()
    assert env.client.get("/projects/progress?project_id=1").status_code == 200


def test_leave_tracker_self_service_and_team_permissions(env: Env) -> None:
    days = working_leave_days(
        date(2026, 12, 7),
        date(2026, 12, 11),
        "full",
        [0, 1, 2, 3, 4],
        {date(2026, 12, 9)},
    )
    assert days == 4.0
    rev = working_leave_days(date(2026, 12, 10), date(2026, 12, 7), "full", [0, 1, 2, 3, 4], set())
    assert rev == 0.0
    half = working_leave_days(
        date(2026, 12, 7), date(2026, 12, 7), "half_am", [0, 1, 2, 3, 4], set()
    )
    assert half == 0.5

    env.login("john")
    page = env.client.get("/leaves")
    assert page.status_code == 200
    assert "Leave tracker" in page.text
    assert "Team leave calendar" not in page.text
    assert env.client.get("/leaves/team").status_code == 403

    match = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
    assert match is not None
    csrf = match.group(1)

    bad_payloads = (
        {"start_date": "", "end_date": "2026-12-15", "leave_type": "pto", "day_portion": "full"},
        {"start_date": "2026-12-15", "end_date": "", "leave_type": "pto", "day_portion": "full"},
        {
            "start_date": "2026-12-16",
            "end_date": "2026-12-15",
            "leave_type": "pto",
            "day_portion": "full",
        },
        {
            "start_date": "2026-12-15",
            "end_date": "2026-12-15",
            "leave_type": "bad",
            "day_portion": "full",
        },
        {
            "start_date": "2026-12-15",
            "end_date": "2026-12-15",
            "leave_type": "pto",
            "day_portion": "bad",
        },
        {
            "start_date": "2026-12-15",
            "end_date": "2026-12-15",
            "leave_type": "pto",
            "day_portion": "full",
            "notes": "x" * 501,
        },
    )
    for bad_data in bad_payloads:
        resp = env.client.post("/leaves", data={"csrf_token": csrf, **bad_data})
        assert resp.status_code == 422

    created = env.client.post(
        "/leaves",
        data={
            "csrf_token": csrf,
            "start_date": "2026-12-14",
            "end_date": "2026-12-15",
            "leave_type": "pto",
            "day_portion": "full",
            "notes": "Winter break",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303

    overlap = env.client.post(
        "/leaves",
        data={
            "csrf_token": csrf,
            "start_date": "2026-12-15",
            "end_date": "2026-12-16",
            "leave_type": "planned_leave",
            "day_portion": "full",
        },
    )
    assert overlap.status_code == 409

    env.login("validation-lead")
    assert env.client.get("/leaves/team").status_code == 403
    lead_page = env.client.get("/leaves")
    lead_csrf = re.search(r'name="csrf_token" value="([^"]+)"', lead_page.text)
    assert lead_csrf is not None
    del_lead = env.client.post(
        "/leaves/1/delete",
        data={"csrf_token": lead_csrf.group(1)},
        follow_redirects=False,
    )
    assert del_lead.status_code == 303

    env.login("manager")
    week_view = env.client.get("/leaves/team?view=week&anchor=2026-12-14")
    assert week_view.status_code == 200
    assert "Team leave calendar" in week_view.text
    month_url = "/leaves/team?view=month&anchor=2026-12-14&team_id=1&user_id=5&leave_type=pto"
    month_view = env.client.get(month_url)
    assert month_view.status_code == 200
    assert "December 2026" in month_view.text
    empty_user_view = env.client.get("/leaves/team?view=week&user_id=999999")
    assert empty_user_view.status_code == 200

    env.login("john")
    john_page = env.client.get("/leaves")
    john_csrf = re.search(r'name="csrf_token" value="([^"]+)"', john_page.text)
    assert john_csrf is not None
    del_own = env.client.post(
        "/leaves/1/delete",
        data={"csrf_token": john_csrf.group(1)},
        follow_redirects=False,
    )
    assert del_own.status_code == 303
    del_missing = env.client.post(
        "/leaves/99999/delete",
        data={"csrf_token": john_csrf.group(1)},
        follow_redirects=False,
    )
    assert del_missing.status_code == 303

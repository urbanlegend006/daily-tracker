"""Integration tests covering the 7 feature updates."""

import json
import re
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.domain.choices import EXECUTION_TYPES
from app.models import (
    ActivityType,
    DailyEntry,
    Project,
    ProjectAssignment,
    ProjectHealthHistory,
    ProjectWorkEntry,
    TestingCategory,
    TestMetricEntry,
    User,
)
from app.services import app_settings
from app.services.project_report import project_effort_combo_chart, project_report
from tests.conftest import Env
from tests.integration.test_entry_workflow import entry_form, lookup

OPTIONS_RE = re.compile(r'<script type="application/json" id="entry-options">(.*?)</script>', re.S)


def test_mixed_execution_type_removed_from_choices_and_entry_options(env: Env) -> None:
    assert "mixed" not in {code for code, _ in EXECUTION_TYPES}
    env.login("john")
    response = env.client.get("/entries/new")
    assert response.status_code == 200
    match = OPTIONS_RE.search(response.text)
    assert match is not None
    options = json.loads(match.group(1))
    assert [code for code, _ in options["executionTypes"]] == ["manual", "automated"]


def test_entry_and_work_codes_are_persisted_and_searchable(env: Env) -> None:
    with env.sessions() as session:
        entries = list(session.scalars(select(DailyEntry).order_by(DailyEntry.id)).all())
        assert entries
        target = entries[0]
        assert target.entry_code == f"DE-{target.id:06d}"
        assert target.works
        work = target.works[0]
        assert work.work_code == f"WT-{work.id:06d}"
        entry_code = target.entry_code
        work_code = work.work_code
        numeric_id = str(target.id)

    env.login("admin1")
    for query in (
        entry_code,
        entry_code.lower(),
        work_code,
        work_code.lower(),
        f"#{numeric_id}",
        numeric_id,
    ):
        resp = env.client.get(f"/search/activity?q={query}")
        assert resp.status_code == 200
        assert entry_code in resp.text


def test_effort_combo_chart_and_chart_help_tooltips(env: Env) -> None:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P1"))
        assert project is not None
        project_id = project.id
        combo = project_effort_combo_chart(session, project)
        assert combo["type"] == "effort_combo"
        assert combo["help"]
        reportable = app_settings.reportable_statuses(session)
        work_days = session.execute(
            select(func.min(DailyEntry.work_date), func.max(DailyEntry.work_date))
            .join(ProjectWorkEntry, ProjectWorkEntry.daily_entry_id == DailyEntry.id)
            .where(
                ProjectWorkEntry.project_id == project.id,
                DailyEntry.status.in_(reportable),
                DailyEntry.archived_at.is_(None),
            )
        ).one()
        first_day, last_day = work_days
        assert first_day is not None and last_day is not None
        ranged = project_effort_combo_chart(
            session,
            project,
            start=first_day + timedelta(days=1),
            end=last_day + timedelta(days=2),
        )
        assert ranged["actual_cumulative"][0] > 0
        assert len(combo["categories"]) == len(combo["daily_hours"]) == len(combo["rag"])
        report = project_report(session, project, project.start_date, date.today())
        assert "Executed" not in [s["name"] for s in report["charts"]["test_dev_exec"]["series"]]
        assert "Mixed" not in [s["name"] for s in report["charts"]["execution_velocity"]["series"]]
        for key, spec in report["charts"].items():
            assert spec.get("help"), f"Missing help tooltip on project chart {key}"

    env.login("admin1")
    page = env.client.get(f"/projects/progress?project_id={project_id}")
    assert page.status_code == 200
    assert "Estimated vs. actual effort" in page.text
    assert "Test authoring &amp; automation pipeline" in page.text
    assert "metric-help" in page.text

    health_page = env.client.get(f"/projects/{project_id}?tab=health")
    assert health_page.status_code == 200
    assert "health-effort-combo" in health_page.text


def test_zero_estimate_project_clearly_reports_not_evaluated(env: Env) -> None:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == "P2"))
        assert project is not None
        original = project.planned_effort_min
        project.planned_effort_min = 0
        project_id = project.id
        session.commit()
    try:
        with env.sessions() as session:
            project = session.get(Project, project_id)
            assert project is not None
            combo = project_effort_combo_chart(session, project)
            assert combo["has_estimate"] is False
            assert "no effort estimate" in (combo["notice"] or "").lower()
            assert all(state == "not_evaluated" for state in combo["rag"])
        env.login("admin1")
        page = env.client.get(f"/projects/{project_id}?tab=health")
        assert page.status_code == 200
        assert "no effort estimate" in page.text.lower()
    finally:
        with env.sessions() as session:
            project = session.get(Project, project_id)
            assert project is not None
            project.planned_effort_min = original
            session.commit()


def test_multi_project_entry_detail_collapses_groups_and_shows_totals(env: Env) -> None:
    john_id = env.user_id("john")
    with env.sessions() as session:
        john = session.get(User, john_id)
        assert john is not None
        p1 = session.scalar(select(Project).where(Project.code == "P1"))
        p2 = session.scalar(select(Project).where(Project.code == "P2"))
        cat = session.scalar(select(TestingCategory))
        act = session.scalar(select(ActivityType).where(ActivityType.code == "documentation"))
        team_id = session.scalar(select(DailyEntry.team_id).where(DailyEntry.user_id == john_id))
        existing_dates = set(
            session.scalars(select(DailyEntry.work_date).where(DailyEntry.user_id == john_id)).all()
        )
        assert p1 is not None and p2 is not None and cat is not None and act is not None
        assert team_id is not None
        work_date = date.today() - timedelta(days=30)
        while work_date in existing_dates or work_date.weekday() >= 5:
            work_date -= timedelta(days=1)
        entry = DailyEntry(
            user_id=john_id,
            team_id=team_id,
            work_date=work_date,
            job_function="Automation Engineer",
            standard_capacity_min=480,
            calc_project_min=240,
            calc_total_recorded_min=240,
            calc_available_min=480,
            day_status="completed_as_planned",
            status="submitted",
        )
        session.add(entry)
        session.flush()
        for project, title, minutes in (
            (p1, "First project work", 120),
            (p2, "Second project work", 120),
        ):
            work = ProjectWorkEntry(
                daily_entry_id=entry.id,
                project_id=project.id,
                activity_type_id=act.id,
                title=title,
                hours_min=minutes,
                status="completed",
            )
            session.add(work)
            session.flush()
            if project.id == p2.id:
                session.add(
                    TestMetricEntry(
                        work_entry_id=work.id,
                        testing_category_id=cat.id,
                        execution_type="automated",
                        executed=10,
                        passed=9,
                        failed=1,
                    )
                )
        single = DailyEntry(
            user_id=john_id,
            team_id=team_id,
            work_date=work_date - timedelta(days=1),
            job_function="Automation Engineer",
            standard_capacity_min=480,
            calc_project_min=120,
            calc_total_recorded_min=120,
            calc_available_min=480,
            day_status="completed_as_planned",
            status="submitted",
        )
        session.add(single)
        session.flush()
        session.add(
            ProjectWorkEntry(
                daily_entry_id=single.id,
                project_id=p1.id,
                activity_type_id=act.id,
                title="Single project work",
                hours_min=120,
                status="completed",
            )
        )
        session.commit()
        entry_id = entry.id
        single_id = single.id
    env.login("john")
    page = env.client.get(f"/entries/{entry_id}")
    assert page.status_code == 200
    assert page.text.count('details class="project-work-group') == 2
    assert 'data-testid="entry-code"' in page.text
    assert 'data-testid="all-projects-totals"' in page.text
    assert "Expand all" in page.text
    assert "Collapse all" in page.text
    pattern = (
        r'<details class="project-work-group border rounded mb-3" '
        r'data-project-group="[^"]+" open>'
    )
    assert re.search(pattern, page.text) is None

    single_page = env.client.get(f"/entries/{single_id}")
    assert single_page.status_code == 200
    assert single_page.text.count('details class="project-work-group') == 1
    assert re.search(pattern, single_page.text) is not None
    assert "Expand all" not in single_page.text


def test_assignment_confirmation_setting_flags_unassigned_project_work(env: Env) -> None:
    john_id = env.user_id("john")
    with env.sessions() as session:
        john = session.get(User, john_id)
        assert john is not None
        admin = session.scalar(select(User).where(User.username == "admin1"))
        assert admin is not None
        team_id = session.scalar(select(DailyEntry.team_id).where(DailyEntry.user_id == john_id))
        assert team_id is not None
        existing_dates = set(
            session.scalars(select(DailyEntry.work_date).where(DailyEntry.user_id == john_id)).all()
        )
        work_date = date.today() - timedelta(days=45)
        while work_date in existing_dates or work_date.weekday() >= 5:
            work_date -= timedelta(days=1)
        project = Project(
            code="UNASSIGNED",
            name="Unassigned confirmation check",
            start_date=date.today() - timedelta(days=60),
            planned_end_date=date.today() + timedelta(days=60),
            status="active",
        )
        session.add(project)
        session.flush()
        project_id = project.id
        assert (
            session.scalar(
                select(ProjectAssignment.id).where(
                    ProjectAssignment.project_id == project_id,
                    ProjectAssignment.user_id == john_id,
                )
            )
            is None
        )
        app_settings.update(session, admin, "require_assignment_confirmation", "true")
        session.commit()
    try:
        ids = lookup(env)
        env.login("john")
        response = env.post(
            "/entries",
            entry_form(
                work_date.isoformat(),
                [
                    {
                        "project_id": project_id,
                        "activity_type_id": ids["documentation"],
                        "title": "Work outside the project roster",
                        "hours": "2",
                    }
                ],
                intent="draft",
            ),
        )
        assert response.status_code == 303
        with env.sessions() as session:
            entry = session.scalar(
                select(DailyEntry).where(
                    DailyEntry.user_id == john_id,
                    DailyEntry.work_date == work_date,
                    DailyEntry.archived_at.is_(None),
                )
            )
            assert entry is not None and entry.assignment_warning is True
            work = entry.works[0]
            assert work.assignment_warning is True
        page = env.client.get(f"/entries/{entry.id}")
        assert page.status_code == 200
        assert "Unassigned project work" in page.text
    finally:
        with env.sessions() as session:
            admin = session.scalar(select(User).where(User.username == "admin1"))
            assert admin is not None
            app_settings.update(session, admin, "require_assignment_confirmation", "false")
            session.commit()


def test_meeting_hours_validation_uses_plain_field_label(env: Env) -> None:
    env.login("john")
    response = env.post(
        "/entries",
        entry_form(
            "2026-11-23",
            [],
            meeting_hours="-1",
        ),
    )
    assert response.status_code == 422
    assert "Meeting hours" in response.text
    assert "Meetings hours" not in response.text


def test_project_dashboard_shows_health_trigger_summary_and_links_health_tab(env: Env) -> None:
    from app.models import ActionItem, ProjectProgressSnapshot, Risk
    from app.services import health as health_service

    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin1"))
        project = session.scalar(select(Project).order_by(Project.id))
        assert admin is not None and project is not None
        project_id = project.id
        today = date(2026, 12, 25)
        session.add(
            ProjectProgressSnapshot(
                project_id=project_id,
                snapshot_date=today,
                planned_bp=7000,
                calculated_bp=7450,
                approved_bp=7450,
                actual_effort_min=6900,
                created_by_id=admin.id,
            )
        )
        session.add(
            Risk(
                project_id=project_id,
                title="Staging instability",
                probability=4,
                impact=4,
                risk_score=16,
                severity="critical",
                owner_id=admin.id,
                identified_date=today - timedelta(days=5),
                target_date=today + timedelta(days=5),
                status="open",
            )
        )
        session.add(
            ActionItem(
                project_id=project_id,
                description="Resolve overdue action",
                owner_id=admin.id,
                priority="high",
                assigned_date=today - timedelta(days=10),
                due_date=today - timedelta(days=1),
                status="open",
            )
        )
        session.flush()
        health_service.assess_health(
            session, None, admin, project, as_of=today, trigger_source="manual"
        )
        session.commit()
        report = project_report(session, project, date(2026, 10, 1), today)
        codes = {rule["code"] for rule in report["latest_health_rules"]}
        assert {"H-A2", "H-A4"}.issubset(codes)

    env.login("admin1")
    html = env.client.get(f"/projects/progress?project_id={project_id}&end_date=2026-12-25").text
    assert f'href="/projects/{project_id}?tab=health"' in html
    assert 'class="health-reason-amber"' in html
    assert "Why Amber:" in html
    assert "A high or critical risk is active." in html
    assert "A high-priority action is overdue." in html
    assert "View health details" in html


@pytest.mark.parametrize(
    ("health_status", "rules", "expected_class", "expected_label", "expected_text"),
    [
        (
            "red",
            [
                {
                    "code": "H-R1",
                    "level": "red",
                    "message": "Schedule variance breached red threshold.",
                    "observed": -20,
                    "threshold": -15,
                }
            ],
            "health-reason-red",
            "Why Red:",
            "Schedule variance breached red threshold.",
        ),
        (
            "amber",
            [
                {
                    "code": "H-A2",
                    "level": "amber",
                    "message": "A high or critical risk is active.",
                    "observed": 1,
                    "threshold": 0,
                }
            ],
            "health-reason-amber",
            "Why Amber:",
            "A high or critical risk is active.",
        ),
        (
            "green",
            [],
            "health-reason-green",
            "Green:",
            "Overall health reflects schedule, effort, risks, blockers, overdue actions",
        ),
        ("not_assessed", [], None, None, None),
    ],
)
def test_project_dashboard_colors_health_reason_label_by_status(
    env: Env,
    health_status: str,
    rules: list[dict[str, object]],
    expected_class: str | None,
    expected_label: str | None,
    expected_text: str | None,
) -> None:
    today = date(2026, 12, 25)
    with env.sessions() as session:
        admin = session.scalar(select(User).where(User.username == "admin1"))
        project = session.scalar(select(Project).order_by(Project.id))
        assert admin is not None and project is not None
        project_id = project.id
        project.current_health = health_status
        if health_status != "not_assessed":
            session.add(
                ProjectHealthHistory(
                    project_id=project_id,
                    as_of_date=today,
                    calculated_health=health_status,
                    effective_health=health_status,
                    triggered_rules=json.dumps(rules),
                    thresholds_used={},
                    rule_version="health-v2",
                    trigger_source="manual",
                    is_override=False,
                    created_by_id=admin.id,
                )
            )
        session.commit()

    env.login("admin1")
    html = env.client.get(f"/projects/progress?project_id={project_id}&end_date=2026-12-25").text
    all_classes = ("health-reason-red", "health-reason-amber", "health-reason-green")
    if expected_class is None:
        for css_class in all_classes:
            assert css_class not in html
        assert "View health details" not in html
        return

    assert f'<span class="{expected_class}">' in html
    assert f"<strong>{expected_label}</strong>" in html
    assert expected_text is not None and expected_text in html
    if health_status == "green":
        assert "Why Green:" not in html
    for css_class in all_classes:
        if css_class != expected_class:
            assert css_class not in html

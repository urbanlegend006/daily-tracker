"""Integration tests covering the 7 feature updates."""

import json
import re
from datetime import date, timedelta

from sqlalchemy import select

from app.domain.choices import EXECUTION_TYPES
from app.models import DailyEntry, Project, ProjectWorkEntry, TestingCategory, TestMetricEntry
from app.services.project_report import project_effort_combo_chart, project_report
from tests.conftest import Env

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
    for query in (entry_code, entry_code.lower(), work_code, work_code.lower(), f"#{numeric_id}"):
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
    work_date = date.today() - timedelta(days=3)
    with env.sessions() as session:
        p1 = session.scalar(select(Project).where(Project.code == "P1"))
        p2 = session.scalar(select(Project).where(Project.code == "P2"))
        cat = session.scalar(select(TestingCategory))
        assert p1 is not None and p2 is not None and cat is not None
        entry = session.scalar(select(DailyEntry).where(DailyEntry.user_id == env.user_id("john")))
        assert entry is not None
        entry_id = entry.id
        # Ensure at least two distinct projects exist on the entry.
        existing_projects = {w.project_id for w in entry.works}
        if p2.id not in existing_projects:
            from app.models import ActivityType

            act = session.scalar(select(ActivityType))
            assert act is not None
            w = ProjectWorkEntry(
                daily_entry_id=entry.id,
                project_id=p2.id,
                activity_type_id=act.id,
                title="Cross-project smoke check",
                hours_min=120,
                status="completed",
            )
            session.add(w)
            session.flush()
            session.add(
                TestMetricEntry(
                    work_entry_id=w.id,
                    testing_category_id=cat.id,
                    execution_type="automated",
                    executed=10,
                    passed=9,
                    failed=1,
                )
            )
            session.commit()
    _ = work_date
    env.login("john")
    page = env.client.get(f"/entries/{entry_id}")
    assert page.status_code == 200
    assert 'data-testid="entry-code"' in page.text
    assert 'data-testid="all-projects-totals"' in page.text
    assert "Expand all" in page.text
    assert "Collapse all" in page.text
    assert "project-work-group" in page.text
    # Multiple projects must NOT have `open` attribute on the group disclosure by default.
    pattern = (
        r'<details class="project-work-group border rounded mb-3" '
        r'data-project-group="[^"]+" open>'
    )
    assert re.search(pattern, page.text) is None

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select

from app.models import (
    DailyEntry,
    Project,
    ProjectAssignment,
    ProjectProgressSnapshot,
    ProjectWorkEntry,
    TestMetricEntry,
    User,
)
from app.utils.formatting import audit_value
from tests.conftest import Env


def test_phase_a_archive_escalation_and_get_progress_readonly(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        proj = Project(
            code="PHASEA",
            name="Phase A Security Project",
            status="active",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
        )
        session.add(proj)
        session.flush()
        proj_id = proj.id
        before_snaps = int(
            session.scalar(
                select(func.count(ProjectProgressSnapshot.id)).where(
                    ProjectProgressSnapshot.project_id == proj_id
                )
            )
            or 0
        )
        session.commit()

    # ARCH-07: GET /projects/progress must not mutate DB
    res = env.client.get(f"/projects/progress?project_id={proj_id}")
    assert res.status_code == 200
    with env.sessions() as session:
        after_snaps = int(
            session.scalar(
                select(func.count(ProjectProgressSnapshot.id)).where(
                    ProjectProgressSnapshot.project_id == proj_id
                )
            )
            or 0
        )
    assert after_snaps == before_snaps

    # ARCH-02: Non-admin with project.onboard cannot archive via project_update
    env.login("lead1" if False else "john")
    with env.sessions() as session:
        john = session.scalar(select(User).where(User.username == "john"))
        assert john is not None
        session.add(
            ProjectAssignment(
                project_id=proj_id,
                user_id=john.id,
                project_role="lead",
                start_date=date(2026, 1, 1),
                is_active=True,
            )
        )
        session.commit()
    res_archive = env.post(
        f"/projects/{proj_id}/edit",
        {
            "code": "PHASEA",
            "name": "Phase A Security Project",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-12-31",
            "status": "archived",
            "priority": "medium",
            "reporting_frequency": "weekly",
        },
    )
    assert res_archive.status_code == 403


def test_phase_a_formatting_fk_and_boundary_fields(env: Env) -> None:
    # ARCH-06: non-user *_id keys must not resolve against user_names
    users = {1: "Admin"}
    assert audit_value(1, key="testing_category_id", users=users) == 1
    assert audit_value(1, key="comment_id", users=users) == 1
    assert audit_value(1, key="user_id", users=users) == "Admin"

    # Boundary tests preserved from QE stress-test cases: 120-char user & 999,999,999 executed tests
    env.login("john")
    with env.sessions() as session:
        long_user = User(
            username="long.boundary",
            email="long.boundary@pfizer.com",
            display_name="N" * 120,
            is_active=True,
        )
        session.add(long_user)
        entry = session.scalar(select(DailyEntry).limit(1))
        assert entry is not None
        work = session.scalar(
            select(ProjectWorkEntry).where(ProjectWorkEntry.daily_entry_id == entry.id)
        )
        assert work is not None
        metric = session.scalar(
            select(TestMetricEntry).where(TestMetricEntry.work_entry_id == work.id)
        )
        if metric is not None:
            metric.executed = 999_999_999
            metric.passed = 999_999_999
            metric.failed = 0
        session.commit()

    page = env.client.get("/projects/progress")
    assert page.status_code == 200

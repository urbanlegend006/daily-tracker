import random
from datetime import date

from sqlalchemy import func, select

from app import cli
from app.models import (
    ActionItem,
    Blocker,
    DailyEntry,
    Dependency,
    FailureFollowUp,
    LeavePlan,
    Project,
    ProjectHealthHistory,
    ProjectProgressSnapshot,
    Risk,
    User,
)
from app.services.demo_seed import DEMO_PROJECTS, DEMO_USERS, seed_demo_data
from tests.conftest import Env


def test_seed_demo_data_populates_two_months_and_is_idempotent(
    env: Env, monkeypatch: object
) -> None:
    anchor = date(2026, 12, 3)
    # Keep the demo-seed test deterministic so both leave-day status branches are exercised.
    monkeypatch.setattr(random, "SystemRandom", lambda: random.Random(20261203))  # type: ignore[attr-defined]
    with env.sessions() as session:
        summary = seed_demo_data(session, today=anchor)
        session.commit()
        assert summary["projects"] == 12
        assert len(summary["users"]) == 5

        admin = session.scalar(select(User).where(User.username == "admin"))
        assert admin is not None
        assert (
            session.scalar(select(func.count(DailyEntry.id)).where(DailyEntry.user_id == admin.id))
            == 0
        )

        projects_count = session.scalar(select(func.count(Project.id))) or 0
        assert projects_count >= 12

        demo_projects = list(
            session.scalars(
                select(Project).where(Project.code.in_({spec["code"] for spec in DEMO_PROJECTS}))
            ).all()
        )
        assert len(demo_projects) == 12
        demo_ids = [project.id for project in demo_projects]
        covered: set[int] = set()
        for model in (Risk, ActionItem, Blocker, Dependency):
            covered.update(
                session.scalars(
                    select(model.project_id).where(model.project_id.in_(demo_ids))
                ).all()
            )
        # Every demo project except one carries at least one RAID item.
        assert len(demo_ids) - len(covered) == 1
        assert (
            len(
                set(
                    session.scalars(
                        select(Risk.project_id).where(Risk.project_id.in_(demo_ids))
                    ).all()
                )
            )
            >= 9
        )
        assert (
            len(
                set(
                    session.scalars(
                        select(ActionItem.project_id).where(ActionItem.project_id.in_(demo_ids))
                    ).all()
                )
            )
            >= 8
        )
        assert (
            len(
                set(
                    session.scalars(
                        select(Blocker.project_id).where(Blocker.project_id.in_(demo_ids))
                    ).all()
                )
            )
            >= 4
        )
        assert (
            len(
                set(
                    session.scalars(
                        select(Dependency.project_id).where(Dependency.project_id.in_(demo_ids))
                    ).all()
                )
            )
            >= 4
        )

        for uname, _, email, _ in DEMO_USERS:
            user = session.scalar(select(User).where(User.email == email))
            assert user is not None, uname
            entries = list(
                session.scalars(select(DailyEntry).where(DailyEntry.user_id == user.id)).all()
            )
            assert len(entries) >= 35
            assert all(e.work_date.weekday() < 5 for e in entries)
            leaves = [e for e in entries if e.day_status == "on_leave"]
            assert 2 <= len(leaves) <= 3
            assert any(e.meeting_min + e.training_min + e.admin_min > 0 for e in entries)
            for e in entries:
                if e.day_status != "on_leave":
                    assert 1 <= len(e.works) <= 4

        assert (session.scalar(select(func.count(LeavePlan.id))) or 0) >= 8
        assert (session.scalar(select(func.count(ProjectProgressSnapshot.id))) or 0) >= 12 * 6
        assert (session.scalar(select(func.count(ProjectHealthHistory.id))) or 0) >= 12 * 2
        assert (session.scalar(select(func.count(FailureFollowUp.id))) or 0) >= 1

        from app.services import health as health_service

        for proj in demo_projects:
            expected_health, _, _ = health_service.calculate(session, proj, anchor)
            assert proj.current_health == expected_health, proj.code

        # Second run is idempotent
        before_entries = session.scalar(select(func.count(DailyEntry.id)))
        seed_demo_data(session, today=anchor)
        session.commit()
        after_entries = session.scalar(select(func.count(DailyEntry.id)))
        assert after_entries == before_entries

    monkeypatch.setattr(cli, "SessionLocal", env.sessions)  # type: ignore[attr-defined]
    assert cli.main(["seed-demo"]) == 0

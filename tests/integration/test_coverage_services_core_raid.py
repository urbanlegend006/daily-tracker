from datetime import date

import pytest
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import FailureFollowUp, Project, User
from app.schemas.raid import ActionInput, BlockerInput, DependencyInput, RiskInput
from app.services import raid as service
from app.utils.timeutil import local_today, utc_now
from tests.conftest import Env


def _user(session, username: str) -> User:
    user = session.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


def _project(session, code: str) -> Project:
    project = session.scalar(select(Project).where(Project.code == code))
    assert project is not None
    return project


def _risk(project_id: int, **overrides) -> RiskInput:
    data = {
        "project_id": project_id,
        "title": "Coverage risk",
        "probability": 1,
        "impact": 1,
        "identified_date": date(2026, 12, 1),
        "status": "open",
    }
    data.update(overrides)
    return RiskInput(**data)


def _blocker(project_id: int, **overrides) -> BlockerInput:
    data = {
        "project_id": project_id,
        "title": "Coverage blocker",
        "severity": "medium",
        "identified_date": date(2026, 12, 1),
        "status": "open",
    }
    data.update(overrides)
    return BlockerInput(**data)


def _dependency(project_id: int, **overrides) -> DependencyInput:
    data = {
        "project_id": project_id,
        "description": "Coverage dependency",
        "required_by_date": date(2026, 12, 31),
        "owner_id": 0,
    }
    data.update(overrides)
    return DependencyInput(**data)


def _action(project_id: int, owner_id: int, **overrides) -> ActionInput:
    data = {
        "project_id": project_id,
        "description": "Coverage action",
        "owner_id": owner_id,
        "assigned_date": date(2026, 12, 1),
        "due_date": date(2026, 12, 15),
        "status": "open",
    }
    data.update(overrides)
    return ActionInput(**data)


def test_risk_guards_scoring_and_archive(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "validation-lead")
        lead = actor.id
        p1 = _project(session, "P1")
        today = local_today()

        with pytest.raises(DomainError) as error:
            service.save_risk(session, None, actor, _risk(999999))
        assert error.value.code == "project_not_found"

        p2 = _project(session, "P2")
        p2.archived_at = utc_now()
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_risk(session, None, actor, _risk(p2.id))
        assert error.value.code == "project_not_found"
        p2.archived_at = None
        session.flush()

        john = _user(session, "john")
        john.is_active = False
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_risk(session, None, actor, _risk(p1.id, owner_id=john.id))
        assert error.value.code == "user_inactive"
        john.is_active = True
        session.flush()

        with pytest.raises(DomainError) as error:
            service.save_risk(session, None, actor, _risk(p1.id, probability=4, impact=4))
        assert error.value.code == "risk_owner_required"

        with pytest.raises(DomainError) as error:
            service.save_risk(
                session,
                None,
                actor,
                _risk(p1.id, probability=4, impact=4, owner_id=lead),
            )
        assert error.value.code == "risk_owner_required"

        risk = service.save_risk(
            session,
            None,
            actor,
            _risk(
                p1.id,
                title="Critical risk",
                probability=5,
                impact=5,
                owner_id=lead,
                target_date=today,
                status="closed",
            ),
        )
        session.commit()
        assert risk.severity == "critical"
        assert risk.closed_date == today

        with pytest.raises(DomainError) as error:
            service.save_risk(
                session,
                None,
                actor,
                _risk(p1.id, version=risk.version + 1),
                item=risk,
            )
        assert error.value.code == "conflict"

        risk.archived_at = utc_now()
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_risk(session, None, actor, _risk(p1.id, version=risk.version), item=risk)
        assert error.value.code == "archived"
        risk.archived_at = None
        session.flush()

        version = risk.version
        service.set_archived(session, None, actor, risk, "risk", True)
        session.flush()
        assert risk.archived_at is not None
        service.set_archived(session, None, actor, risk, "risk", True)
        assert risk.version == version + 1
        service.set_archived(session, None, actor, risk, "risk", False)
        session.flush()
        assert risk.archived_at is None


def test_blocker_and_dependency_writes(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "validation-lead")
        lead = actor.id
        p1 = _project(session, "P1")
        today = local_today()

        blocker = service.save_blocker(
            session,
            None,
            actor,
            _blocker(
                p1.id,
                owner_id=lead,
                status="resolved",
                resolution="Environment restarted",
            ),
        )
        session.commit()
        assert blocker.actual_resolution_date == today

        with pytest.raises(DomainError) as error:
            service.save_blocker(
                session,
                None,
                actor,
                _blocker(p1.id, version=blocker.version + 1),
                item=blocker,
            )
        assert error.value.code == "conflict"

        john = _user(session, "john")
        john.is_active = False
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_blocker(session, None, actor, _blocker(p1.id, owner_id=john.id))
        assert error.value.code == "user_inactive"
        john.is_active = True
        session.flush()

        blocker.archived_at = utc_now()
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_blocker(
                session, None, actor, _blocker(p1.id, version=blocker.version), item=blocker
            )
        assert error.value.code == "archived"
        blocker.archived_at = None
        session.flush()

        dependency = service.save_dependency(
            session,
            None,
            actor,
            _dependency(p1.id, owner_id=lead, is_external=False),
        )
        session.commit()
        assert dependency.owner_id == lead

        external = service.save_dependency(
            session,
            None,
            actor,
            _dependency(p1.id, owner_id=lead, owner_text="Vendor", is_external=True),
        )
        session.commit()
        assert external.owner_id is None

        with pytest.raises(DomainError) as error:
            service.save_dependency(
                session,
                None,
                actor,
                _dependency(p1.id, owner_id=999999),
            )
        assert error.value.code == "user_inactive"

        with pytest.raises(DomainError) as error:
            service.save_dependency(
                session,
                None,
                actor,
                _dependency(p1.id, owner_id=lead, version=dependency.version + 1),
                item=dependency,
            )
        assert error.value.code == "conflict"

        dependency.archived_at = utc_now()
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_dependency(
                session,
                None,
                actor,
                _dependency(p1.id, owner_id=lead, version=dependency.version),
                item=dependency,
            )
        assert error.value.code == "archived"


def test_action_links_validation_summaries_and_archives(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "validation-lead")
        lead = actor.id
        p1 = _project(session, "P1")
        p2 = _project(session, "P2")
        seeded_followup = session.scalar(select(FailureFollowUp))
        assert seeded_followup is not None

        risk = service.save_risk(
            session,
            None,
            actor,
            _risk(p1.id, probability=2, impact=2, owner_id=lead),
        )
        blocker = service.save_blocker(session, None, actor, _blocker(p1.id, owner_id=lead))
        dependency = service.save_dependency(
            session, None, actor, _dependency(p1.id, owner_id=lead)
        )
        other_risk = service.save_risk(
            session,
            None,
            actor,
            _risk(p2.id, probability=2, impact=2, owner_id=lead),
        )
        session.flush()

        actions = []
        for link in (
            f"risk:{risk.id}",
            f"blocker:{blocker.id}",
            f"dependency:{dependency.id}",
            f"followup:{seeded_followup.id}",
        ):
            actions.append(
                service.save_action(session, None, actor, _action(p1.id, lead, link=link))
            )
        unlinked = service.save_action(session, None, actor, _action(p1.id, lead))
        session.commit()

        summaries = [service.action_link_summary(session, item) for item in actions]
        assert summaries[0] is not None and summaries[0][1].startswith("/raid/risks/")
        assert summaries[1] is not None and summaries[1][1].startswith("/raid/blockers/")
        assert summaries[2] is not None and summaries[2][1].startswith("/raid/dependencies/")
        assert summaries[3] is not None and summaries[3][1].startswith("/followups/")
        assert service.action_link_summary(session, unlinked) is None

        assert service.owners_of(risk) == {lead, lead}
        assert service.linked_actions(session, kind="risks", item_id=risk.id)
        assert service.linked_actions(session, kind="unknown", item_id=risk.id) == []

        with pytest.raises(DomainError) as error:
            service.save_action(session, None, actor, _action(p1.id, lead, link="bogus"))
        assert error.value.code == "invalid_link"

        with pytest.raises(DomainError) as error:
            service.save_action(session, None, actor, _action(p1.id, lead, link="risk:abc"))
        assert error.value.code == "invalid_link"

        with pytest.raises(DomainError) as error:
            service.save_action(session, None, actor, _action(p1.id, lead, link="risk:999999"))
        assert error.value.code == "invalid_link"

        with pytest.raises(DomainError) as error:
            service.save_action(
                session, None, actor, _action(p1.id, lead, link=f"risk:{other_risk.id}")
            )
        assert error.value.code == "invalid_link"

        with pytest.raises(DomainError) as error:
            service.save_action(session, None, actor, _action(p1.id, 999999))
        assert error.value.code == "user_inactive"

        with pytest.raises(DomainError) as error:
            service.save_action(
                session,
                None,
                actor,
                _action(p1.id, lead, version=actions[0].version + 1),
                item=actions[0],
            )
        assert error.value.code == "conflict"

        actions[0].archived_at = utc_now()
        session.flush()
        with pytest.raises(DomainError) as error:
            service.save_action(
                session,
                None,
                actor,
                _action(p1.id, lead, version=actions[0].version),
                item=actions[0],
            )
        assert error.value.code == "archived"

        version = unlinked.version
        service.set_archived(session, None, actor, unlinked, "action_item", True)
        session.flush()
        assert unlinked.archived_at is not None
        service.set_archived(session, None, actor, unlinked, "action_item", True)
        assert unlinked.version == version + 1
        service.set_archived(session, None, actor, unlinked, "action_item", False)
        session.flush()
        assert unlinked.archived_at is None

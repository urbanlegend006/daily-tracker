from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.domain.choices import DEFAULT_PHASES
from app.domain.errors import DomainError
from app.models import Project, ProjectAssignment, ProjectPhase, User
from app.schemas.projects import AssignmentInput, DeliverableInput, ProjectInput
from app.services import projects as projects_service
from tests.conftest import Env


def _user(session, username: str) -> User:
    user = session.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


def _project_input(**overrides) -> ProjectInput:
    data = {
        "code": "C1",
        "name": "Coverage Project",
        "start_date": date(2026, 1, 1),
        "planned_end_date": date(2026, 12, 31),
        "status": "active",
        "priority": "high",
        "reporting_frequency": "weekly",
        "planned_effort_hours": Decimal("40"),
    }
    data.update(overrides)
    return ProjectInput(**data)


def _assignment(project: Project, user_id: int, **overrides) -> AssignmentInput:
    data = {
        "user_id": user_id,
        "start_date": project.start_date,
        "end_date": project.planned_end_date,
        "allocation_pct": Decimal("10"),
        "is_active": True,
    }
    data.update(overrides)
    return AssignmentInput(**data)


def _deliverable(**overrides) -> DeliverableInput:
    data = {
        "name": "Coverage deliverable",
        "planned_date": date(2026, 6, 1),
        "status": "in_progress",
        "completion_pct": Decimal("50"),
    }
    data.update(overrides)
    return DeliverableInput(**data)


def test_save_project_create_edit_status_history_and_guards(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "validation-lead")
        lead = actor.id
        with pytest.raises(DomainError) as error:
            projects_service.get_project(session, -1)
        assert error.value.code == "not_found"

        project = projects_service.save_project(
            session,
            None,
            actor,
            _project_input(code="lc1", engineering_lead_id=lead),
        )
        session.commit()
        project_id = project.id
        assert project.code == "LC1"
        assert project.created_by_id == lead
        phases = session.scalars(
            select(ProjectPhase).where(ProjectPhase.project_id == project_id)
        ).all()
        assert len(phases) == len(DEFAULT_PHASES)

        with pytest.raises(DomainError) as error:
            projects_service.save_project(
                session, None, actor, _project_input(code="LC1", name="Duplicate")
            )
        assert error.value.code == "duplicate_code"

        john = _user(session, "john")
        john.is_active = False
        session.commit()
        with pytest.raises(DomainError) as error:
            projects_service.save_project(
                session,
                None,
                actor,
                _project_input(code="LC2", engineering_lead_id=john.id),
            )
        assert error.value.code == "user_inactive"
        john.is_active = True
        session.commit()

        project = session.get(Project, project_id)
        updated = projects_service.save_project(
            session,
            None,
            actor,
            _project_input(
                code="LC1",
                name="Renamed Coverage",
                status="on_hold",
                version=project.version,
            ),
            project=project,
        )
        session.commit()
        assert updated.name == "Renamed Coverage"
        assert updated.current_health == "on_hold"

        with pytest.raises(DomainError) as error:
            projects_service.save_project(
                session,
                None,
                actor,
                _project_input(code="LC1", name="Stale", version=updated.version - 1),
                project=updated,
            )
        assert error.value.code == "conflict"

        projects_service.change_status(session, None, actor, updated, "completed", "Delivered")
        session.commit()
        assert updated.status == "completed"
        assert updated.current_health == "completed"

        version = updated.version
        projects_service.change_status(session, None, actor, updated, "completed", None)
        assert updated.version == version

        projects_service.change_status(session, None, actor, updated, "active", "Restart")
        session.commit()
        assert updated.status == "active"
        assert updated.current_health == "not_assessed"

        with pytest.raises(DomainError) as error:
            projects_service.change_status(session, None, actor, updated, "bogus", None)
        assert error.value.code == "invalid_status"

        projects_service.set_archived(session, None, actor, updated, True, "Done")
        session.commit()
        assert updated.archived_at is not None
        version = updated.version
        projects_service.set_archived(session, None, actor, updated, True, "No-op")
        assert updated.version == version

        with pytest.raises(DomainError) as error:
            projects_service.save_project(
                session,
                None,
                actor,
                _project_input(code="LC1", name="Archived edit", version=updated.version),
                project=updated,
            )
        assert error.value.code == "project_archived"

        with pytest.raises(DomainError) as error:
            projects_service.change_status(session, None, actor, updated, "active", None)
        assert error.value.code == "project_archived"

        projects_service.set_archived(session, None, actor, updated, False, "Restore")
        session.commit()
        assert updated.archived_at is None


def test_save_project_status_and_project_form_values(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "validation-lead")
        project = projects_service.save_project(
            session, None, actor, _project_input(code="FORM1", status="completed")
        )
        session.commit()
        assert project.current_health == "completed"
        history = session.scalars(
            select(projects_service.ProjectStatusHistory).where(
                projects_service.ProjectStatusHistory.project_id == project.id
            )
        ).all()
        assert len(history) == 1
        values = projects_service.project_form_values(project)
        assert values["planned_effort_hours"] == "0"
        assert values["planned_capacity_hours"] == "0"
        assert values["baseline_completion_pct"] == "0"
        assert values["version"] == project.version


def test_assignment_overlap_allocation_and_date_warnings(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "validation-lead")
        john = _user(session, "john")
        project = projects_service.save_project(
            session, None, actor, _project_input(code="AS1", engineering_lead_id=actor.id)
        )
        session.commit()

        result = projects_service.save_assignment(
            session, None, actor, project, _assignment(project, john.id, allocation_pct=100)
        )
        session.commit()
        assert any(w.code == "allocation_exceeds_100" for w in result.warnings)
        assignment_id = result.assignment.id

        with pytest.raises(DomainError) as error:
            projects_service.save_assignment(
                session, None, actor, project, _assignment(project, john.id)
            )
        assert error.value.code == "assignment_overlap"

        inactive = _assignment(
            project,
            john.id,
            start_date=date(2025, 12, 1),
            end_date=date(2027, 1, 1),
            is_active=False,
        )
        result = projects_service.save_assignment(session, None, actor, project, inactive)
        session.commit()
        assert any(w.code == "assignment_outside_project" for w in result.warnings)

        assignment = session.get(ProjectAssignment, assignment_id)
        with pytest.raises(DomainError) as error:
            projects_service.save_assignment(
                session,
                None,
                actor,
                project,
                _assignment(project, john.id, version=assignment.version + 1),
                assignment=assignment,
            )
        assert error.value.code == "conflict"

        projects_service.save_assignment(
            session,
            None,
            actor,
            project,
            _assignment(project, john.id, allocation_pct=20, version=assignment.version),
            assignment=assignment,
        )
        session.commit()
        assert assignment.allocation_bp == 2000

        john.is_active = False
        session.commit()
        with pytest.raises(DomainError) as error:
            projects_service.save_assignment(
                session, None, actor, project, _assignment(project, john.id)
            )
        assert error.value.code == "user_inactive"
        john.is_active = True
        session.commit()

        project.status = "completed"
        session.commit()
        with pytest.raises(DomainError) as error:
            projects_service.save_assignment(
                session, None, actor, project, _assignment(project, john.id)
            )
        assert error.value.code == "project_inactive"
        project.status = "active"
        session.commit()

        project.archived_at = projects_service.utc_now()
        session.commit()
        with pytest.raises(DomainError) as error:
            projects_service.save_assignment(
                session, None, actor, project, _assignment(project, john.id)
            )
        assert error.value.code == "project_inactive"


def test_deliverable_create_update_and_owner_guards(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "validation-lead")
        john = _user(session, "john")
        project = projects_service.save_project(
            session, None, actor, _project_input(code="DL1", engineering_lead_id=actor.id)
        )
        session.commit()

        deliverable = projects_service.save_deliverable(
            session,
            None,
            actor,
            project,
            _deliverable(
                owner_id=john.id,
                status="delivered",
                acceptance_status="accepted",
            ),
        )
        session.commit()
        assert deliverable.completion_bp == 10000

        with pytest.raises(DomainError) as error:
            projects_service.save_deliverable(
                session,
                None,
                actor,
                project,
                _deliverable(version=deliverable.version + 1),
                deliverable=deliverable,
            )
        assert error.value.code == "conflict"

        projects_service.save_deliverable(
            session,
            None,
            actor,
            project,
            _deliverable(name="Renamed", version=deliverable.version),
            deliverable=deliverable,
        )
        session.commit()
        assert deliverable.name == "Renamed"

        john.is_active = False
        session.commit()
        with pytest.raises(DomainError) as error:
            projects_service.save_deliverable(
                session, None, actor, project, _deliverable(owner_id=john.id)
            )
        assert error.value.code == "user_inactive"

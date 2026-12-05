"""Project creation/archive request workflow service (BE-3)."""

from datetime import date

import pytest
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import Project, ProjectAssignment, ProjectPhase, ProjectRequest, User
from app.permissions.policy import Access
from app.schemas.projects import ProjectInput
from app.services import project_requests
from tests.conftest import Env


def _user(session, username: str) -> User:
    user = session.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


def _project(env: Env, code: str = "P1") -> Project:
    with env.sessions() as session:
        project = session.scalar(select(Project).where(Project.code == code))
    assert project is not None
    return project


def _input(env: Env, code: str) -> ProjectInput:
    return ProjectInput.model_validate(
        {
            "code": code,
            "name": f"{code} project",
            "start_date": "2026-01-01",
            "planned_end_date": "2026-12-31",
            "engineering_lead_id": env.user_id("validation-lead"),
        }
    )


def test_submit_and_approve_create_request(env: Env) -> None:
    with env.sessions() as session:
        manager = _user(session, "manager")
        admin = _user(session, "admin1")
        request_row = project_requests.submit_create_request(
            session, None, manager, _input(env, "REQ1"), "Please add this project"
        )
        assert request_row.status == "pending" and request_row.request_type == "create"

        # Admin queue shows it; requester list shows it for the manager.
        admin_access = Access(actor=admin, session=session, scopes={})
        manager_access = Access(actor=manager, session=session, scopes={})
        assert any(
            r.id == request_row.id
            for r in project_requests.list_requests(session, admin_access, mine=False)
        )
        assert any(
            r.id == request_row.id
            for r in project_requests.list_requests(session, manager_access, mine=True)
        )

        project = project_requests.approve_request(session, None, admin, request_row)
        session.commit()
        assert project.status == "active"
        approved = session.get(ProjectRequest, request_row.id)
        assert approved is not None and approved.status == "approved"

        # A second review (approve or reject) is refused.
        with pytest.raises(DomainError) as already:
            project_requests.approve_request(session, None, admin, approved)
        assert already.value.code == "already_reviewed"
        with pytest.raises(DomainError) as reject_late:
            project_requests.reject_request(session, None, admin, approved, "Too late now")
        assert reject_late.value.code == "already_reviewed"


def test_reject_request_requires_reason_and_deletes(env: Env) -> None:
    with env.sessions() as session:
        manager = _user(session, "manager")
        admin = _user(session, "admin1")
        request_row = project_requests.submit_create_request(
            session, None, manager, _input(env, "REQ2"), None
        )
        request_id = request_row.id
        with pytest.raises(DomainError) as short:
            project_requests.reject_request(session, None, admin, request_row, "nope")
        assert short.value.code == "reject_reason_required"

        project_requests.reject_request(session, None, admin, request_row, "Not required now")
        session.commit()
        assert session.get(ProjectRequest, request_id) is None
        assert session.scalar(select(Project.id).where(Project.code == "REQ2")) is None


def test_duplicate_code_at_submit(env: Env) -> None:
    with env.sessions() as session:
        manager = _user(session, "manager")
        with pytest.raises(DomainError) as existing:
            project_requests.submit_create_request(session, None, manager, _input(env, "P1"), None)
        assert existing.value.code == "duplicate_code"

        project_requests.submit_create_request(session, None, manager, _input(env, "DUPQ"), None)
        with pytest.raises(DomainError) as pending:
            project_requests.submit_create_request(
                session, None, manager, _input(env, "dupq"), None
            )
        assert pending.value.code == "duplicate_code"
        session.rollback()


def test_approve_migrated_create_activates_existing_project(env: Env) -> None:
    with env.sessions() as session:
        admin = _user(session, "admin1")
        project = Project(
            code="MIG1",
            name="Migrated pending",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="pending",
        )
        session.add(project)
        session.flush()
        request_row = ProjectRequest(
            request_type="create",
            status="pending",
            requester_id=admin.id,
            project_id=project.id,
        )
        session.add(request_row)
        session.flush()
        approved = project_requests.approve_request(session, None, admin, request_row)
        session.commit()
        assert approved.id == project.id and approved.status == "active"


def test_reject_migrated_request_deletes_hidden_project(env: Env) -> None:
    with env.sessions() as session:
        manager = _user(session, "manager")
        admin = _user(session, "admin1")
        project = Project(
            code="MIGDEL",
            name="Hidden pending",
            start_date=date(2026, 1, 1),
            planned_end_date=date(2026, 12, 31),
            status="pending",
        )
        session.add(project)
        session.flush()
        session.add(
            ProjectPhase(
                project_id=project.id,
                name="Initiation",
                sequence=1,
                status="not_started",
                progress_bp=0,
            )
        )
        session.add(
            ProjectAssignment(
                project_id=project.id,
                user_id=manager.id,
                project_role="engineer",
                allocation_bp=1000,
                start_date=date(2026, 1, 1),
                is_active=True,
            )
        )
        session.flush()
        request_row = ProjectRequest(
            request_type="create",
            status="pending",
            requester_id=manager.id,
            project_id=project.id,
        )
        session.add(request_row)
        session.flush()
        project_requests.reject_request(session, None, admin, request_row, "Not required now")
        session.commit()
        assert session.get(Project, project.id) is None
        assert (
            session.scalar(select(ProjectPhase).where(ProjectPhase.project_id == project.id))
            is None
        )
        assert (
            session.scalar(
                select(ProjectAssignment).where(ProjectAssignment.project_id == project.id)
            )
            is None
        )

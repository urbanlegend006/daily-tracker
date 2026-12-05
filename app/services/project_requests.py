"""Project creation and archive request workflow (BE-3).

Managers/Leads submit requests; the Admin approves or rejects. Approval of a create
request creates an Active project; approval of an archive request archives the project
(guarded by the project version). Rejected requests are deleted; the audit log keeps the
decision and reason. Requesters are notified of the outcome.
"""

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.errors import DomainError, check_version
from app.models import Project, ProjectRequest, User
from app.permissions.policy import Access
from app.schemas.projects import ProjectInput
from app.services import notifications
from app.services import projects as project_service
from app.services.audit import record
from app.utils.timeutil import utc_now

MIN_REASON = 10
ADMIN_QUEUE_LINK = "/admin/project-requests"
REQUESTER_LINK = "/project-requests"


def list_requests(session: Session, access: Access, *, mine: bool) -> list[ProjectRequest]:
    statement = select(ProjectRequest)
    if mine:
        statement = statement.where(ProjectRequest.requester_id == access.actor.id)
    else:
        statement = statement.where(ProjectRequest.status == "pending")
    return list(session.scalars(statement.order_by(ProjectRequest.id.desc())).all())


def _notify_admins(
    session: Session, actor: User, request_row: ProjectRequest, *, title: str
) -> None:
    notifications.notify_users(
        session,
        recipients=notifications.active_admin_ids(session),
        actor=actor,
        category="request",
        entity_type="project_request",
        entity_id=request_row.id,
        title=title,
        summary=request_row.reason or "Project request",
        link_url=ADMIN_QUEUE_LINK,
    )


def _notify_requester(
    session: Session, actor: User, request_row: ProjectRequest, *, outcome: str
) -> None:
    notifications.notify_users(
        session,
        recipients=[request_row.requester_id],
        actor=actor,
        category="request",
        entity_type="project_request",
        entity_id=request_row.id,
        title=f"Project request {outcome}",
        summary=request_row.reason or "",
        link_url=REQUESTER_LINK,
    )


def submit_create_request(
    session: Session,
    request: Request | None,
    actor: User,
    data: ProjectInput,
    reason: str | None,
) -> ProjectRequest:
    request_row = ProjectRequest(
        request_type="create",
        status="pending",
        requester_id=actor.id,
        payload=data.model_dump(mode="json"),
        reason=reason,
    )
    session.add(request_row)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="project_request",
        entity_id=request_row.id,
        action="request_create",
        reason=reason,
        new_values={"code": data.code, "name": data.name},
    )
    _notify_admins(
        session, actor, request_row, title=f"{actor.display_name} requested project {data.code}"
    )
    return request_row


def submit_archive_request(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    reason: str | None = None,
) -> ProjectRequest:
    if project.archived_at is not None:
        raise DomainError("project_archived", "The project is already archived.", status_code=409)
    existing = session.scalar(
        select(ProjectRequest.id).where(
            ProjectRequest.project_id == project.id,
            ProjectRequest.request_type == "archive",
            ProjectRequest.status == "pending",
        )
    )
    if existing is not None:
        raise DomainError(
            "archive_request_exists",
            "An archive request for this project is already pending.",
            status_code=409,
        )
    request_row = ProjectRequest(
        request_type="archive",
        status="pending",
        requester_id=actor.id,
        project_id=project.id,
        target_version=project.version,
        reason=reason,
    )
    session.add(request_row)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="project_request",
        entity_id=request_row.id,
        action="request_archive",
        reason=reason,
        new_values={"project_id": project.id},
    )
    _notify_admins(
        session,
        actor,
        request_row,
        title=f"{actor.display_name} requested to archive {project.code}",
    )
    return request_row


def approve_request(
    session: Session, request: Request | None, actor: User, request_row: ProjectRequest
) -> Project:
    if request_row.status != "pending":
        raise DomainError(
            "already_reviewed", "This request has already been reviewed.", status_code=409
        )
    if request_row.request_type == "create":
        existing = session.get(Project, request_row.project_id) if request_row.project_id else None
        if existing is not None:
            existing.status = "active"
            existing.version += 1
            project = existing
        else:
            data = ProjectInput.model_validate({**(request_row.payload or {}), "status": "active"})
            project = project_service.save_project(
                session, request, actor, data, create_default_phases=True
            )
    else:
        found = session.get(Project, request_row.project_id)
        assert found is not None  # FK guarantees the project exists for an archive request
        check_version(found.version, request_row.target_version)
        project = found
        project_service.set_archived(session, request, actor, project, True, request_row.reason)
    request_row.status = "approved"
    request_row.decided_by_id = actor.id
    request_row.decided_at = utc_now()
    record(
        session,
        request,
        actor=actor,
        entity_type="project_request",
        entity_id=request_row.id,
        action="approve_request",
        new_values={"project_id": project.id},
    )
    _notify_requester(session, actor, request_row, outcome="approved")
    session.flush()
    return project


def reject_request(
    session: Session,
    request: Request | None,
    actor: User,
    request_row: ProjectRequest,
    reason: str | None,
) -> None:
    if request_row.status != "pending":
        raise DomainError(
            "already_reviewed", "This request has already been reviewed.", status_code=409
        )
    clean_reason = (reason or "").strip()
    if len(clean_reason) < MIN_REASON:
        raise DomainError(
            "reject_reason_required",
            "Give a reason of at least 10 characters.",
            field="reason",
        )
    record(
        session,
        request,
        actor=actor,
        entity_type="project_request",
        entity_id=request_row.id,
        action="reject_request",
        reason=clean_reason,
        previous_values={
            "request_type": request_row.request_type,
            "requester_id": request_row.requester_id,
        },
    )
    _notify_requester(session, actor, request_row, outcome="rejected")
    session.delete(request_row)
    session.flush()

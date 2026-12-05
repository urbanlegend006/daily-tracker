"""Project creation request workflow.

Managers and Leads submit creation requests; the Admin approves or rejects. Approval
activates the project. Rejected requests are deleted; the audit log keeps the decision
and reason. Requesters are notified of the outcome. Archiving is an Admin action
(`project.archive`), not a request.
"""

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domain.errors import DomainError
from app.models import (
    ActionItem,
    Blocker,
    Dependency,
    FailureFollowUp,
    Project,
    ProjectAssignment,
    ProjectDeliverable,
    ProjectHealthHistory,
    ProjectMilestone,
    ProjectPhase,
    ProjectProgressConfiguration,
    ProjectProgressSnapshot,
    ProjectRequest,
    ProjectStatusHistory,
    ProjectWorkEntry,
    Risk,
    User,
)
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


def _code_in_use(session: Session, code: str) -> bool:
    """A code is taken by an existing project or a request still waiting for a decision."""
    normalised = code.upper()
    if session.scalar(select(Project.id).where(Project.code == normalised)) is not None:
        return True
    pending_codes = session.scalars(
        select(ProjectRequest.payload).where(
            ProjectRequest.request_type == "create",
            ProjectRequest.status == "pending",
        )
    ).all()
    return any(
        isinstance(payload, dict) and str(payload.get("code", "")).upper() == normalised
        for payload in pending_codes
    )


def _delete_hidden_project(session: Session, project_id: int) -> None:
    """Remove a migrated (hidden) pending project and its rows in FK-safe order.

    Children with ON DELETE RESTRICT on `projects` (deliverables, milestones, work
    entries, assignments, snapshots, health history) must be removed explicitly first.
    """
    for entity in (ActionItem, FailureFollowUp, Risk, Blocker, Dependency):
        session.execute(delete(entity).where(entity.project_id == project_id))
    for child in (
        ProjectWorkEntry,
        ProjectDeliverable,
        ProjectMilestone,
        ProjectAssignment,
        ProjectProgressSnapshot,
        ProjectHealthHistory,
        ProjectPhase,
        ProjectStatusHistory,
        ProjectProgressConfiguration,
    ):
        session.execute(delete(child).where(child.project_id == project_id))
    session.execute(delete(Project).where(Project.id == project_id))


def submit_create_request(
    session: Session,
    request: Request | None,
    actor: User,
    data: ProjectInput,
    reason: str | None,
) -> ProjectRequest:
    if _code_in_use(session, data.code):
        raise DomainError(
            "duplicate_code",
            "A project or pending request already uses this code.",
            field="code",
            status_code=409,
        )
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


def approve_request(
    session: Session, request: Request | None, actor: User, request_row: ProjectRequest
) -> Project:
    if request_row.status != "pending":
        raise DomainError(
            "already_reviewed", "This request has already been reviewed.", status_code=409
        )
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
    hidden_project_id = request_row.project_id
    session.delete(request_row)
    session.flush()
    if hidden_project_id is not None:
        _delete_hidden_project(session, hidden_project_id)

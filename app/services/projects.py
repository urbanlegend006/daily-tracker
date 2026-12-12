"""Project onboarding and planning entities (spec §15-17, business-rules §9-10)."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.domain.choices import DEFAULT_PHASES
from app.domain.errors import DomainError, FieldError, check_version
from app.models import (
    Project,
    ProjectAssignment,
    ProjectDeliverable,
    ProjectPhase,
    ProjectStatusHistory,
    User,
)
from app.schemas.projects import (
    AssignmentInput,
    DeliverableInput,
    ProjectInput,
)
from app.services import notifications
from app.services.audit import capture, record
from app.services.progress import configuration_for
from app.utils.timeutil import utc_now

PROJECT_FIELDS = (
    "code",
    "name",
    "description",
    "engineering_lead_id",
    "start_date",
    "planned_end_date",
    "actual_end_date",
    "status",
    "priority",
    "reporting_frequency",
)
AUDIT_PROJECT_FIELDS = (
    *PROJECT_FIELDS,
    "planned_effort_min",
    "planned_capacity_min",
    "baseline_completion_bp",
)


def _minutes(hours: Decimal | None) -> int | None:
    return None if hours is None else int((hours * 60).to_integral_value())


def _bp(pct: Decimal) -> int:
    return int((pct * 100).to_integral_value())


def _require_active_users(
    session: Session, user_ids: list[int | None], field_names: list[str]
) -> None:
    for user_id, field_name in zip(user_ids, field_names, strict=True):
        if user_id is None:
            continue
        user = session.get(User, user_id)
        if user is None or not user.is_active:
            raise DomainError("user_inactive", "Choose an active user.", field=field_name)


def get_project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise DomainError("not_found", "Project not found.", status_code=404)
    return project


def save_project(
    session: Session,
    request: Request | None,
    actor: User,
    data: ProjectInput,
    *,
    project: Project | None = None,
    create_default_phases: bool = False,
) -> Project:
    duplicate = session.scalar(
        select(Project.id).where(func.lower(Project.code) == data.code.lower())
    )
    if duplicate is not None and (project is None or duplicate != project.id):
        raise DomainError(
            "duplicate_code",
            "Another project already uses this code.",
            field="code",
            status_code=409,
        )
    _require_active_users(
        session,
        [data.engineering_lead_id],
        ["engineering_lead_id"],
    )
    is_new = project is None
    before = capture(project, AUDIT_PROJECT_FIELDS) if project is not None else None
    previous_status = project.status if project is not None else None
    if project is None:
        project = Project(created_by_id=actor.id, version=1, current_health="not_assessed")
        session.add(project)
    else:
        if project.archived_at is not None:
            raise DomainError(
                "project_archived", "Restore the project before editing it.", status_code=409
            )
        check_version(project.version, data.version)
        project.version += 1
    for name in PROJECT_FIELDS:
        setattr(project, name, getattr(data, name))
    project.planned_effort_min = _minutes(data.planned_effort_hours) or 0
    project.planned_capacity_min = _minutes(data.planned_capacity_hours) or 0
    project.planned_test_cases = data.planned_test_cases
    project.planned_automation_candidates = data.planned_automation_candidates
    project.baseline_completion_bp = (
        None
        if data.baseline_completion_pct is None
        else int((data.baseline_completion_pct * 100).to_integral_value())
    )
    project.code = data.code.upper()
    project.updated_by_id = actor.id
    if project.status == "archived" and project.archived_at is None:
        project.archived_at = utc_now()
        project.on_hold = False
        project.on_hold_reason = None
    session.flush()
    if is_new:
        for sequence, name in enumerate(DEFAULT_PHASES, start=1):
            session.add(ProjectPhase(project_id=project.id, name=name, sequence=sequence))
    if previous_status != project.status:
        session.add(
            ProjectStatusHistory(
                project_id=project.id,
                from_status=previous_status,
                to_status=project.status,
                reason="Project onboarded." if is_new else "Status changed on edit.",
                changed_by_id=actor.id,
                changed_at=utc_now(),
            )
        )
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="project",
        entity_id=project.id,
        action="create" if is_new else "update",
        previous_values=before,
        new_values=capture(project, AUDIT_PROJECT_FIELDS),
    )
    if previous_status is not None and previous_status != project.status:
        record(
            session,
            request,
            actor=actor,
            entity_type="project",
            entity_id=project.id,
            action="status_transition",
            previous_values={"status": previous_status},
            new_values={"status": project.status},
        )
    configuration_for(session, project.id)
    notifications.notify_project_change(
        session,
        actor,
        project,
        action="created" if is_new else "updated",
    )
    return project


def set_on_hold(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    on_hold: bool,
    reason: str | None,
) -> None:
    """Put an active project on hold or resume it. Logging continues with a warning."""
    if project.archived_at is not None:
        raise DomainError("project_archived", "Restore the project first.", status_code=409)
    if on_hold and len((reason or "").strip()) < 10:
        raise DomainError(
            "on_hold_reason_required",
            "Give a reason of at least 10 characters.",
            field="reason",
        )
    if project.on_hold == on_hold:
        return
    previous = project.on_hold
    project.on_hold = on_hold
    project.on_hold_reason = reason.strip() if on_hold and reason else None
    project.version += 1
    record(
        session,
        request,
        actor=actor,
        entity_type="project",
        entity_id=project.id,
        action="on_hold" if on_hold else "resume",
        reason=reason,
        previous_values={"on_hold": previous},
        new_values={"on_hold": on_hold, "reason": project.on_hold_reason},
    )
    notifications.notify_project_change(
        session,
        actor,
        project,
        action="put on hold" if on_hold else "resumed",
        summary=reason or f"{project.name} ({project.code})",
    )
    session.flush()


def set_archived(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    archived: bool,
    reason: str | None,
) -> None:
    if archived == (project.status == "archived"):
        return
    project.status = "archived" if archived else "active"
    project.archived_at = utc_now() if archived else None
    project.on_hold = False
    project.on_hold_reason = None
    project.version += 1
    session.add(
        ProjectStatusHistory(
            project_id=project.id,
            from_status="active" if archived else "archived",
            to_status=project.status,
            reason=reason,
            changed_by_id=actor.id,
            changed_at=utc_now(),
        )
    )
    record(
        session,
        request,
        actor=actor,
        entity_type="project",
        entity_id=project.id,
        action="archive" if archived else "restore",
        reason=reason,
    )
    session.flush()


# --- assignments --------------------------------------------------------------------------


@dataclass
class AssignmentResult:
    assignment: ProjectAssignment
    warnings: list[FieldError]


def save_assignment(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    data: AssignmentInput,
    *,
    assignment: ProjectAssignment | None = None,
) -> AssignmentResult:
    warnings: list[FieldError] = []
    if project.archived_at is not None or project.status != "active":
        raise DomainError("project_inactive", "Assignments need an open project.", status_code=409)
    user = session.get(User, data.user_id)
    if user is None or not user.is_active:
        raise DomainError("user_inactive", "Choose an active user.", field="user_id")
    end = data.end_date or date.max
    overlap = select(ProjectAssignment.id).where(
        ProjectAssignment.project_id == project.id,
        ProjectAssignment.user_id == data.user_id,
        ProjectAssignment.is_active.is_(True),
        ProjectAssignment.start_date <= end,
        or_(ProjectAssignment.end_date.is_(None), ProjectAssignment.end_date >= data.start_date),
    )
    if assignment is not None:
        overlap = overlap.where(ProjectAssignment.id != assignment.id)
    if data.is_active and session.scalar(overlap) is not None:
        raise DomainError(
            "assignment_overlap",
            "This user already has an overlapping assignment on the project.",
            field="start_date",
        )
    other_allocation = (
        session.scalar(
            select(func.coalesce(func.sum(ProjectAssignment.allocation_bp), 0)).where(
                ProjectAssignment.user_id == data.user_id,
                ProjectAssignment.is_active.is_(True),
                ProjectAssignment.start_date <= end,
                or_(
                    ProjectAssignment.end_date.is_(None),
                    ProjectAssignment.end_date >= data.start_date,
                ),
                ProjectAssignment.id != (assignment.id if assignment else -1),
            )
        )
        or 0
    )
    if data.is_active and int(other_allocation) + _bp(data.allocation_pct) > 10000:
        warnings.append(
            FieldError(
                "allocation_exceeds_100",
                f"{user.display_name} is allocated more than 100% across projects.",
                "allocation_pct",
            )
        )
    if data.start_date < project.start_date or (
        data.end_date is not None and data.end_date > project.planned_end_date
    ):
        warnings.append(
            FieldError(
                "assignment_outside_project",
                "The assignment extends beyond the project's dates.",
                "start_date",
            )
        )
    is_new = assignment is None
    fields = (
        "user_id",
        "project_role",
        "allocation_bp",
        "planned_allocation_min",
        "start_date",
        "end_date",
        "is_active",
        "notes",
    )
    before = capture(assignment, fields) if assignment else None
    if assignment is None:
        assignment = ProjectAssignment(project_id=project.id, version=1)
        session.add(assignment)
    else:
        check_version(assignment.version, data.version)
        assignment.version += 1
    assignment.user_id = data.user_id
    assignment.project_role = data.project_role
    assignment.allocation_bp = _bp(data.allocation_pct)
    assignment.planned_allocation_min = _minutes(data.planned_allocation_hours)
    assignment.start_date = data.start_date
    assignment.end_date = data.end_date
    assignment.is_active = data.is_active
    assignment.notes = data.notes
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="project_assignment",
        entity_id=assignment.id,
        action="assignment_change" if not is_new else "create",
        previous_values=before,
        new_values={**capture(assignment, fields), "project_id": project.id},
    )
    notifications.notify_assignment_change(session, actor, project, assignment, created=is_new)
    return AssignmentResult(assignment, warnings)


# --- deliverables ------------------------------------------------------------------------


def save_deliverable(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    data: DeliverableInput,
    *,
    deliverable: ProjectDeliverable | None = None,
) -> ProjectDeliverable:
    _require_active_users(session, [data.owner_id], ["owner_id"])
    fields = (
        "name",
        "owner_id",
        "planned_date",
        "actual_date",
        "status",
        "completion_bp",
        "acceptance_status",
    )
    before = capture(deliverable, fields) if deliverable else None
    if deliverable is None:
        deliverable = ProjectDeliverable(project_id=project.id, version=1)
        session.add(deliverable)
    else:
        check_version(deliverable.version, data.version)
        deliverable.version += 1
    deliverable.name = data.name
    deliverable.description = data.description
    deliverable.owner_id = data.owner_id
    deliverable.planned_date = data.planned_date
    deliverable.actual_date = data.actual_date
    deliverable.status = data.status
    deliverable.completion_bp = (
        10000 if data.status in {"delivered", "accepted"} else _bp(data.completion_pct)
    )
    deliverable.acceptance_criteria = data.acceptance_criteria
    deliverable.acceptance_status = data.acceptance_status
    deliverable.comments = data.comments
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="project_deliverable",
        entity_id=deliverable.id,
        action="update" if before else "create",
        previous_values=before,
        new_values=capture(deliverable, fields),
    )
    return deliverable


def project_form_values(project: Project) -> dict[str, Any]:
    values: dict[str, Any] = {name: getattr(project, name) for name in PROJECT_FIELDS}
    values["planned_effort_hours"] = f"{Decimal(project.planned_effort_min) / 60:g}"
    values["planned_capacity_hours"] = f"{Decimal(project.planned_capacity_min) / 60:g}"
    values["baseline_completion_pct"] = f"{Decimal(project.baseline_completion_bp) / 100:g}"
    values["version"] = project.version
    return values

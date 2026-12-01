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
    ProjectMilestone,
    ProjectPhase,
    ProjectStatusHistory,
    User,
)
from app.schemas.projects import (
    AssignmentInput,
    DeliverableInput,
    MilestoneInput,
    PhaseInput,
    ProjectInput,
)
from app.services import notifications
from app.services.audit import capture, record
from app.services.progress import configuration_for, milestone_weight_total
from app.utils.timeutil import utc_now

PROJECT_FIELDS = (
    "code",
    "name",
    "description",
    "business_unit",
    "customer",
    "project_manager_id",
    "validation_lead_id",
    "engineering_lead_id",
    "start_date",
    "planned_end_date",
    "actual_end_date",
    "current_phase",
    "status",
    "priority",
    "planned_team_size",
    "planned_test_cases",
    "planned_ui_test_cases",
    "planned_api_test_cases",
    "planned_integration_test_cases",
    "planned_automation_candidates",
    "initial_scope",
    "success_criteria",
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
        [data.project_manager_id, data.validation_lead_id, data.engineering_lead_id],
        ["project_manager_id", "validation_lead_id", "engineering_lead_id"],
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
    project.code = data.code.upper()
    project.planned_effort_min = _minutes(data.planned_effort_hours) or 0
    project.planned_capacity_min = _minutes(data.planned_capacity_hours) or 0
    project.baseline_completion_bp = _bp(data.baseline_completion_pct)
    project.updated_by_id = actor.id
    if project.status in {"on_hold", "completed"}:
        project.current_health = project.status
    session.flush()
    if is_new and create_default_phases:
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


def change_status(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    status: str,
    reason: str | None,
) -> None:
    allowed = {"proposed", "onboarding", "active", "on_hold", "completed", "cancelled"}
    if status not in allowed:
        raise DomainError("invalid_status", "Choose a valid project status.", field="status")
    if project.archived_at is not None:
        raise DomainError("project_archived", "Restore the project first.", status_code=409)
    if status == project.status:
        return
    previous = project.status
    project.status = status
    project.version += 1
    if status in {"on_hold", "completed"}:
        project.current_health = status
    elif previous in {"on_hold", "completed"}:
        project.current_health = "not_assessed"
    session.add(
        ProjectStatusHistory(
            project_id=project.id,
            from_status=previous,
            to_status=status,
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
        action="status_transition",
        reason=reason,
        previous_values={"status": previous},
        new_values={"status": status},
    )
    notifications.notify_project_change(
        session,
        actor,
        project,
        action=f"moved to {status.replace('_', ' ')}",
        summary=reason or f"{project.name} ({previous} → {status})",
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
    if archived == (project.archived_at is not None):
        return
    project.archived_at = utc_now() if archived else None
    project.version += 1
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
    if project.archived_at is not None or project.status in {"cancelled", "completed", "archived"}:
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


# --- phases, milestones, deliverables ----------------------------------------------------


def save_phase(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    data: PhaseInput,
    *,
    phase: ProjectPhase | None = None,
) -> ProjectPhase:
    clash = select(ProjectPhase.id).where(
        ProjectPhase.project_id == project.id, ProjectPhase.sequence == data.sequence
    )
    if phase is not None:
        clash = clash.where(ProjectPhase.id != phase.id)
    if session.scalar(clash) is not None:
        raise DomainError(
            "phase_sequence_taken",
            "Another phase already uses this order number.",
            field="sequence",
        )
    fields = (
        "name",
        "sequence",
        "planned_start_date",
        "planned_end_date",
        "actual_start_date",
        "actual_end_date",
        "progress_bp",
        "status",
    )
    before = capture(phase, fields) if phase else None
    if phase is None:
        phase = ProjectPhase(project_id=project.id, version=1)
        session.add(phase)
    else:
        check_version(phase.version, data.version)
        phase.version += 1
    phase.name = data.name
    phase.sequence = data.sequence
    phase.planned_start_date = data.planned_start_date
    phase.planned_end_date = data.planned_end_date
    phase.actual_start_date = data.actual_start_date
    phase.actual_end_date = data.actual_end_date
    phase.status = data.status
    phase.progress_bp = 10000 if data.status == "completed" else _bp(data.progress_pct)
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="project_phase",
        entity_id=phase.id,
        action="update" if before else "create",
        previous_values=before,
        new_values=capture(phase, fields),
    )
    return phase


def save_milestone(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    data: MilestoneInput,
    *,
    milestone: ProjectMilestone | None = None,
) -> tuple[ProjectMilestone, list[FieldError]]:
    if data.phase_id is not None:
        phase = session.get(ProjectPhase, data.phase_id)
        if phase is None or phase.project_id != project.id:
            raise DomainError(
                "phase_mismatch", "The phase does not belong to this project.", field="phase_id"
            )
    _require_active_users(session, [data.owner_id], ["owner_id"])
    dependencies = []
    for dependency_id in set(data.depends_on_ids):
        dependency = session.get(ProjectMilestone, dependency_id)
        if dependency is None or dependency.project_id != project.id:
            raise DomainError(
                "dependency_invalid",
                "Milestone dependencies must be in the same project.",
                field="depends_on_ids",
            )
        dependencies.append(dependency)
    if milestone is not None and _creates_cycle(milestone, dependencies):
        raise DomainError(
            "dependency_cycle",
            "Milestone dependencies cannot form a cycle.",
            field="depends_on_ids",
        )
    fields = (
        "name",
        "phase_id",
        "planned_start_date",
        "planned_completion_date",
        "actual_completion_date",
        "weight_bp",
        "progress_bp",
        "status",
        "owner_id",
        "priority",
    )
    before = capture(milestone, fields) if milestone else None
    if milestone is None:
        milestone = ProjectMilestone(project_id=project.id, version=1)
        session.add(milestone)
    else:
        check_version(milestone.version, data.version)
        milestone.version += 1
    milestone.name = data.name
    milestone.description = data.description
    milestone.phase_id = data.phase_id
    milestone.planned_start_date = data.planned_start_date
    milestone.planned_completion_date = data.planned_completion_date
    milestone.actual_completion_date = data.actual_completion_date
    milestone.weight_bp = _bp(data.weight_pct)
    milestone.progress_bp = _bp(data.progress_pct)
    milestone.status = data.status
    milestone.owner_id = data.owner_id
    milestone.priority = data.priority
    milestone.comments = data.comments
    milestone.depends_on = dependencies
    session.flush()
    warnings: list[FieldError] = []
    total = milestone_weight_total(session, project.id)
    if total != 10000:
        config = configuration_for(session, project.id)
        message = f"Active milestone weights total {Decimal(total) / 100:g}% (must be 100%)."
        if config.method == "milestone_weighted" and project.status not in {
            "proposed",
            "onboarding",
        }:
            raise DomainError("milestone_weights_invalid", message, field="weight_pct")
        warnings.append(FieldError("milestone_weights_incomplete", message, "weight_pct"))
    record(
        session,
        request,
        actor=actor,
        entity_type="project_milestone",
        entity_id=milestone.id,
        action="update" if before else "create",
        previous_values=before,
        new_values=capture(milestone, fields),
    )
    return milestone, warnings


def _creates_cycle(milestone: ProjectMilestone, dependencies: list[ProjectMilestone]) -> bool:
    stack = list(dependencies)
    seen: set[int] = set()
    while stack:
        current = stack.pop()
        if current.id == milestone.id:
            return True
        if current.id in seen:
            continue
        seen.add(current.id)
        stack.extend(current.depends_on)
    return False


def save_deliverable(
    session: Session,
    request: Request | None,
    actor: User,
    project: Project,
    data: DeliverableInput,
    *,
    deliverable: ProjectDeliverable | None = None,
) -> ProjectDeliverable:
    if data.milestone_id is not None:
        milestone = session.get(ProjectMilestone, data.milestone_id)
        if milestone is None or milestone.project_id != project.id:
            raise DomainError(
                "milestone_mismatch",
                "The milestone does not belong to this project.",
                field="milestone_id",
            )
    _require_active_users(session, [data.owner_id], ["owner_id"])
    fields = (
        "name",
        "milestone_id",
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
    deliverable.milestone_id = data.milestone_id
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

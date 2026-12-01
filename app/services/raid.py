"""Risks, blockers, dependencies and action items (spec §26, business-rules §7-8)."""

from typing import Any

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculations.risk import risk_score, risk_severity
from app.domain.errors import DomainError, check_version
from app.models import (
    ActionItem,
    Blocker,
    Dependency,
    FailureFollowUp,
    Project,
    ProjectMilestone,
    Risk,
    User,
)
from app.schemas.raid import ActionInput, BlockerInput, DependencyInput, RiskInput
from app.services import app_settings, notifications
from app.services.audit import capture, record
from app.utils.timeutil import local_today, utc_now

LINK_TARGETS: dict[str, tuple[str, type[Any]]] = {
    "risk": ("risk_id", Risk),
    "blocker": ("blocker_id", Blocker),
    "followup": ("followup_id", FailureFollowUp),
    "milestone": ("milestone_id", ProjectMilestone),
    "dependency": ("dependency_id", Dependency),
}


def _open_project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None or project.archived_at is not None:
        raise DomainError("project_not_found", "Choose an open project.", field="project_id")
    return project


def _active_user(session: Session, user_id: int | None, field_name: str) -> None:
    if user_id is None:
        return
    user = session.get(User, user_id)
    if user is None or not user.is_active:
        raise DomainError("user_inactive", "Choose an active user.", field=field_name)


def _columns(model: Any) -> list[str]:
    return [
        column.name
        for column in model.__table__.columns
        if column.name not in {"id", "created_at", "updated_at", "version", "archived_at"}
    ]


def _save(
    session: Session,
    request: Request | None,
    actor: User,
    model: Any,
    values: dict[str, Any],
    item: Any,
    version: int | None,
    entity_type: str,
) -> Any:
    fields = _columns(model)
    before = capture(item, fields) if item is not None else None
    if item is None:
        item = model(version=1, created_by_id=actor.id)
        session.add(item)
    else:
        if item.archived_at is not None:
            raise DomainError("archived", "Restore the item before editing it.", status_code=409)
        check_version(item.version, version)
        item.version += 1
    for key, value in values.items():
        setattr(item, key, value)
    session.flush()
    notifications.notify_raid(session, actor, entity_type, item, created=before is None)
    record(
        session,
        request,
        actor=actor,
        entity_type=entity_type,
        entity_id=item.id,
        action="update" if before else "create",
        previous_values=before,
        new_values=capture(item, fields),
    )
    return item


def save_risk(
    session: Session,
    request: Request | None,
    actor: User,
    data: RiskInput,
    item: Risk | None = None,
) -> Risk:
    _open_project(session, data.project_id)
    _active_user(session, data.owner_id, "owner_id")
    settings = app_settings.load(session)
    score = risk_score(data.probability, data.impact)
    severity = risk_severity(
        score,
        low_max=int(settings.risk_band_low_max),
        medium_max=int(settings.risk_band_medium_max),
        high_max=int(settings.risk_band_high_max),
    )
    if severity in {"high", "critical"} and (data.owner_id is None or data.target_date is None):
        raise DomainError(
            "risk_owner_required",
            "High and critical risks need an owner and a target date.",
            field="owner_id" if data.owner_id is None else "target_date",
        )
    values = data.model_dump(exclude={"version"})
    values.update(risk_score=score, severity=severity)
    if data.status == "closed" and data.closed_date is None:
        values["closed_date"] = local_today()
    result: Risk = _save(session, request, actor, Risk, values, item, data.version, "risk")
    return result


def save_blocker(
    session: Session,
    request: Request | None,
    actor: User,
    data: BlockerInput,
    item: Blocker | None = None,
) -> Blocker:
    _open_project(session, data.project_id)
    _active_user(session, data.owner_id, "owner_id")
    values = data.model_dump(exclude={"version"})
    if data.status in {"resolved", "closed"} and data.actual_resolution_date is None:
        values["actual_resolution_date"] = local_today()
    result: Blocker = _save(session, request, actor, Blocker, values, item, data.version, "blocker")
    return result


def save_dependency(
    session: Session,
    request: Request | None,
    actor: User,
    data: DependencyInput,
    item: Dependency | None = None,
) -> Dependency:
    _open_project(session, data.project_id)
    _active_user(session, data.owner_id, "owner_id")
    result: Dependency = _save(
        session,
        request,
        actor,
        Dependency,
        data.model_dump(exclude={"version"}),
        item,
        data.version,
        "dependency",
    )
    return result


def save_action(
    session: Session,
    request: Request | None,
    actor: User,
    data: ActionInput,
    item: ActionItem | None = None,
) -> ActionItem:
    _open_project(session, data.project_id)
    _active_user(session, data.owner_id, "owner_id")
    values = data.model_dump(exclude={"version", "link"})
    for column, _ in LINK_TARGETS.values():
        values[column] = None
    if data.link:
        kind, _, raw_id = data.link.partition(":")
        if kind not in LINK_TARGETS or not raw_id.isdigit():
            raise DomainError("invalid_link", "Choose a valid related item.", field="link")
        column, model = LINK_TARGETS[kind]
        target = session.get(model, int(raw_id))
        if target is None or target.project_id != data.project_id:
            raise DomainError(
                "invalid_link", "The related item must belong to the project.", field="link"
            )
        values[column] = target.id
    result: ActionItem = _save(
        session, request, actor, ActionItem, values, item, data.version, "action_item"
    )
    return result


def set_archived(
    session: Session,
    request: Request | None,
    actor: User,
    item: Any,
    entity_type: str,
    archived: bool,
) -> None:
    if archived == (item.archived_at is not None):
        return
    item.archived_at = utc_now() if archived else None
    item.version += 1
    record(
        session,
        request,
        actor=actor,
        entity_type=entity_type,
        entity_id=item.id,
        action="archive" if archived else "restore",
    )
    session.flush()


def owners_of(item: Any) -> set[int | None]:
    return {getattr(item, "owner_id", None), getattr(item, "created_by_id", None)}


def linked_actions(session: Session, *, kind: str, item_id: int) -> list[ActionItem]:
    """Return non-archived action items linked to a RAID item, follow-up, or milestone."""
    column_map = {
        "risks": ActionItem.risk_id,
        "blockers": ActionItem.blocker_id,
        "dependencies": ActionItem.dependency_id,
        "followup": ActionItem.followup_id,
        "milestone": ActionItem.milestone_id,
    }
    col = column_map.get(kind)
    if col is None:
        return []
    return list(
        session.scalars(
            select(ActionItem)
            .where(col == item_id, ActionItem.archived_at.is_(None))
            .order_by(ActionItem.due_date.asc(), ActionItem.id.desc())
        ).all()
    )


def action_link_summary(session: Session, item: ActionItem) -> tuple[str, str] | None:
    """Resolve human-readable label and target URL for an ActionItem's linked parent."""
    if item.risk_id and (risk := session.get(Risk, item.risk_id)):
        return f"Risk #{risk.id}: {risk.title}", f"/raid/risks/{risk.id}"
    if item.blocker_id and (blocker := session.get(Blocker, item.blocker_id)):
        return f"Blocker #{blocker.id}: {blocker.title}", f"/raid/blockers/{blocker.id}"
    if item.dependency_id and (dep := session.get(Dependency, item.dependency_id)):
        return f"Dependency #{dep.id}: {dep.description[:60]}", f"/raid/dependencies/{dep.id}"
    if item.followup_id and (fu := session.get(FailureFollowUp, item.followup_id)):
        return f"Follow-up #{fu.id}: {fu.failure_summary[:60]}", f"/followups/{fu.id}"
    if item.milestone_id and (ms := session.get(ProjectMilestone, item.milestone_id)):
        return f"Milestone: {ms.name}", f"/projects/{ms.project_id}?tab=plan"
    return None

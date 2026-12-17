"""Shared Jira-style comments (threaded) and changelog history helpers."""

from typing import Any

from fastapi import Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.domain.errors import DomainError
from app.models import AuditEvent, EntityComment, Project, User
from app.services import notifications
from app.services.audit import record
from app.utils import formatting

COMMENT_ENTITY_TYPES = frozenset(
    {
        "daily_entry",
        "project_work_entry",
        "project",
        "followup",
        "risk",
        "blocker",
        "dependency",
        "action_item",
    }
)

ENTITY_LABELS = {
    "daily_entry": "Daily entry",
    "project_work_entry": "Project work",
    "project": "Project",
    "project_phase": "Project phase",
    "project_milestone": "Milestone",
    "followup": "Follow-up",
    "risk": "Risk",
    "blocker": "Blocker",
    "dependency": "Dependency",
    "action_item": "Action item",
    "user": "User",
    "app_setting": "Application setting",
    "non_working_day": "Non-working day",
    "team": "Team",
    "team_membership": "Team membership",
    "progress_snapshot": "Progress snapshot",
    "project_health_history": "Project health",
}

ACTION_LABELS = {
    "create": "Created",
    "update": "Updated",
    "submit": "Submitted",
    "resubmit": "Resubmitted",
    "status_transition": "Status changed",
    "override": "Override recorded",
    "settings_change": "Setting changed",
    "password_reset_requested": "Password reset requested",
    "development_admin_seeded": "Development Admin seeded",
    "sign_in": "Signed in",
    "sign_in_failed": "Sign-in failed",
    "lockout": "Account locked",
    "password_change": "Password changed",
    "password_reset": "Password reset",
    "unlock": "Account unlocked",
    "copy": "Copied",
    "discard": "Discarded",
    "calendar_day_create": "Calendar day created",
    "calendar_day_delete": "Calendar day removed",
}


KEY_LABELS = {
    "project_id": "Project",
    "owner_id": "Owner",
    "action_owner_id": "Action owner",
    "review_owner_id": "Review owner",
    "user_id": "User",
    "created_by_id": "Created by",
    "daily_entry_id": "Daily entry",
    "work_entry_id": "Task",
    "work_date": "Work date",
    "due_at": "Due",
    "target_review_time": "Target review time",
    "required_by": "Required by",
    "actual_resolution_date": "Actual resolution",
    "target_resolution_date": "Target resolution",
    "planned_end_date": "Planned end date",
}


def humanize_key(key: str) -> str:
    """Turn a stored/audit field key into a readable label without changing stored data."""
    if key in KEY_LABELS:
        return KEY_LABELS[key]
    cleaned = key
    for suffix in ("_id", "_min", "_bp"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)]
            break
    parts = [part.replace("_", " ").strip() for part in cleaned.split(".")]
    text = " · ".join(part.capitalize() for part in parts if part)
    return text or key


def humanize_entity(value: str) -> str:
    return ENTITY_LABELS.get(value, value.replace("_", " ").capitalize())


def humanize_action(value: str) -> str:
    return ACTION_LABELS.get(value, value.replace("_", " ").capitalize())


def list_comments(session: Session, entity_type: str, entity_id: int) -> list[EntityComment]:
    """Return top-level comments with author and nested replies for an entity."""
    return list(
        session.scalars(
            select(EntityComment)
            .options(
                selectinload(EntityComment.author),
                selectinload(EntityComment.replies).selectinload(EntityComment.author),
            )
            .where(
                EntityComment.entity_type == entity_type,
                EntityComment.entity_id == entity_id,
                EntityComment.parent_id.is_(None),
            )
            .order_by(EntityComment.created_at.asc(), EntityComment.id.asc())
        ).all()
    )


def list_comments_bulk(
    session: Session, entity_type: str, entity_ids: list[int]
) -> dict[int, list[EntityComment]]:
    """Return top-level comments grouped by entity_id for a list of entities."""
    grouped: dict[int, list[EntityComment]] = {eid: [] for eid in entity_ids}
    if not entity_ids:
        return grouped
    rows = session.scalars(
        select(EntityComment)
        .options(
            selectinload(EntityComment.author),
            selectinload(EntityComment.replies).selectinload(EntityComment.author),
        )
        .where(
            EntityComment.entity_type == entity_type,
            EntityComment.entity_id.in_(entity_ids),
            EntityComment.parent_id.is_(None),
        )
        .order_by(EntityComment.created_at.asc(), EntityComment.id.asc())
    ).all()
    for comment in rows:
        grouped.setdefault(comment.entity_id, []).append(comment)
    return grouped


def add_comment(
    session: Session,
    request: Request | None,
    actor: User,
    entity_type: str,
    entity_id: int,
    body: str,
    parent_id: int | None = None,
) -> EntityComment:
    """Validate and persist a comment or reply, and record an audit event."""
    if entity_type not in COMMENT_ENTITY_TYPES:
        raise DomainError("invalid_entity", "Comments are not supported for this item.")
    cleaned = body.strip()
    if not cleaned:
        raise DomainError("comment_required", "Enter a comment before posting.", field="body")
    if len(cleaned) > 4000:
        raise DomainError(
            "comment_too_long", "Comment must be at most 4000 characters.", field="body"
        )
    if parent_id is not None:
        parent = session.get(EntityComment, parent_id)
        if parent is None or parent.entity_type != entity_type or parent.entity_id != entity_id:
            raise DomainError("invalid_parent", "Cannot reply to that comment.")
    comment = EntityComment(
        entity_type=entity_type,
        entity_id=entity_id,
        parent_id=parent_id,
        author_id=actor.id,
        body=cleaned,
    )
    session.add(comment)
    session.flush()
    notifications.notify_comment(session, actor, comment)
    record(
        session,
        request,
        actor=actor,
        entity_type=entity_type,
        entity_id=entity_id,
        action="comment_add",
        new_values={"comment_id": comment.id, "parent_id": parent_id, "body": cleaned[:200]},
    )
    return comment


def list_history(
    session: Session,
    entity_type: str,
    entity_id: int,
    extra_targets: list[tuple[str, int]] | None = None,
) -> list[dict[str, Any]]:
    """Return chronological Jira-style changelog entries from the operational audit log."""
    filters = [
        (AuditEvent.entity_type == entity_type) & (AuditEvent.entity_id == entity_id),
    ]
    for etype, eid in extra_targets or []:
        filters.append((AuditEvent.entity_type == etype) & (AuditEvent.entity_id == eid))

    events = session.scalars(
        select(AuditEvent)
        .where(or_(*filters))
        .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        .limit(100)
    ).all()

    user_names: dict[int, str] = (
        {row[0]: row[1] for row in session.execute(select(User.id, User.display_name)).all()}
        if events
        else {}
    )
    project_codes: dict[int, str] = (
        {row[0]: row[1] for row in session.execute(select(Project.id, Project.code)).all()}
        if events
        else {}
    )
    history: list[dict[str, Any]] = []
    for ev in events:
        prev = ev.previous_values or {}
        curr = ev.new_values or {}
        changed = ev.changed_fields
        keys: list[str]
        if isinstance(changed, dict):
            raw_keys = changed.get("fields")
            keys = (
                [str(key) for key in raw_keys]
                if isinstance(raw_keys, list)
                else sorted(set(prev) | set(curr))
            )
        elif isinstance(changed, list):
            keys = [str(key) for key in changed]
        else:
            keys = sorted(set(prev) | set(curr))
        changes = [
            {
                "field": humanize_key(key),
                "old": formatting.audit_value(prev.get(key), key, user_names, project_codes),
                "new": formatting.audit_value(curr.get(key), key, user_names, project_codes),
            }
            for key in keys
            if prev.get(key) != curr.get(key) or key in curr
        ]
        history.append(
            {
                "occurred_at": ev.occurred_at,
                "actor_name": ev.actor_name or "System",
                "actor_role": ev.actor_role,
                "action": humanize_action(ev.action),
                "entity_type": humanize_entity(ev.entity_type),
                "reason": ev.reason,
                "changes": changes,
            }
        )
    return history

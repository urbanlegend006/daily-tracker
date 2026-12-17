"""Notification generation, querying, and read-state management."""

from collections.abc import Iterable
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.models import (
    ActionItem,
    Blocker,
    DailyEntry,
    Dependency,
    EntityComment,
    FailureFollowUp,
    Notification,
    Permission,
    Project,
    ProjectAssignment,
    ProjectWorkEntry,
    Risk,
    Role,
    RolePermission,
    RoleRequest,
    Team,
    User,
)
from app.utils.timeutil import utc_now

NOTIFICATION_CATEGORIES = frozenset(
    {"comment", "reply", "followup", "raid", "daily_entry", "project", "request"}
)

_RAID_MODELS: dict[str, tuple[type[Any], str, str]] = {
    "risk": (Risk, "risks", "Risk"),
    "blocker": (Blocker, "blockers", "Blocker"),
    "dependency": (Dependency, "dependencies", "Dependency"),
    "action_item": (ActionItem, "actions", "Action item"),
}


def sanitize_link_url(url: str) -> str:
    """Allow only safe relative application URLs for notification targets."""
    cleaned = url.strip()
    if not cleaned or not cleaned.startswith("/") or cleaned.startswith("//") or "\\" in cleaned:
        return "/"
    return cleaned[:300]


def _truncate(text: str | None, limit: int) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def display_summary(title: str | None, summary: str | None) -> str:
    """Return the notification summary only when it adds information beyond the title."""
    text = " ".join((summary or "").split())
    if not text:
        return ""
    clean_title = " ".join((title or "").split()).casefold()
    if text.casefold() in clean_title:
        return ""
    return text


def active_admin_ids(session: Session) -> list[int]:
    """Return user IDs of all active non-system Admin users."""
    return list(
        session.scalars(
            select(User.id).where(
                User.is_active.is_(True),
                User.is_system.is_(False),
                User.account_status == "active",
                User.roles.any(Role.code == "admin"),
            )
        ).all()
    )


def team_supervisor_ids(session: Session, team_id: int | None) -> list[int]:
    """Return the active lead and manager IDs for a team."""
    if team_id is None:
        return []
    team = session.get(Team, team_id)
    if team is None:
        return []
    return [uid for uid in (team.lead_user_id, team.manager_user_id) if uid is not None]


def project_member_ids(session: Session, project_id: int) -> list[int]:
    """Return leads, manager, and actively assigned user IDs for a project."""
    project = session.get(Project, project_id)
    if project is None:
        return []
    recipients: list[int] = [uid for uid in (project.engineering_lead_id,) if uid is not None]
    assigned = session.scalars(
        select(ProjectAssignment.user_id).where(
            ProjectAssignment.project_id == project_id,
            ProjectAssignment.is_active.is_(True),
        )
    ).all()
    recipients.extend(assigned)
    return recipients


def notify_users(
    session: Session,
    *,
    recipients: Iterable[int | None],
    actor: User | None,
    category: str,
    entity_type: str,
    entity_id: int,
    title: str,
    summary: str = "",
    link_url: str = "/",
) -> int:
    """Create unread notification rows for active recipients, excluding the actor."""
    actor_id = actor.id if actor is not None else None
    candidate_ids = {uid for uid in recipients if uid is not None and uid != actor_id}
    if not candidate_ids:
        return 0
    active_ids = list(
        session.scalars(
            select(User.id).where(
                User.id.in_(candidate_ids),
                User.is_active.is_(True),
                User.is_system.is_(False),
                User.account_status == "active",
            )
        ).all()
    )
    if not active_ids:
        return 0
    safe_category = category if category in NOTIFICATION_CATEGORIES else "request"
    safe_link = sanitize_link_url(link_url)
    clean_title = _truncate(title, 160)
    clean_summary = _truncate(summary, 300)
    for uid in active_ids:
        session.add(
            Notification(
                recipient_user_id=uid,
                actor_user_id=actor_id,
                category=safe_category,
                entity_type=entity_type[:64],
                entity_id=entity_id,
                title=clean_title,
                summary=clean_summary,
                link_url=safe_link,
                is_read=False,
            )
        )
    return len(active_ids)


def _comment_target(
    session: Session, entity_type: str, entity_id: int
) -> tuple[str, str, list[int]]:
    """Resolve human label, target URL, and primary owner/stakeholder IDs for a comment."""
    if entity_type == "daily_entry":
        entry = session.get(DailyEntry, entity_id)
        if entry is None:
            return "Daily entry", "/", []
        recipients = [entry.user_id, *team_supervisor_ids(session, entry.team_id)]
        return (
            f"Daily entry ({entry.work_date.isoformat()})",
            f"/entries/{entry.id}#comments",
            recipients,
        )

    if entity_type == "project_work_entry":
        work = session.get(ProjectWorkEntry, entity_id)
        if work is None:
            return "Task entry", "/", []
        entry = session.get(DailyEntry, work.daily_entry_id)
        work_recipients: list[int] = []
        if entry is not None:
            work_recipients.append(entry.user_id)
            work_recipients.extend(team_supervisor_ids(session, entry.team_id))
        link = f"/entries/{work.daily_entry_id}#comments"
        return f"Task '{_truncate(work.title, 40)}'", link, work_recipients

    if entity_type == "project":
        project = session.get(Project, entity_id)
        if project is None:
            return "Project", "/projects", []
        return (
            f"Project {project.code}",
            f"/projects/{project.id}?tab=comments",
            project_member_ids(session, project.id),
        )

    if entity_type == "followup":
        followup = session.get(FailureFollowUp, entity_id)
        if followup is None:
            return "Follow-up", "/followups", []
        recipients = [
            uid
            for uid in (
                followup.review_owner_id,
                followup.action_owner_id,
                followup.created_by_id,
            )
            if uid is not None
        ]
        if followup.daily_entry_id is not None:
            linked_entry = session.get(DailyEntry, followup.daily_entry_id)
            if linked_entry is not None:
                recipients.append(linked_entry.user_id)
        return (
            f"Follow-up #{followup.id}",
            f"/followups/{followup.id}#comments",
            recipients,
        )

    if entity_type in _RAID_MODELS:
        model, slug, prefix = _RAID_MODELS[entity_type]
        item = session.get(model, entity_id)
        if item is None:
            return prefix, "/raid", []
        recipients = [
            uid
            for uid in (getattr(item, "owner_id", None), getattr(item, "created_by_id", None))
            if uid is not None
        ]
        return (
            f"{prefix}: {_truncate(getattr(item, 'title', ''), 40)}",
            f"/raid/{slug}/{item.id}#comments",
            recipients,
        )

    return "Item", "/", []


def _filter_project_scoped_recipients(
    session: Session,
    entity_type: str,
    entity_id: int,
    candidate_ids: Iterable[int | None],
) -> list[int]:
    """Ensure thread-reply recipients still have access to project-scoped entities."""
    if entity_type in {"daily_entry", "project_work_entry"}:
        return [uid for uid in candidate_ids if uid is not None]
    project_id: int | None = None
    explicit_owners: set[int | None] = set()
    if entity_type == "project":
        project_id = entity_id
    elif entity_type == "followup":
        followup = session.get(FailureFollowUp, entity_id)
        if followup is None:
            return []
        project_id = followup.project_id
        explicit_owners = {
            followup.review_owner_id,
            followup.action_owner_id,
            followup.created_by_id,
        }
    elif entity_type in _RAID_MODELS:
        model = _RAID_MODELS[entity_type][0]
        item = session.get(model, entity_id)
        if item is None:
            return []
        project_id = getattr(item, "project_id", None)
        explicit_owners = {
            getattr(item, "owner_id", None),
            getattr(item, "created_by_id", None),
        }
    if project_id is None:
        return []
    global_viewers = set(
        session.scalars(
            select(User.id)
            .join(User.roles)
            .join(RolePermission, RolePermission.role_id == Role.id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(
                User.is_active.is_(True),
                User.is_system.is_(False),
                Permission.code == "project.view",
                RolePermission.scope == "all",
            )
        ).all()
    )
    allowed = explicit_owners | set(project_member_ids(session, project_id)) | global_viewers
    return [uid for uid in candidate_ids if uid is not None and uid in allowed]


def notify_comment(session: Session, actor: User, comment: EntityComment) -> int:
    """Notify relevant owners and thread participants when a comment or reply is added."""
    label, link_url, recipients = _comment_target(session, comment.entity_type, comment.entity_id)
    is_reply = comment.parent_id is not None
    if is_reply and comment.parent_id is not None:
        parent = session.get(EntityComment, comment.parent_id)
        if parent is not None:
            recipients.append(parent.author_id)
        siblings = session.scalars(
            select(EntityComment.author_id).where(EntityComment.parent_id == comment.parent_id)
        ).all()
        recipients.extend(siblings)
        title = f"{actor.display_name} replied on {label}"
        category = "reply"
    else:
        title = f"{actor.display_name} commented on {label}"
        category = "comment"
    filtered = _filter_project_scoped_recipients(
        session, comment.entity_type, comment.entity_id, recipients
    )
    return notify_users(
        session,
        recipients=filtered,
        actor=actor,
        category=category,
        entity_type=comment.entity_type,
        entity_id=comment.entity_id,
        title=title,
        summary=comment.body,
        link_url=link_url,
    )


def notify_followup(
    session: Session, actor: User, followup: FailureFollowUp, *, created: bool
) -> int:
    """Notify owners and linked entry author when a follow-up is created or updated."""
    recipients: list[int | None] = [
        followup.review_owner_id,
        followup.action_owner_id,
        followup.created_by_id,
    ]
    if followup.daily_entry_id is not None:
        entry = session.get(DailyEntry, followup.daily_entry_id)
        if entry is not None:
            recipients.append(entry.user_id)
    verb = "created" if created else f"updated ({followup.review_status.replace('_', ' ')})"
    return notify_users(
        session,
        recipients=recipients,
        actor=actor,
        category="followup",
        entity_type="followup",
        entity_id=followup.id,
        title=f"{actor.display_name} {verb} follow-up #{followup.id}",
        summary=followup.failure_summary,
        link_url=f"/followups/{followup.id}",
    )


def notify_raid(
    session: Session, actor: User, entity_type: str, item: Any, *, created: bool
) -> int:
    """Notify owner/creator and project lead on RAID creation or update."""
    _, slug, prefix = _RAID_MODELS.get(entity_type, (object, "risks", "RAID item"))
    recipients: list[int | None] = [
        getattr(item, "owner_id", None),
        getattr(item, "created_by_id", None),
    ]
    project_id = getattr(item, "project_id", None)
    if project_id is not None:
        project = session.get(Project, project_id)
        if project is not None:
            for uid in (project.engineering_lead_id,):
                if uid is not None:
                    recipients.append(uid)
    verb = "logged" if created else f"updated ({getattr(item, 'status', 'open')})"
    item_title = _truncate(getattr(item, "title", ""), 60)
    headline = f"{actor.display_name} {verb} {prefix.lower()}"
    return notify_users(
        session,
        recipients=recipients,
        actor=actor,
        category="raid",
        entity_type=entity_type,
        entity_id=item.id,
        title=f"{headline}: {item_title}" if item_title else headline,
        summary=getattr(item, "title", ""),
        link_url=f"/raid/{slug}/{item.id}",
    )


def notify_entry_activity(session: Session, actor: User, entry: DailyEntry, *, action: str) -> int:
    """Notify entry owner (on edits by others) and team supervisors on submissions."""
    recipients: list[int | None] = []
    if entry.user_id != actor.id:
        recipients.append(entry.user_id)
        title = f"{actor.display_name} updated your daily entry ({entry.work_date.isoformat()})"
    else:
        recipients.extend(team_supervisor_ids(session, entry.team_id))
        verb = "submitted" if action in {"submit", "resubmit"} else "updated"
        title = f"{actor.display_name} {verb} daily entry ({entry.work_date.isoformat()})"
    day_label = entry.day_status.replace("_", " ")
    return notify_users(
        session,
        recipients=recipients,
        actor=actor,
        category="daily_entry",
        entity_type="daily_entry",
        entity_id=entry.id,
        title=title,
        summary=f"Recorded {entry.calc_total_recorded_min / 60:g}h ({day_label})",
        link_url=f"/entries/{entry.id}",
    )


def notify_entry_transition(
    session: Session, actor: User, entry: DailyEntry, *, action: str, reason: str | None
) -> int:
    """Notify the entry author when a supervisor posts review feedback or status changes."""
    labels = {
        "review": "marked your daily entry reviewed",
        "return": "returned your daily entry for updates",
        "lock": "locked your daily entry",
        "unlock": "unlocked your daily entry",
        "comment": "left review feedback on your daily entry",
    }
    phrase = labels.get(action, f"updated your daily entry ({action})")
    return notify_users(
        session,
        recipients=[entry.user_id],
        actor=actor,
        category="daily_entry",
        entity_type="daily_entry",
        entity_id=entry.id,
        title=f"{actor.display_name} {phrase}",
        summary=reason or f"Entry date: {entry.work_date.isoformat()}",
        link_url=f"/entries/{entry.id}",
    )


def notify_project_change(
    session: Session, actor: User, project: Project, *, action: str, summary: str = ""
) -> int:
    """Notify assigned project members and lead about project creation or status changes."""
    recipients = project_member_ids(session, project.id)
    return notify_users(
        session,
        recipients=recipients,
        actor=actor,
        category="project",
        entity_type="project",
        entity_id=project.id,
        title=f"{actor.display_name} {action} project {project.code}",
        summary=summary or project.name,
        link_url=f"/projects/{project.id}",
    )


def notify_assignment_change(
    session: Session,
    actor: User,
    project: Project,
    assignment: ProjectAssignment,
    *,
    created: bool,
) -> int:
    """Notify the assigned user when added or updated on a project."""
    verb = "assigned you to" if created else "updated your assignment on"
    return notify_users(
        session,
        recipients=[assignment.user_id],
        actor=actor,
        category="project",
        entity_type="project",
        entity_id=project.id,
        title=f"{actor.display_name} {verb} {project.code}",
        summary=f"Role: {assignment.project_role} ({assignment.start_date.isoformat()})",
        link_url=f"/projects/{project.id}",
    )


def notify_role_request(
    session: Session, actor: User, role_request: RoleRequest, *, outcome: str
) -> int:
    """Notify admins on new role requests or the requester on approval/rejection."""
    if outcome == "requested":
        return notify_users(
            session,
            recipients=active_admin_ids(session),
            actor=actor,
            category="request",
            entity_type="role_request",
            entity_id=role_request.id,
            title=f"{actor.display_name} requested new role '{role_request.name}'",
            summary=role_request.description or f"Code: {role_request.code}",
            link_url="/admin/roles",
        )
    return notify_users(
        session,
        recipients=[role_request.requested_by_id],
        actor=actor,
        category="request",
        entity_type="role_request",
        entity_id=role_request.id,
        title=f"Role request '{role_request.name}' {outcome}",
        summary=role_request.review_notes or f"Reviewed by {actor.display_name}",
        link_url="/roles/request",
    )


NOTIFICATION_RETENTION_DAYS = 90


def prune_read_notifications(session: Session, days: int = NOTIFICATION_RETENTION_DAYS) -> int:
    """Delete read notifications older than the retention window; unread ones are kept."""
    cutoff = utc_now() - timedelta(days=days)
    result: Any = session.execute(
        delete(Notification).where(
            Notification.is_read.is_(True),
            Notification.read_at.is_not(None),
            Notification.read_at < cutoff,
        )
    )
    return int(getattr(result, "rowcount", 0) or 0)


def unread_count(session: Session, user_id: int) -> int:
    """Return the count of unread notifications for a user."""
    count = session.scalar(
        select(func.count(Notification.id)).where(
            Notification.recipient_user_id == user_id,
            Notification.is_read.is_(False),
        )
    )
    return int(count or 0)


def list_notifications(
    session: Session,
    user_id: int,
    *,
    category: str = "all",
    unread_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Notification], int]:
    """Return paginated notifications for a user plus total matching count."""
    filters = [Notification.recipient_user_id == user_id]
    if unread_only:
        filters.append(Notification.is_read.is_(False))
    if category == "comments":
        filters.append(Notification.category.in_(("comment", "reply")))
    elif category == "feedback":
        filters.append(Notification.category.in_(("followup", "raid")))
    elif category == "activity":
        filters.append(Notification.category.in_(("daily_entry", "project", "request")))
    elif category in NOTIFICATION_CATEGORIES:
        filters.append(Notification.category == category)

    total = int(session.scalar(select(func.count(Notification.id)).where(*filters)) or 0)
    rows = list(
        session.scalars(
            select(Notification)
            .options(selectinload(Notification.actor))
            .where(*filters)
            .order_by(
                Notification.is_read.asc(), Notification.created_at.desc(), Notification.id.desc()
            )
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return rows, total


def mark_read(session: Session, user_id: int, notification_id: int) -> Notification | None:
    """Mark a single user-owned notification as read and return it."""
    item = session.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.recipient_user_id == user_id,
        )
    )
    if item is None:
        return None
    if not item.is_read:
        item.is_read = True
        item.read_at = utc_now()
        session.flush()
    return item


def mark_all_read(session: Session, user_id: int) -> int:
    """Mark all unread notifications for the user as read; return updated count."""
    now = utc_now()
    result: Any = session.execute(
        update(Notification)
        .where(
            Notification.recipient_user_id == user_id,
            Notification.is_read.is_(False),
        )
        .values(is_read=True, read_at=now)
    )
    session.flush()
    return int(getattr(result, "rowcount", 0) or 0)

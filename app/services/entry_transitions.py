"""Daily-entry review state machine (business-rules §2). Only this module changes review status."""

from fastapi import Request
from sqlalchemy.orm import Session

from app.domain.errors import DomainError
from app.models import DailyEntry, ReviewComment
from app.permissions.policy import Access
from app.services import notifications
from app.services.audit import record
from app.utils.timeutil import utc_now

# action -> (allowed source statuses, target status or None for no change, permission)
TRANSITIONS: dict[str, tuple[frozenset[str], str | None, str]] = {
    "review": (frozenset({"submitted"}), "reviewed", "entry.review"),
    "return": (frozenset({"submitted"}), "returned", "entry.review"),
    "lock": (frozenset({"reviewed"}), "locked", "entry.lock"),
    "unlock": (frozenset({"reviewed", "locked"}), "returned", "entry.unlock"),
    "comment": (
        frozenset({"submitted", "reviewed", "returned", "locked"}),
        None,
        "entry.review",
    ),
}
REASON_REQUIRED = frozenset({"return", "unlock", "comment"})
MIN_REASON_LENGTH = 10


def allowed_actions(access: Access, entry: DailyEntry) -> list[str]:
    actions = []
    for action, (sources, _, permission) in TRANSITIONS.items():
        if entry.status not in sources or not access.can_on_entry(permission, entry):
            continue
        if entry.user_id == access.actor.id and action != "unlock":
            continue
        actions.append(action)
    return actions


def transition_entry(
    session: Session,
    request: Request | None,
    access: Access,
    entry: DailyEntry,
    *,
    action: str,
    reason: str | None = None,
    confirmed_work_ids: set[int] | None = None,
) -> None:
    actor = access.actor
    if action not in TRANSITIONS:
        raise DomainError("invalid_transition", "Unknown review action.", status_code=422)
    sources, target, permission = TRANSITIONS[action]
    if entry.user_id == actor.id and action != "unlock":
        raise DomainError(
            "self_review_forbidden", "You cannot review your own entry.", status_code=403
        )
    access.require(permission)
    if not access.can_on_entry(permission, entry):
        raise DomainError(
            "entry_out_of_scope", "This entry is outside your scope.", status_code=403
        )
    if entry.status not in sources:
        raise DomainError(
            "invalid_transition",
            f"Cannot {action} an entry that is {entry.status}.",
            status_code=409,
        )
    reason = (reason or "").strip() or None
    if action in REASON_REQUIRED and (reason is None or len(reason) < MIN_REASON_LENGTH):
        raise DomainError(
            f"{action}_comment_required",
            f"A comment of at least {MIN_REASON_LENGTH} characters is required.",
            field="reason",
        )

    previous_status = entry.status
    now = utc_now()
    if action == "review":
        flagged = {
            work.id
            for work in entry.works
            if work.assignment_warning and work.assignment_confirmed_by_id is None
        }
        confirmed = confirmed_work_ids or set()
        if not flagged.issubset(confirmed):
            raise DomainError(
                "assignment_confirmation_required",
                "Confirm the project work recorded on unassigned projects before reviewing.",
                extra={"work_ids": sorted(flagged)},
            )
        for work in entry.works:
            if work.id in flagged:
                work.assignment_confirmed_by_id = actor.id
        entry.reviewed_at = now
        entry.reviewed_by_id = actor.id
    elif action == "return":
        entry.review_comments = reason
        entry.reviewed_at = now
        entry.reviewed_by_id = actor.id
    elif action == "unlock":
        entry.review_comments = reason
    if target is not None:
        entry.status = target
        entry.version += 1
    if reason or action != "comment":
        session.add(
            ReviewComment(
                daily_entry_id=entry.id,
                author_id=actor.id,
                action=action,
                body=reason or f"Entry marked {target}.",
            )
        )
    if target is not None:
        record(
            session,
            request,
            actor=actor,
            entity_type="daily_entry",
            entity_id=entry.id,
            action="status_transition",
            reason=reason,
            previous_values={"status": previous_status},
            new_values={"status": entry.status, "action": action},
        )
    record(
        session,
        request,
        actor=actor,
        entity_type="daily_entry",
        entity_id=entry.id,
        action="unlock_return" if action == "unlock" else action,
        reason=reason,
        previous_values={"status": previous_status},
        new_values={"status": entry.status},
    )
    notifications.notify_entry_transition(session, actor, entry, action=action, reason=reason)
    session.flush()

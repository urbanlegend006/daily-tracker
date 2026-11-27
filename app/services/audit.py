from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import Request
from sqlalchemy.orm import Session

from app.audit_store import queue_event
from app.models import User
from app.models.base import utc_now

# Never persisted in audit details, whatever the caller passes.
SENSITIVE_KEYS = frozenset({"password", "password_hash", "secret", "token", "csrf_token"})


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set):
        return [_json_safe(item) for item in value]
    return value


def _clean(values: dict[str, Any] | None) -> dict[str, Any] | None:
    if values is None:
        return None
    return {
        key: _json_safe(value) for key, value in values.items() if key.lower() not in SENSITIVE_KEYS
    }


def capture(obj: object, fields: Iterable[str]) -> dict[str, Any]:
    """Snapshot selected attributes of an ORM object for before/after audit comparison."""
    return {name: _json_safe(getattr(obj, name, None)) for name in fields}


def record(
    session: Session,
    request: Request | None,
    *,
    actor: User | None,
    entity_type: str,
    entity_id: int | None,
    action: str,
    reason: str | None = None,
    new_values: dict[str, Any] | None = None,
    previous_values: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Add an audit event to the same transaction as the application change."""
    previous = _clean(previous_values)
    new = _clean(new_values)
    changed: list[str] | None = None
    if previous is not None and new is not None:
        changed = sorted(key for key in new if previous.get(key) != new.get(key))
        previous = {key: previous.get(key) for key in changed}
        new = {key: new.get(key) for key in changed}
        if not changed and action == "update":
            return None
    row: dict[str, Any] = {
        "occurred_at": utc_now(),
        "actor_user_id": actor.id if actor else None,
        "actor_name": actor.display_name if actor else None,
        "actor_role": actor.job_title if actor else None,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "action": action[:32],
        "reason": reason,
        "changed_fields": {"fields": changed} if changed is not None else None,
        "new_values": new,
        "previous_values": previous,
        "correlation_id": (
            getattr(request.state, "request_id", None) if request is not None else None
        )
        or str(uuid4()),
        "client_ip": request.client.host if request is not None and request.client else None,
        "user_agent": request.headers.get("user-agent", "")[:200] if request is not None else None,
    }
    queue_event(session, row)
    return row

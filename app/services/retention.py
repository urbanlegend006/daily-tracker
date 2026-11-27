"""Activity-log retention: export old request rows to an archive file, then remove them.

Change-audit records (`audit_events`) are never removed. A database trigger only allows deleting
request rows older than the cutoff recorded in `activity_retention`, which can only move forward.
"""

import json
import logging
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from app.database import write_intent
from app.models import ActivityRetention, RequestLog
from app.utils.timeutil import utc_now

logger = logging.getLogger("daily_tracker.retention")
COLUMNS = [column.name for column in RequestLog.__table__.columns]


def _row(log: RequestLog) -> dict[str, Any]:
    values = {name: getattr(log, name) for name in COLUMNS}
    values["occurred_at"] = log.occurred_at.isoformat()
    return values


def prune_activity(engine: Engine, days: int, archive_dir: Path) -> tuple[int, Path | None]:
    """Archive and delete request activity older than `days`; return (rows, archive file)."""
    if days < 2:
        raise ValueError("Keep at least 2 days of request activity.")
    cutoff = (utc_now() - timedelta(days=days)).replace(microsecond=0)
    with write_intent(), Session(engine) as session:
        logs = session.scalars(
            select(RequestLog).where(RequestLog.occurred_at < cutoff).order_by(RequestLog.id)
        ).all()
        if not logs:
            return 0, None
        archive_dir.mkdir(parents=True, exist_ok=True)
        target = archive_dir / f"activity-log_{cutoff:%Y%m%dT%H%M%S}_{logs[-1].id}.jsonl"
        temporary = target.with_suffix(".jsonl.tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            for log in logs:
                handle.write(json.dumps(_row(log), sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
        retention = session.get(ActivityRetention, 1)
        if retention is None:
            session.add(ActivityRetention(id=1, cutoff=cutoff))
        elif retention.cutoff.replace(tzinfo=None) < cutoff.replace(tzinfo=None):
            retention.cutoff = cutoff
        session.flush()
        session.execute(
            delete(RequestLog).where(RequestLog.occurred_at < cutoff),
            execution_options={"synchronize_session": False},
        )
        session.commit()
        logger.info("Archived %d request activity row(s) to %s.", len(logs), target)
        return len(logs), target

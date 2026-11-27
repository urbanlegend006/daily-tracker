"""Overdue rules (business-rules §8). Overdue is always computed, never stored."""

from datetime import date, datetime

from app.domain.choices import TERMINAL


def is_overdue_date(kind: str, status: str, due: date | None, today: date) -> bool:
    return due is not None and status not in TERMINAL[kind] and due < today


def is_overdue_at(kind: str, status: str, due_at: datetime | None, now: datetime) -> bool:
    if due_at is None or status in TERMINAL[kind]:
        return False
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=now.tzinfo)
    return due_at < now

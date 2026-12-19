"""Shared time-bucketing and chart builders for personal and team dashboards."""

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    DailyEntry,
    Project,
    ProjectProgressSnapshot,
    ProjectWorkEntry,
    TestMetricEntry,
)


def _bucket_start(day: date, *, daily: bool) -> date:
    return day if daily else day - timedelta(days=day.weekday())


def _bucket_dates(start: date, end: date, *, daily: bool) -> list[date]:
    first = _bucket_start(start, daily=daily)
    last = _bucket_start(end, daily=daily)
    step = timedelta(days=1 if daily else 7)
    values: list[date] = []
    current = first
    while current <= last:
        values.append(current)
        current += step
    return values


def _bucket_label(day: date, *, daily: bool) -> str:
    return day.strftime("%d %b") if daily else f"Week of {day:%d %b}"


def _test_totals(session: Session, conditions: list[Any]) -> dict[str, int]:
    row = session.execute(
        select(
            func.coalesce(func.sum(TestMetricEntry.executed), 0),
            func.coalesce(func.sum(TestMetricEntry.passed), 0),
            func.coalesce(func.sum(TestMetricEntry.failed), 0),
            func.coalesce(func.sum(TestMetricEntry.blocked), 0),
            func.coalesce(func.sum(TestMetricEntry.skipped), 0),
        )
        .join(ProjectWorkEntry, ProjectWorkEntry.id == TestMetricEntry.work_entry_id)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .join(Project, Project.id == ProjectWorkEntry.project_id)
        .where(*conditions)
    ).one()
    executed, passed, failed, blocked, skipped = (int(value) for value in row)
    return {
        "executed": executed,
        "passed": passed,
        "failed": failed,
        "blocked": blocked,
        "skipped": skipped,
    }


def _progress_trend_chart(
    session: Session, project_ids: list[int], start: date, end: date
) -> dict[str, Any]:
    """Build a time-series chart of planned vs actual project progress (%) over snapshot dates."""
    help_text = (
        "Average planned vs. approved actual progress (%) across visible active projects "
        "on each snapshot date within the selected period."
    )
    if not project_ids:
        return {
            "type": "line",
            "title": "Portfolio average progress trend (%)",
            "help": help_text,
            "x_label": "Snapshot date",
            "y_label": "Progress %",
            "categories": [],
            "series": [],
        }
    rows = session.scalars(
        select(ProjectProgressSnapshot)
        .where(
            ProjectProgressSnapshot.project_id.in_(project_ids),
            ProjectProgressSnapshot.snapshot_date >= start,
            ProjectProgressSnapshot.snapshot_date <= end,
        )
        .order_by(ProjectProgressSnapshot.snapshot_date.asc(), ProjectProgressSnapshot.id.asc())
    ).all()
    by_date: dict[date, list[ProjectProgressSnapshot]] = defaultdict(list)
    for snap in rows:
        by_date[snap.snapshot_date].append(snap)
    dates = sorted(by_date)
    planned_series: list[float | None] = []
    actual_series: list[float | None] = []
    for day in dates:
        snaps = by_date[day]
        planned_vals = [s.planned_bp / 100 for s in snaps if s.planned_bp is not None]
        actual_vals = [
            val / 100
            for s in snaps
            if (val := (s.approved_bp if s.approved_bp is not None else s.calculated_bp))
            is not None
        ]
        planned_series.append(
            round(sum(planned_vals) / len(planned_vals), 1) if planned_vals else None
        )
        actual_series.append(round(sum(actual_vals) / len(actual_vals), 1) if actual_vals else None)
    return {
        "type": "line",
        "title": "Portfolio average progress trend (%)",
        "help": help_text,
        "x_label": "Snapshot date",
        "y_label": "Progress %",
        "categories": [day.strftime("%d %b") for day in dates],
        "series": [
            {"name": "Planned %", "data": planned_series},
            {"name": "Actual %", "data": actual_series},
        ],
    }


def _automation_velocity_chart(
    entries: list[DailyEntry],
    start: date,
    end: date,
    *,
    project_id: int | None = None,
) -> dict[str, Any]:
    """Build a period chart of automated test execution and script creation/updates."""
    daily = (end - start).days < 31
    bucket_dates = _bucket_dates(start, end, daily=daily)
    bucket_index = {day: idx for idx, day in enumerate(bucket_dates)}
    executed_auto = [0] * len(bucket_dates)
    scripts_created = [0] * len(bucket_dates)
    scripts_updated = [0] * len(bucket_dates)
    for entry in entries:
        idx = bucket_index.get(_bucket_start(entry.work_date, daily=daily))
        if idx is None:
            continue
        for work in entry.works:
            if project_id is not None and work.project_id != project_id:
                continue
            for metric in work.metrics:
                if metric.execution_type == "automated":
                    executed_auto[idx] += metric.scripts_executed or metric.executed
                scripts_created[idx] += metric.scripts_created
                scripts_updated[idx] += metric.scripts_updated
    return {
        "type": "bar",
        "title": "Automation execution velocity",
        "help": (
            "Weekly counts of automated tests executed, scripts created and scripts updated in "
            "submitted, reviewed and locked entries. Automated execution uses scripts executed "
            "when logged; otherwise it uses the executed test count. Manual test runs are excluded."
        ),
        "x_label": "Date",
        "y_label": "Count",
        "categories": [_bucket_label(day, daily=daily) for day in bucket_dates],
        "series": [
            {"name": "Automated executed", "data": executed_auto},
            {"name": "Scripts created", "data": scripts_created},
            {"name": "Scripts updated", "data": scripts_updated},
        ],
    }

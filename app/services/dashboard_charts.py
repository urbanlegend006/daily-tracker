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


def automated_runs_for_metric(execution_type: str, executed: int, scripts_executed: int) -> int:
    """Count automated test runs consistently across dashboards and reports.

    Only automated rows contribute. Uses ``executed`` when logged; otherwise falls back to
    ``scripts_executed`` on that same row.
    """
    if execution_type != "automated":
        return 0
    return executed if executed > 0 else scripts_executed


def _progress_trend_chart(
    session: Session, project_ids: list[int], start: date, end: date
) -> dict[str, Any]:
    """Build a time-series chart of planned vs actual project progress (%) over snapshot dates.

    Carries forward each project's latest known snapshot on or before each date so projects
    that record snapshots on different days do not create artificial average swings.
    """
    help_text = (
        "Average planned vs. approved actual progress (%) across visible active projects "
        "on each snapshot date within the selected period (carrying forward each project's "
        "latest snapshot so staggered reporting dates do not skew the average)."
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
            ProjectProgressSnapshot.snapshot_date <= end,
        )
        .order_by(ProjectProgressSnapshot.snapshot_date.asc(), ProjectProgressSnapshot.id.asc())
    ).all()
    if not rows or not any(s.snapshot_date >= start for s in rows):
        return {
            "type": "line",
            "title": "Portfolio average progress trend (%)",
            "help": help_text,
            "x_label": "Snapshot date",
            "y_label": "Progress %",
            "categories": [],
            "series": [
                {"name": "Planned %", "data": []},
                {"name": "Actual %", "data": []},
            ],
        }
    latest_by_project: dict[int, ProjectProgressSnapshot] = {}
    in_range_by_date: dict[date, list[ProjectProgressSnapshot]] = defaultdict(list)
    for snap in rows:
        if snap.snapshot_date < start:
            latest_by_project[snap.project_id] = snap
        else:
            in_range_by_date[snap.snapshot_date].append(snap)
    dates = sorted(in_range_by_date)
    planned_series: list[float | None] = []
    actual_series: list[float | None] = []
    for day in dates:
        for snap in in_range_by_date[day]:
            latest_by_project[snap.project_id] = snap
        active_snaps = list(latest_by_project.values())
        planned_vals = [s.planned_bp / 100 for s in active_snaps if s.planned_bp is not None]
        actual_vals = [
            val / 100
            for s in active_snaps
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


def _automation_velocity_spec(
    start: date,
    end: date,
    *,
    daily: bool,
    executed_auto: list[int],
    scripts_created: list[int],
    scripts_updated: list[int],
) -> dict[str, Any]:
    bucket_dates = _bucket_dates(start, end, daily=daily)
    granularity = "Daily" if daily else "Weekly"
    return {
        "type": "bar",
        "title": "Automation execution velocity",
        "help": (
            f"{granularity} counts of automated tests executed, scripts created and scripts "
            "updated in submitted, reviewed and locked entries. Automated execution uses the "
            "executed test count when logged, otherwise scripts executed on that same automated "
            "row. Manual test executions are excluded."
        ),
        "x_label": "Date" if daily else "Week starting",
        "y_label": "Count",
        "categories": [_bucket_label(day, daily=daily) for day in bucket_dates],
        "series": [
            {"name": "Automated executed", "data": executed_auto},
            {"name": "Scripts created", "data": scripts_created},
            {"name": "Scripts updated", "data": scripts_updated},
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
                executed_auto[idx] += automated_runs_for_metric(
                    metric.execution_type,
                    metric.executed,
                    metric.scripts_executed,
                )
                scripts_created[idx] += metric.scripts_created
                scripts_updated[idx] += metric.scripts_updated
    return _automation_velocity_spec(
        start,
        end,
        daily=daily,
        executed_auto=executed_auto,
        scripts_created=scripts_created,
        scripts_updated=scripts_updated,
    )


def _automation_velocity_from_db(
    session: Session,
    conditions: list[Any],
    start: date,
    end: date,
    *,
    project_id: int | None = None,
) -> dict[str, Any]:
    """Aggregate automation velocity directly in SQL without loading entry graphs."""
    daily = (end - start).days < 31
    bucket_dates = _bucket_dates(start, end, daily=daily)
    bucket_index = {day: idx for idx, day in enumerate(bucket_dates)}
    executed_auto = [0] * len(bucket_dates)
    scripts_created = [0] * len(bucket_dates)
    scripts_updated = [0] * len(bucket_dates)
    statement = (
        select(
            DailyEntry.work_date,
            TestMetricEntry.execution_type,
            func.coalesce(func.sum(TestMetricEntry.executed), 0),
            func.coalesce(func.sum(TestMetricEntry.scripts_executed), 0),
            func.coalesce(func.sum(TestMetricEntry.scripts_created), 0),
            func.coalesce(func.sum(TestMetricEntry.scripts_updated), 0),
        )
        .select_from(DailyEntry)
        .join(ProjectWorkEntry, ProjectWorkEntry.daily_entry_id == DailyEntry.id)
        .join(TestMetricEntry, TestMetricEntry.work_entry_id == ProjectWorkEntry.id)
        .where(*conditions)
    )
    if project_id is not None:
        statement = statement.where(ProjectWorkEntry.project_id == project_id)
    rows = session.execute(
        statement.group_by(DailyEntry.work_date, TestMetricEntry.execution_type)
    ).all()
    for (
        work_date,
        execution_type,
        executed,
        scripts_executed,
        created,
        updated,
    ) in rows:
        idx = bucket_index[_bucket_start(work_date, daily=daily)]
        executed_auto[idx] += automated_runs_for_metric(
            execution_type, int(executed), int(scripts_executed)
        )
        scripts_created[idx] += int(created)
        scripts_updated[idx] += int(updated)
    return _automation_velocity_spec(
        start,
        end,
        daily=daily,
        executed_auto=executed_auto,
        scripts_created=scripts_created,
        scripts_updated=scripts_updated,
    )

"""Project Search and Progress view (spec §23): aggregated queries over a date range."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calculations.capacity import ratio_pct
from app.calculations.progress import effort_rag_status
from app.calculations.rates import (
    automation_savings_hours,
    defect_density_per_100,
    format_percent,
    metric_rates,
)
from app.domain.choices import TERMINAL, label
from app.models import (
    ActionItem,
    ActivityType,
    Blocker,
    DailyEntry,
    Dependency,
    Project,
    ProjectAssignment,
    ProjectHealthHistory,
    ProjectProgressSnapshot,
    ProjectWorkEntry,
    Risk,
    TestingCategory,
    TestMetricEntry,
    User,
)
from app.schemas.entries import COUNT_FIELDS
from app.services import app_settings
from app.services import health as health_service
from app.services.dashboard_charts import automated_runs_for_metric
from app.services.progress import latest_snapshot
from app.utils.timeutil import local_today

HEALTH_LEVEL = {"red": 1, "amber": 2, "green": 3}


def project_summaries(session: Session, projects: list[Project]) -> dict[int, dict[str, Any]]:
    """Batch latest progress snapshot and lead display name for project list views."""
    if not projects:
        return {}
    ids = [project.id for project in projects]
    lead_ids = {
        lead_id
        for project in projects
        for lead_id in (
            project.project_manager_id,
            project.engineering_lead_id,
            project.validation_lead_id,
        )
        if lead_id is not None
    }
    names = (
        {
            user.id: user.display_name
            for user in session.scalars(select(User).where(User.id.in_(lead_ids))).all()
        }
        if lead_ids
        else {}
    )
    latest: dict[int, ProjectProgressSnapshot] = {}
    for snapshot_row in session.scalars(
        select(ProjectProgressSnapshot)
        .where(ProjectProgressSnapshot.project_id.in_(ids))
        .order_by(
            ProjectProgressSnapshot.project_id,
            ProjectProgressSnapshot.snapshot_date.desc(),
            ProjectProgressSnapshot.id.desc(),
        )
    ).all():
        latest.setdefault(snapshot_row.project_id, snapshot_row)
    summaries: dict[int, dict[str, Any]] = {}
    for project in projects:
        snapshot = latest.get(project.id)
        lead_id = (
            project.project_manager_id or project.engineering_lead_id or project.validation_lead_id
        )
        summaries[project.id] = {
            "planned_bp": snapshot.planned_bp if snapshot else None,
            "calculated_bp": snapshot.calculated_bp if snapshot else None,
            "approved_bp": snapshot.approved_bp if snapshot else None,
            "lead_name": names.get(lead_id) if lead_id else None,
        }
    return summaries


def _week(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _hours(minutes: int | None) -> float:
    return round((minutes or 0) / 60, 2)


def _bp(value: int | None) -> float | None:
    return None if value is None else float(Decimal(value) / 100)


def project_effort_combo_chart(
    session: Session,
    project: Project,
    start: date | None = None,
    end: date | None = None,
    phase_id: int | None = None,
) -> dict[str, Any]:
    """Build Estimated vs. Actual cumulative effort line + daily user-effort bars."""
    today = local_today()
    range_start = start or project.start_date
    range_end = end or today
    cfg = app_settings.load(session)
    amber_pct = Decimal(str(cfg.health_effort_amber_overrun_pct))
    red_pct = Decimal(str(cfg.health_effort_red_overrun_pct))
    rep_statuses = app_settings.reportable_statuses(session)

    conditions = [
        ProjectWorkEntry.project_id == project.id,
        DailyEntry.status.in_(rep_statuses),
        DailyEntry.archived_at.is_(None),
        DailyEntry.work_date <= range_end,
    ]
    if phase_id:
        conditions.append(ProjectWorkEntry.phase_id == phase_id)

    rows = session.execute(
        select(DailyEntry.work_date, User.display_name, func.sum(ProjectWorkEntry.hours_min))
        .select_from(ProjectWorkEntry)
        .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
        .join(User, User.id == DailyEntry.user_id)
        .where(*conditions)
        .group_by(DailyEntry.work_date, User.display_name)
        .order_by(DailyEntry.work_date, User.display_name)
    ).all()

    by_day_total: dict[date, int] = defaultdict(int)
    by_day_users: dict[date, list[dict[str, Any]]] = defaultdict(list)
    prior_minutes = 0
    for work_date, display_name, minutes in rows:
        mins = int(minutes or 0)
        if work_date < range_start:
            prior_minutes += mins
        else:
            by_day_total[work_date] += mins
            by_day_users[work_date].append({"user": display_name, "hours": _hours(mins)})

    # Build a smooth date axis covering activity days plus evenly spaced timeline points.
    axis_start = (
        max(range_start, project.start_date) if range_start < project.start_date else range_start
    )
    span_days = (range_end - axis_start).days
    dates_set: set[date] = set(by_day_total)
    if span_days >= 0:
        step = 1 if span_days <= 90 else 7
        current = axis_start
        while current <= range_end:
            dates_set.add(current)
            current += timedelta(days=step)
        dates_set.add(range_end)
    dates = sorted(dates_set)

    total_days = max(1, (project.planned_end_date - project.start_date).days)
    planned_total_min = int(project.planned_effort_min or 0)
    has_estimate = planned_total_min > 0
    estimate_note: str | None = None
    if not has_estimate:
        estimate_note = (
            "Effort health is not evaluated yet because no effort estimate "
            "has been set for this project."
        )
    elif phase_id:
        estimate_note = (
            "Filtered to a single phase: daily bars and actual hours reflect the selected phase, "
            "while the estimated effort line reflects the full project schedule (calendar days)."
        )

    running_actual_min = prior_minutes
    daily_hours: list[float] = []
    daily_breakdown: list[list[dict[str, Any]]] = []
    estimated_cumulative: list[float | None] = []
    actual_cumulative: list[float] = []
    amber_threshold_line: list[float | None] = []
    red_threshold_line: list[float | None] = []
    rag_points: list[str] = []

    for day in dates:
        day_min = by_day_total.get(day, 0)
        running_actual_min += day_min
        daily_hours.append(_hours(day_min))
        daily_breakdown.append(by_day_users.get(day, []))
        actual_cumulative.append(_hours(running_actual_min))
        if has_estimate:
            elapsed = max(0, (day - project.start_date).days)
            fraction = min(Decimal(1), Decimal(elapsed) / Decimal(total_days))
            est_min = float(Decimal(planned_total_min) * fraction)
            est_h = round(est_min / 60, 2)
            estimated_cumulative.append(est_h)
            amber_threshold_line.append(
                round(est_h * float(Decimal(1) + amber_pct / Decimal(100)), 2)
            )
            red_threshold_line.append(round(est_h * float(Decimal(1) + red_pct / Decimal(100)), 2))
            rag_points.append(
                effort_rag_status(
                    running_actual_min,
                    est_min,
                    amber_overrun_pct=amber_pct,
                    red_overrun_pct=red_pct,
                )
            )
        else:
            estimated_cumulative.append(None)
            amber_threshold_line.append(None)
            red_threshold_line.append(None)
            rag_points.append("not_evaluated")

    series: list[dict[str, Any]] = [
        {"name": "Daily effort (all users)", "data": daily_hours},
        {"name": "Cumulative actual effort", "data": actual_cumulative},
    ]
    if has_estimate:
        series.append({"name": "Estimated effort", "data": estimated_cumulative})

    help_text = (
        f"Bars show daily hours logged on this project by all engineers (right axis). Lines show "
        "cumulative actual effort against the share of the project estimate expected by each date "
        f"(left axis). Effort status: Green up to +{amber_pct:g}%, "
        f"Amber above +{amber_pct:g}% up to +{red_pct:g}%, Red above +{red_pct:g}%."
    )
    if not has_estimate:
        help_text += (
            " No effort estimate is set on this project, so effort health is not evaluated."
        )

    return {
        "type": "effort_combo",
        "title": "Estimated vs. actual effort & daily burn",
        "help": help_text,
        "notice": estimate_note,
        "x_label": "Date",
        "y_label": "Cumulative hours",
        "y_right_label": "Daily hours",
        "has_estimate": has_estimate,
        "amber_threshold_pct": float(amber_pct),
        "red_threshold_pct": float(red_pct),
        "total_estimate_hours": _hours(planned_total_min),
        "categories": [day.isoformat() for day in dates],
        "daily_hours": daily_hours,
        "daily_breakdown": daily_breakdown,
        "estimated_cumulative": estimated_cumulative,
        "actual_cumulative": actual_cumulative,
        "amber_line": amber_threshold_line,
        "red_line": red_threshold_line,
        "rag": rag_points,
        "series": series,
    }


def project_report(
    session: Session,
    project: Project,
    start: date | None,
    end: date | None,
    phase_id: int | None = None,
) -> dict[str, Any]:
    today = local_today()
    start = start or project.start_date
    end = end or today
    work_conditions = [
        ProjectWorkEntry.project_id == project.id,
        DailyEntry.status.in_(app_settings.reportable_statuses(session)),
        DailyEntry.archived_at.is_(None),
        DailyEntry.work_date >= start,
        DailyEntry.work_date <= end,
    ]
    if phase_id:
        work_conditions.append(ProjectWorkEntry.phase_id == phase_id)

    def work_query(*columns: Any) -> Any:
        return (
            select(*columns)
            .select_from(ProjectWorkEntry)
            .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
            .where(*work_conditions)
        )

    total_effort = session.scalar(
        work_query(func.coalesce(func.sum(ProjectWorkEntry.hours_min), 0))
    )
    by_engineer = session.execute(
        work_query(User.display_name, func.sum(ProjectWorkEntry.hours_min))
        .join(User, User.id == DailyEntry.user_id)
        .group_by(User.display_name)
        .order_by(func.sum(ProjectWorkEntry.hours_min).desc())
    ).all()
    by_activity = session.execute(
        work_query(ActivityType.label, func.sum(ProjectWorkEntry.hours_min))
        .join(ActivityType, ActivityType.id == ProjectWorkEntry.activity_type_id)
        .group_by(ActivityType.label)
        .order_by(func.sum(ProjectWorkEntry.hours_min).desc())
    ).all()
    daily_effort = session.execute(
        work_query(DailyEntry.work_date, func.sum(ProjectWorkEntry.hours_min))
        .group_by(DailyEntry.work_date)
        .order_by(DailyEntry.work_date)
    ).all()
    weekly_effort: dict[date, int] = defaultdict(int)
    for day, minutes in daily_effort:
        weekly_effort[_week(day)] += int(minutes or 0)

    sums = [func.coalesce(func.sum(getattr(TestMetricEntry, name)), 0) for name in COUNT_FIELDS]
    category_rows = session.execute(
        work_query(TestingCategory.label, *sums)
        .join(TestMetricEntry, TestMetricEntry.work_entry_id == ProjectWorkEntry.id)
        .join(TestingCategory, TestingCategory.id == TestMetricEntry.testing_category_id)
        .group_by(TestingCategory.label, TestingCategory.sort_order)
        .order_by(TestingCategory.sort_order)
    ).all()
    categories = []
    totals = dict.fromkeys(COUNT_FIELDS, 0)
    for row in category_rows:
        counts = {name: int(value) for name, value in zip(COUNT_FIELDS, row[1:], strict=True)}
        for name in COUNT_FIELDS:
            totals[name] += counts[name]
        categories.append({"label": row[0], "counts": counts, "rates": metric_rates(counts)})
    total_rates = metric_rates(totals)

    trend_rows = session.execute(
        work_query(
            DailyEntry.work_date,
            TestMetricEntry.execution_type,
            func.sum(TestMetricEntry.designed),
            func.sum(TestMetricEntry.reviewed),
            func.sum(TestMetricEntry.automated),
            func.sum(TestMetricEntry.executed),
            func.sum(TestMetricEntry.passed),
            func.sum(TestMetricEntry.failed),
            func.sum(TestMetricEntry.defects_raised),
            func.sum(TestMetricEntry.defects_closed),
            func.sum(TestMetricEntry.scripts_executed),
        )
        .join(TestMetricEntry, TestMetricEntry.work_entry_id == ProjectWorkEntry.id)
        .group_by(DailyEntry.work_date, TestMetricEntry.execution_type)
        .order_by(DailyEntry.work_date)
    ).all()
    # [designed, reviewed, automated, executed, passed, failed,
    #  defects_raised, defects_closed, auto_exec, manual_exec, auto_runs]
    weekly_tests: dict[date, list[int]] = defaultdict(lambda: [0] * 11)
    for day, exec_type, *values in trend_rows:
        bucket = weekly_tests[_week(day)]
        for index, value in enumerate(values[:-1]):
            bucket[index] += int(value or 0)
        executed_count = int(values[3] or 0)
        scripts_count = int(values[8] or 0)
        if exec_type == "automated":
            bucket[8] += executed_count
        else:
            bucket[9] += executed_count
        bucket[10] += automated_runs_for_metric(exec_type, executed_count, scripts_count)
    raw_weeks = sorted(set(weekly_effort) | set(weekly_tests))
    weeks: list[date] = []
    if raw_weeks:
        cursor = raw_weeks[0]
        last_week = raw_weeks[-1]
        while cursor <= last_week:
            weeks.append(cursor)
            cursor += timedelta(days=7)
    cfg = app_settings.load(session)
    manual_min = int(cfg.manual_minutes_per_test_case)
    auto_min = int(cfg.automated_minutes_per_test_case)

    snapshots = list(
        session.scalars(
            select(ProjectProgressSnapshot)
            .where(
                ProjectProgressSnapshot.project_id == project.id,
                ProjectProgressSnapshot.snapshot_date >= start,
                ProjectProgressSnapshot.snapshot_date <= end,
            )
            .order_by(ProjectProgressSnapshot.snapshot_date, ProjectProgressSnapshot.id)
        ).all()
    )
    current = latest_snapshot(session, project.id, end)
    health_history = list(
        session.scalars(
            select(ProjectHealthHistory)
            .where(
                ProjectHealthHistory.project_id == project.id,
                ProjectHealthHistory.as_of_date >= start,
                ProjectHealthHistory.as_of_date <= end,
            )
            .order_by(ProjectHealthHistory.as_of_date, ProjectHealthHistory.id)
        ).all()
    )
    team = session.execute(
        select(ProjectAssignment, User.display_name)
        .join(User, User.id == ProjectAssignment.user_id)
        .where(ProjectAssignment.project_id == project.id, ProjectAssignment.is_active.is_(True))
        .order_by(User.display_name)
    ).all()
    risks = list(
        session.scalars(
            select(Risk)
            .where(Risk.project_id == project.id, Risk.archived_at.is_(None))
            .order_by(Risk.risk_score.desc())
        ).all()
    )
    blockers = list(
        session.scalars(
            select(Blocker)
            .where(Blocker.project_id == project.id, Blocker.archived_at.is_(None))
            .order_by(Blocker.identified_date.desc())
        ).all()
    )
    dependencies = list(
        session.scalars(
            select(Dependency)
            .where(Dependency.project_id == project.id, Dependency.archived_at.is_(None))
            .order_by(Dependency.required_by_date)
        ).all()
    )
    actions = list(
        session.scalars(
            select(ActionItem)
            .where(ActionItem.project_id == project.id, ActionItem.archived_at.is_(None))
            .order_by(ActionItem.due_date)
        ).all()
    )
    recent = session.execute(
        work_query(ProjectWorkEntry, DailyEntry, User.display_name)
        .join(User, User.id == DailyEntry.user_id)
        .order_by(DailyEntry.work_date.desc(), ProjectWorkEntry.id.desc())
        .limit(15)
    ).all()

    active_risks = [r for r in risks if r.status not in TERMINAL["risk"]]
    active_blockers = [b for b in blockers if b.status not in TERMINAL["blocker"]]
    pending_actions = [a for a in actions if a.status not in TERMINAL["action"]]
    risk_counts = _count(active_risks, "severity")
    action_counts = _count(actions, "status")
    week_labels = [week.isoformat() for week in weeks]

    effort_combo = project_effort_combo_chart(session, project, start, end, phase_id)
    charts = {
        "progress": {
            "type": "line",
            "title": "Planned versus actual progress",
            "help": (
                "Baseline planned progress % (dashed) vs. approved actual progress % (solid) "
                "from project snapshots across the selected date range."
            ),
            "x_label": "Snapshot date",
            "y_label": "Progress %",
            "y_max": 100,
            "categories": [s.snapshot_date.isoformat() for s in snapshots],
            "series": [
                {"name": "Planned", "data": [_bp(s.planned_bp) for s in snapshots]},
                {"name": "Actual (approved)", "data": [_bp(s.approved_bp) for s in snapshots]},
            ],
        },
        "effort": effort_combo,
        "execution": {
            "type": "stacked",
            "title": "Execution outcomes by category",
            "help": (
                "Passed, failed, blocked and skipped test counts grouped by testing category "
                "for submitted, reviewed and locked entries in the selected period."
            ),
            "x_label": "Testing category",
            "y_label": "Tests",
            "categories": [c["label"] for c in categories],
            "series": [
                {"name": label_, "data": [c["counts"][key] for c in categories]}
                for key, label_ in (
                    ("passed", "Passed"),
                    ("failed", "Failed"),
                    ("blocked", "Blocked"),
                    ("skipped", "Skipped"),
                )
            ],
        },
        "pass_trend": {
            "type": "line",
            "title": "Pass and failure trend",
            "help": (
                "Weekly pass rate (passed ÷ executed tests × 100) and failure rate "
                "(failed ÷ executed tests × 100) from submitted, reviewed and locked entries."
            ),
            "x_label": "Week starting",
            "y_label": "Rate %",
            "y_max": 100,
            "categories": week_labels,
            "volume": [weekly_tests[w][3] for w in weeks],
            "series": [
                {
                    "name": "Pass rate",
                    "data": [_rate(weekly_tests[w][4], weekly_tests[w][3]) for w in weeks],
                },
                {
                    "name": "Failure rate",
                    "data": [_rate(weekly_tests[w][5], weekly_tests[w][3]) for w in weeks],
                },
            ],
        },
        "defects": {
            "type": "line",
            "title": "Defect trend",
            "help": (
                "Weekly counts of defects raised and closed in submitted, reviewed and locked "
                "entries for this project."
            ),
            "x_label": "Week starting",
            "y_label": "Defects",
            "categories": week_labels,
            "series": [
                {"name": "Raised", "data": [weekly_tests[w][6] for w in weeks]},
                {"name": "Closed", "data": [weekly_tests[w][7] for w in weeks]},
            ],
        },
        "automation_savings": {
            "type": "line",
            "title": "Automation savings trend",
            "help": (
                f"Estimated gross manual-equivalent hours saved per week: automated runs × "
                f"({manual_min} min manual − {auto_min} min automated) ÷ 60. Rates are "
                "configurable in Admin Settings."
            ),
            "x_label": "Week starting",
            "y_label": "Hours saved",
            "categories": week_labels,
            "series": [
                {
                    "name": "Weekly hours saved",
                    "data": [
                        float(
                            automation_savings_hours(
                                weekly_tests[w][10],
                                manual_minutes_per_case=manual_min,
                                automated_minutes_per_case=auto_min,
                            )
                        )
                        for w in weeks
                    ],
                },
            ],
        },
        "test_dev_exec": {
            "type": "bar",
            "title": "Test authoring & automation pipeline",
            "help": (
                "Weekly counts of tests designed, reviewed and automated. Executed test counts "
                "appear separately in Test execution velocity and Execution outcomes by category."
            ),
            "x_label": "Week starting",
            "y_label": "Tests",
            "categories": week_labels,
            "series": [
                {"name": "Designed", "data": [weekly_tests[w][0] for w in weeks]},
                {"name": "Reviewed", "data": [weekly_tests[w][1] for w in weeks]},
                {"name": "Automated", "data": [weekly_tests[w][2] for w in weeks]},
            ],
        },
        "execution_velocity": {
            "type": "stacked",
            "title": "Test execution velocity",
            "help": (
                "Weekly executed tests split between manual and automated runs in submitted, "
                "reviewed and locked entries."
            ),
            "x_label": "Week starting",
            "y_label": "Executed tests",
            "categories": week_labels,
            "series": [
                {"name": "Automated", "data": [weekly_tests[w][8] for w in weeks]},
                {"name": "Manual", "data": [weekly_tests[w][9] for w in weeks]},
            ],
        },
        "defect_density": {
            "type": "bar",
            "title": "Defect density by category (per 100 tests)",
            "help": (
                "Defects raised ÷ executed tests × 100 per testing category in the selected "
                "period. Categories with zero executed tests are shown as not applicable (—)."
            ),
            "x_label": "Testing category",
            "y_label": "Defects / 100",
            "categories": [c["label"] for c in categories],
            "series": [
                {
                    "name": "Defects per 100 tests",
                    "data": [
                        float(dd)
                        if (
                            dd := defect_density_per_100(
                                c["counts"]["defects_raised"], c["counts"]["executed"]
                            )
                        )
                        is not None
                        else None
                        for c in categories
                    ],
                }
            ],
        },
        "allocation": {
            "type": "bar",
            "title": "Capacity allocation by engineer",
            "help": (
                "Total hours logged on this project per engineer over the selected period "
                "(submitted, reviewed, and locked entries)."
            ),
            "x_label": "Engineer",
            "y_label": "Hours",
            "categories": [name for name, _ in by_engineer],
            "series": [{"name": "Hours", "data": [_hours(m) for _, m in by_engineer]}],
        },
        "health": {
            "type": "line",
            "title": "Project-health history",
            "help": (
                "Project health on each assessment date: Green (3), Amber (2) or Red (1). "
                f"For effort, Green is up to +{effort_combo['amber_threshold_pct']:g}%, "
                f"Amber is above +{effort_combo['amber_threshold_pct']:g}% up to "
                f"+{effort_combo['red_threshold_pct']:g}%, and Red is above "
                f"+{effort_combo['red_threshold_pct']:g}% versus estimated effort to date. "
                "Schedule, blockers, risks and test failure rate also affect health."
            ),
            "notice": effort_combo["notice"],
            "x_label": "Assessment date",
            "y_label": "Health level",
            "y_max": 3,
            "categories": [h.as_of_date.isoformat() for h in health_history],
            "series": [
                {
                    "name": "Health level",
                    "data": [HEALTH_LEVEL.get(h.effective_health) for h in health_history],
                }
            ],
        },
        "risks": {
            **_pie("Risk distribution (active, by severity)", risk_counts, "severity"),
            "help": "Count of open/active (non-mitigated, non-closed) project risks by severity.",
        },
        "actions": {
            **_pie("Action-item status", action_counts, "action_status"),
            "help": "Count of all project action items grouped by their current status.",
        },
    }
    automation_progress = ratio_pct(totals["automated"], project.planned_automation_candidates)
    total_auto_runs = sum(weekly_tests[w][10] for w in weeks)
    auto_savings_h = automation_savings_hours(
        total_auto_runs, manual_minutes_per_case=manual_min, automated_minutes_per_case=auto_min
    )
    overall_defect_density = defect_density_per_100(totals["defects_raised"], totals["executed"])
    return {
        "start": start,
        "end": end,
        "total_effort_min": int(total_effort or 0),
        "by_engineer": by_engineer,
        "by_activity": by_activity,
        "categories": categories,
        "totals": totals,
        "total_rates": total_rates,
        "automation_progress": automation_progress,
        "automation_savings_hours": auto_savings_h,
        "automation_net_min_per_run": max(0, manual_min - auto_min),
        "total_auto_runs": total_auto_runs,
        "defect_density": overall_defect_density,
        "snapshots": snapshots,
        "current": current,
        "health_history": health_history,
        "latest_health_rules": (
            health_service.rules_of(health_history[-1]) if health_history else []
        ),
        "team": team,
        "risks": active_risks,
        "blockers": active_blockers,
        "dependencies": [d for d in dependencies if d.status not in TERMINAL["dependency"]],
        "pending_actions": pending_actions,
        "recent": recent,
        "charts": charts,
        "summaries": _summaries(
            snapshots,
            health_history,
            totals,
            total_rates,
            weekly_effort,
            by_engineer,
            risk_counts,
            action_counts,
            total_auto_runs=total_auto_runs,
        ),
    }


def _rate(numerator: int, denominator: int) -> float | None:
    value = ratio_pct(numerator, denominator)
    return None if value is None else float(round(value, 1))


def _count(items: list[Any], attribute: str) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for item in items:
        counts[getattr(item, attribute)] += 1
    return dict(counts)


def _pie(title: str, counts: dict[str, int], kind: str) -> dict[str, Any]:
    return {
        "type": "pie",
        "title": title,
        "data": [
            {"name": label(kind, key), "value": value} for key, value in sorted(counts.items())
        ],
    }


def _describe(counts: dict[str, int], kind: str, none: str) -> str:
    if not counts:
        return none
    return "; ".join(f"{label(kind, key)}: {value}" for key, value in sorted(counts.items())) + "."


def _summaries(
    snapshots: list[ProjectProgressSnapshot],
    health_history: list[ProjectHealthHistory],
    totals: dict[str, int],
    rates: dict[str, Decimal | None],
    weekly_effort: dict[date, int],
    by_engineer: Any,
    risk_counts: dict[str, int],
    action_counts: dict[str, int],
    *,
    total_auto_runs: int = 0,
) -> dict[str, str]:
    latest = snapshots[-1] if snapshots else None
    progress = (
        f"{len(snapshots)} snapshot(s). Latest ({latest.snapshot_date.isoformat()}): planned "
        f"{format_percent(_bp(latest.planned_bp))}, "
        f"actual {format_percent(_bp(latest.approved_bp))}."
        if latest
        else "No progress snapshots in this period."
    )
    return {
        "progress": progress,
        "effort": (
            f"{len(weekly_effort)} week(s) with recorded effort, totalling "
            f"{sum(weekly_effort.values()) / 60:g} hours."
            if weekly_effort
            else "No effort recorded in this period."
        ),
        "execution": (
            f"{totals['executed']} executed: {totals['passed']} passed, {totals['failed']} failed, "
            f"{totals['blocked']} blocked, {totals['skipped']} skipped."
            if totals["executed"]
            else "No tests executed in this period."
        ),
        "pass_trend": (
            f"Overall pass rate {format_percent(rates['pass_rate'])}, failure rate "
            f"{format_percent(rates['failure_rate'])}."
            if totals["executed"]
            else "No tests executed in this period."
        ),
        "defects": (
            f"{totals['defects_raised']} defects raised and {totals['defects_closed']} closed; "
            f"closure rate {format_percent(rates['defect_closure_rate'])}."
        ),
        "allocation": (
            "; ".join(f"{name}: {_hours(m):g} h" for name, m in by_engineer) + "."
            if by_engineer
            else "No effort recorded in this period."
        ),
        "health": (
            f"{len(health_history)} assessment(s); latest "
            f"{label('health', health_history[-1].effective_health)}."
            if health_history
            else "No health assessments in this period."
        ),
        "risks": _describe(risk_counts, "severity", "No active risks."),
        "actions": _describe(action_counts, "action_status", "No action items."),
        "automation_savings": (
            f"Estimated gross manual-equivalent hours saved across {total_auto_runs} automated "
            "run(s)."
            if total_auto_runs > 0
            else "No automated runs recorded in this period."
        ),
        "test_dev_exec": (
            f"{totals['designed']} designed, {totals['reviewed']} reviewed, "
            f"{totals['automated']} automated."
            if any(totals[k] for k in ("designed", "reviewed", "automated"))
            else "No test authoring or automation recorded in this period."
        ),
        "execution_velocity": (
            f"{totals['executed']} executed across {len(weekly_effort) or 1} active week(s)."
            if totals["executed"]
            else "No tests executed in this period."
        ),
        "defect_density": (
            f"{totals['defects_raised']} defects raised across {totals['executed']} executed tests."
            if totals["executed"]
            else "No tests executed in this period."
        ),
    }

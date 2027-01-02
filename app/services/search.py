"""Activity search (spec §22): parameterised SQLAlchemy queries only, no text/semantic search."""

from dataclasses import dataclass, fields
from datetime import date
from typing import Any

from sqlalchemy import Select, and_, exists, func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.domain.choices import TERMINAL
from app.domain.errors import DomainError
from app.models import (
    DailyEntry,
    FailureFollowUp,
    ProjectWorkEntry,
    TestMetricEntry,
    User,
)
from app.permissions.policy import Access
from app.utils.timeutil import utc_now

SORTS = {
    "date": DailyEntry.work_date,
    "engineer": User.display_name,
    "status": DailyEntry.status,
    "recorded": DailyEntry.calc_total_recorded_min,
    "project_hours": DailyEntry.calc_project_min,
}
PAGE_SIZES = (10, 25, 50, 100)


def _int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as error:
        raise DomainError("invalid_filter", "Filters must be valid numbers.") from error


def _date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as error:
        raise DomainError("invalid_filter", "Dates must use YYYY-MM-DD.") from error


def _flag(value: Any) -> bool | None:
    if value in (None, ""):
        return None
    return str(value).lower() in {"1", "true", "yes", "on"}


@dataclass
class ActivityFilters:
    work_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    user_id: int | None = None
    team_id: int | None = None
    job_function: str | None = None
    project_id: int | None = None
    phase_id: int | None = None
    activity_type_id: int | None = None
    entry_status: str | None = None
    work_status: str | None = None
    testing_category_id: int | None = None
    execution_type: str | None = None
    review_status: str | None = None
    has_risk: bool | None = None
    has_blocker: bool | None = None
    overdue_followup: bool | None = None
    q: str | None = None
    sort: str = "-date"
    page: int = 1
    page_size: int = 25

    @classmethod
    def from_params(cls, params: Any) -> "ActivityFilters":
        get = params.get
        filters = cls(
            work_date=_date(get("work_date")),
            start_date=_date(get("start_date")),
            end_date=_date(get("end_date")),
            user_id=_int(get("user_id")),
            team_id=_int(get("team_id")),
            job_function=(get("job_function") or None),
            project_id=_int(get("project_id")),
            phase_id=_int(get("phase_id")),
            activity_type_id=_int(get("activity_type_id")),
            entry_status=get("entry_status") or get("status") or None,
            work_status=get("work_status") or None,
            testing_category_id=_int(get("testing_category_id")),
            execution_type=get("execution_type") or None,
            review_status=get("review_status") or None,
            has_risk=_flag(get("has_risk")),
            has_blocker=_flag(get("has_blocker")),
            overdue_followup=_flag(get("overdue_followup")),
            q=(get("q") or "").strip() or None,
            sort=get("sort") or "-date",
            page=max(1, _int(get("page")) or 1),
            page_size=_int(get("page_size")) or 25,
        )
        if filters.page_size not in PAGE_SIZES:
            filters.page_size = 25
        if filters.sort.lstrip("-") not in SORTS:
            filters.sort = "-date"
        if filters.start_date and filters.end_date and filters.start_date > filters.end_date:
            raise DomainError(
                "reverse_date_range",
                "The start date must be on or before the end date.",
                field="start_date",
            )
        if filters.work_date and (filters.start_date or filters.end_date):
            raise DomainError(
                "exclusive_date_filter",
                "Choose either Exact date or a Start date / End date range, not both.",
                field="work_date",
            )
        return filters

    def as_params(self, **overrides: Any) -> dict[str, str]:
        values: dict[str, str] = {}
        for item in fields(self):
            value = overrides.get(item.name, getattr(self, item.name))
            if value is None or value == "":
                continue
            if isinstance(value, bool):
                value = "yes" if value else "no"
            values[item.name] = str(value)
        return values

    def work_conditions(self) -> list[Any]:
        conditions: list[Any] = []
        if self.project_id:
            conditions.append(ProjectWorkEntry.project_id == self.project_id)
        if self.phase_id:
            conditions.append(ProjectWorkEntry.phase_id == self.phase_id)
        if self.activity_type_id:
            conditions.append(ProjectWorkEntry.activity_type_id == self.activity_type_id)
        if self.work_status:
            conditions.append(ProjectWorkEntry.status == self.work_status)
        if self.has_risk is not None:
            conditions.append(ProjectWorkEntry.has_risk.is_(self.has_risk))
        if self.has_blocker is not None:
            conditions.append(ProjectWorkEntry.has_blocker.is_(self.has_blocker))
        metric_conditions = []
        if self.testing_category_id:
            metric_conditions.append(
                TestMetricEntry.testing_category_id == self.testing_category_id
            )
        if self.execution_type:
            metric_conditions.append(TestMetricEntry.execution_type == self.execution_type)
        if metric_conditions:
            conditions.append(
                exists().where(
                    TestMetricEntry.work_entry_id == ProjectWorkEntry.id, *metric_conditions
                )
            )
        return conditions

    def metric_conditions(self) -> list[Any]:
        conditions = []
        if self.testing_category_id:
            conditions.append(TestMetricEntry.testing_category_id == self.testing_category_id)
        if self.execution_type:
            conditions.append(TestMetricEntry.execution_type == self.execution_type)
        return conditions


def entry_conditions(filters: ActivityFilters, access: Access) -> list[Any]:
    conditions: list[Any] = [DailyEntry.archived_at.is_(None), access.entry_condition()]
    if filters.work_date:
        conditions.append(DailyEntry.work_date == filters.work_date)
    if filters.start_date:
        conditions.append(DailyEntry.work_date >= filters.start_date)
    if filters.end_date:
        conditions.append(DailyEntry.work_date <= filters.end_date)
    if filters.user_id:
        conditions.append(DailyEntry.user_id == filters.user_id)
    if filters.team_id:
        conditions.append(DailyEntry.team_id == filters.team_id)
    if filters.job_function:
        conditions.append(DailyEntry.job_function == filters.job_function)
    if filters.entry_status:
        conditions.append(DailyEntry.status == filters.entry_status)
    if filters.q:
        raw_q = filters.q.strip()
        pattern = f"%{raw_q}%"
        if len(raw_q) >= 3:
            phrase = '"' + raw_q.replace('"', '""') + '"'
            q_clauses: list[Any] = [
                text(
                    "daily_entries.id IN (SELECT rowid FROM daily_entry_fts "
                    "WHERE daily_entry_fts MATCH :q_entry_fts)"
                ).bindparams(q_entry_fts=phrase),
                text(
                    "daily_entries.id IN ("
                    "SELECT w.daily_entry_id FROM project_work_fts "
                    "JOIN project_work_entries w ON w.id = project_work_fts.rowid "
                    "WHERE project_work_fts MATCH :q_work_fts)"
                ).bindparams(q_work_fts=phrase),
            ]
        else:
            # Trigram FTS5 cannot match patterns shorter than three characters.
            q_clauses = [
                DailyEntry.entry_code.ilike(pattern),
                DailyEntry.general_notes.ilike(pattern),
                exists().where(
                    ProjectWorkEntry.daily_entry_id == DailyEntry.id,
                    or_(
                        ProjectWorkEntry.work_code.ilike(pattern),
                        ProjectWorkEntry.title.ilike(pattern),
                        ProjectWorkEntry.description.ilike(pattern),
                    ),
                ),
            ]
        normalized = raw_q.upper().lstrip("#")
        if normalized.startswith("DE-") and normalized[3:].isdigit():
            q_clauses.append(DailyEntry.id == int(normalized[3:]))
        elif normalized.startswith("WT-") and normalized[3:].isdigit():
            q_clauses.append(
                exists().where(
                    ProjectWorkEntry.daily_entry_id == DailyEntry.id,
                    ProjectWorkEntry.id == int(normalized[3:]),
                )
            )
        elif normalized.isdigit():
            numeric_id = int(normalized)
            q_clauses.append(DailyEntry.id == numeric_id)
            q_clauses.append(
                exists().where(
                    ProjectWorkEntry.daily_entry_id == DailyEntry.id,
                    ProjectWorkEntry.id == numeric_id,
                )
            )
        conditions.append(or_(*q_clauses))
    work_conditions = filters.work_conditions()
    if work_conditions:
        conditions.append(
            exists().where(ProjectWorkEntry.daily_entry_id == DailyEntry.id, *work_conditions)
        )
    followup_conditions = []
    if filters.review_status:
        followup_conditions.append(FailureFollowUp.review_status == filters.review_status)
    if filters.overdue_followup is not None:
        overdue = and_(
            FailureFollowUp.due_at < utc_now(),
            FailureFollowUp.review_status.not_in(TERMINAL["followup"]),
        )
        if filters.overdue_followup:
            followup_conditions.append(overdue)
        else:
            conditions.append(
                ~exists().where(
                    FailureFollowUp.daily_entry_id == DailyEntry.id,
                    FailureFollowUp.archived_at.is_(None),
                    overdue,
                )
            )
    if followup_conditions:
        conditions.append(
            exists().where(
                FailureFollowUp.daily_entry_id == DailyEntry.id,
                FailureFollowUp.archived_at.is_(None),
                *followup_conditions,
            )
        )
    return conditions


def entry_statement(filters: ActivityFilters, access: Access) -> Select[tuple[DailyEntry]]:
    return (
        select(DailyEntry)
        .join(User, User.id == DailyEntry.user_id)
        .where(*entry_conditions(filters, access))
    )


@dataclass
class Page:
    items: list[Any]
    total: int
    page: int
    page_size: int

    @property
    def pages(self) -> int:
        return max(1, -(-self.total // self.page_size))

    @property
    def has_previous(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.pages


def search_entries(session: Session, filters: ActivityFilters, access: Access) -> Page:
    statement = entry_statement(filters, access)
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    column = SORTS[filters.sort.lstrip("-")]
    order = column.desc() if filters.sort.startswith("-") else column.asc()
    results = (
        session.scalars(
            statement.options(
                selectinload(DailyEntry.user),
                selectinload(DailyEntry.team),
                selectinload(DailyEntry.works)
                .selectinload(ProjectWorkEntry.metrics)
                .selectinload(TestMetricEntry.testing_category),
                selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.project),
                selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.activity_type),
                selectinload(DailyEntry.works).selectinload(ProjectWorkEntry.phase),
            )
            .order_by(order, DailyEntry.id.desc())
            .limit(filters.page_size)
            .offset((filters.page - 1) * filters.page_size)
        )
        .unique()
        .all()
    )
    return Page(list(results), int(total), filters.page, filters.page_size)


def followups_by_entry(session: Session, entry_ids: list[int]) -> dict[int, list[FailureFollowUp]]:
    grouped: dict[int, list[FailureFollowUp]] = {entry_id: [] for entry_id in entry_ids}
    if not entry_ids:
        return grouped
    for followup in session.scalars(
        select(FailureFollowUp)
        .where(FailureFollowUp.daily_entry_id.in_(entry_ids), FailureFollowUp.archived_at.is_(None))
        .order_by(FailureFollowUp.id)
    ).all():
        if followup.daily_entry_id is not None:
            grouped[followup.daily_entry_id].append(followup)
    return grouped

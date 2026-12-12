"""Deterministic, template-based summaries built only from structured values (spec §25)."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

NUMBER_WORDS = (
    "no",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
)


def number_word(value: int, *, capitalize: bool = False) -> str:
    word = NUMBER_WORDS[value] if 0 <= value < len(NUMBER_WORDS) else str(value)
    return word[:1].upper() + word[1:] if capitalize else word


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    return singular if count == 1 else (plural_form or f"{singular}s")


def format_hours(minutes: int) -> str:
    hours = (Decimal(minutes) / Decimal(60)).quantize(Decimal("0.01"))
    return f"{hours.normalize():f}"


def format_long_date(value: date) -> str:
    return f"{value.day} {value.strftime('%B %Y')}"


@dataclass(frozen=True)
class DailySummaryInput:
    engineer: str
    work_date: date
    project_minutes: int
    project_count: int
    executed: int
    passed: int
    failed: int
    pending_lead_followups: int
    on_leave: bool = False


def daily_summary(data: DailySummaryInput) -> str:
    name = data.engineer.strip() or "The engineer"
    when = format_long_date(data.work_date)
    sentences: list[str] = []
    if data.project_minutes > 0:
        hours = format_hours(data.project_minutes)
        sentences.append(
            f"{name} recorded {hours} project {plural_hours(data.project_minutes)} across "
            f"{data.project_count} {plural(data.project_count, 'project')} on {when}."
        )
    elif data.on_leave:
        sentences.append(f"{name} was on leave on {when}.")
    else:
        sentences.append(f"{name} recorded no project hours on {when}.")

    if data.executed > 0:
        sentences.append(
            f"A total of {data.executed} {plural(data.executed, 'test was', 'tests were')} "
            f"executed: {data.passed} passed and {data.failed} failed."
        )
    else:
        sentences.append("No tests were executed.")

    if data.pending_lead_followups > 0:
        count = data.pending_lead_followups
        sentences.append(
            f"{number_word(count, capitalize=True)} failed-test "
            f"{plural(count, 'follow-up is', 'follow-ups are')} pending review."
        )
    return " ".join(sentences)


def plural_hours(minutes: int) -> str:
    return "hour" if minutes == 60 else "hours"


@dataclass(frozen=True)
class TeamSummaryInput:
    work_date: date
    expected: int
    submitted: int
    missing: int
    over_capacity_entries: int
    over_capacity_engineers: int
    utilization_pct: Decimal | None


def team_summary(data: TeamSummaryInput) -> str:
    when = format_long_date(data.work_date)
    if data.expected == 0:
        sentences = [f"No daily entries were expected for {when}."]
    else:
        sentences = [
            f"{data.submitted} of {data.expected} expected daily "
            f"{plural(data.expected, 'entry has', 'entries have')} been submitted for {when}."
        ]
    if data.missing:
        sentences.append(
            f"{number_word(data.missing, capitalize=True)} "
            f"{plural(data.missing, 'engineer has', 'engineers have')} not recorded an entry."
        )
    elif data.expected:
        sentences.append("No entries are missing.")
    if data.over_capacity_entries:
        sentences.append(
            f"{number_word(data.over_capacity_entries, capitalize=True)} "
            f"{plural(data.over_capacity_entries, 'entry is', 'entries are')} over capacity "
            f"across {number_word(data.over_capacity_engineers)} "
            f"{plural(data.over_capacity_engineers, 'engineer')}."
        )
    if data.utilization_pct is not None:
        from app.calculations.rates import format_percent

        sentences.append(f"Team capacity utilization is {format_percent(data.utilization_pct)}.")
    return " ".join(sentences)


@dataclass(frozen=True)
class ProjectSummaryInput:
    name: str
    health: str
    approved_pct: Decimal | None
    planned_pct: Decimal | None
    open_risks: int
    active_blockers: int
    overdue_actions: int


def project_summary(data: ProjectSummaryInput) -> str:
    from app.calculations.rates import format_percent
    from app.domain.choices import label

    sentences = [f"{data.name} health is {label('health', data.health)}."]
    if data.approved_pct is not None and data.planned_pct is not None:
        sentences.append(
            f"Progress is {format_percent(data.approved_pct)} against a plan of "
            f"{format_percent(data.planned_pct)}."
        )
    elif data.approved_pct is not None:
        sentences.append(f"Progress is {format_percent(data.approved_pct)}.")
    else:
        sentences.append("No progress snapshot has been recorded.")
    sentences.append(
        f"There {plural(data.open_risks, 'is', 'are')} {number_word(data.open_risks)} open "
        f"{plural(data.open_risks, 'risk')}, {number_word(data.active_blockers)} active "
        f"{plural(data.active_blockers, 'blocker')} and {number_word(data.overdue_actions)} "
        f"overdue {plural(data.overdue_actions, 'action')}."
    )
    return " ".join(sentences)

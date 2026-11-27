"""Failed-test follow-ups (spec §14)."""

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.errors import DomainError, check_version
from app.models import DailyEntry, FailureFollowUp, ProjectWorkEntry, TestMetricEntry, User
from app.schemas.raid import FollowUpInput
from app.services import app_settings
from app.services.audit import capture, record
from app.utils.timeutil import local_to_utc, utc_now

FIELDS = (
    "failure_summary",
    "affected_tests",
    "failure_category",
    "root_cause_status",
    "review_status",
    "review_owner_id",
    "action_owner_id",
    "target_review_date",
    "target_review_time",
    "due_at",
    "priority",
    "resolution",
    "reference_link",
)
CLOSED_STATUSES = frozenset({"resolved", "closed"})


def save_followup(
    session: Session,
    request: Request | None,
    actor: User,
    data: FollowUpInput,
    *,
    followup: FailureFollowUp | None = None,
) -> FailureFollowUp:
    work = session.get(ProjectWorkEntry, data.work_entry_id)
    if work is None:
        raise DomainError(
            "work_not_found", "The project-work entry no longer exists.", status_code=404
        )
    entry = session.get(DailyEntry, work.daily_entry_id)
    assert entry is not None
    metric: TestMetricEntry | None = None
    if data.metric_id is not None:
        metric = session.get(TestMetricEntry, data.metric_id)
        if metric is None or metric.work_entry_id != work.id:
            raise DomainError(
                "metric_mismatch", "The metric group does not match the work.", field="metric_id"
            )
        if data.affected_tests > metric.failed:
            raise DomainError(
                "affected_exceeds_failed",
                f"Affected tests cannot exceed the {metric.failed} failed tests in the metric "
                "group.",
                field="affected_tests",
            )
    for user_id, field_name in (
        (data.review_owner_id, "review_owner_id"),
        (data.action_owner_id, "action_owner_id"),
    ):
        if user_id is None:
            continue
        user = session.get(User, user_id)
        if user is None or not user.is_active:
            raise DomainError("user_inactive", "Choose an active owner.", field=field_name)
    settings = app_settings.load(session)
    review_time = data.target_review_time or settings.end_of_day
    before = capture(followup, FIELDS) if followup else None
    if followup is None:
        followup = FailureFollowUp(
            project_id=work.project_id,
            daily_entry_id=entry.id,
            work_entry_id=work.id,
            created_by_id=actor.id,
            version=1,
        )
        session.add(followup)
    else:
        check_version(followup.version, data.version)
        followup.version += 1
    followup.metric_id = metric.id if metric else None
    followup.failure_summary = data.failure_summary
    followup.affected_tests = data.affected_tests
    followup.failure_category = data.failure_category
    followup.root_cause_status = data.root_cause_status
    followup.review_status = data.review_status
    followup.review_owner_id = data.review_owner_id
    followup.action_owner_id = data.action_owner_id
    followup.target_review_date = data.target_review_date
    followup.target_review_time = review_time
    followup.due_at = local_to_utc(data.target_review_date, review_time)
    followup.priority = data.priority
    followup.resolution = data.resolution
    followup.reference_link = data.reference_link
    followup.comments = data.comments
    if data.review_status in CLOSED_STATUSES and followup.completed_at is None:
        followup.completed_at = utc_now()
    elif data.review_status not in CLOSED_STATUSES:
        followup.completed_at = None
    session.flush()
    record(
        session,
        request,
        actor=actor,
        entity_type="failure_followup",
        entity_id=followup.id,
        action="update" if before else "create",
        previous_values=before,
        new_values=capture(followup, FIELDS),
    )
    return followup


def followups_for_entry(session: Session, entry_id: int) -> list[FailureFollowUp]:
    return list(
        session.scalars(
            select(FailureFollowUp)
            .where(
                FailureFollowUp.daily_entry_id == entry_id, FailureFollowUp.archived_at.is_(None)
            )
            .order_by(FailureFollowUp.id)
        ).all()
    )

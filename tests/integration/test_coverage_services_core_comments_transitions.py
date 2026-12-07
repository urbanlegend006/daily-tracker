from datetime import date
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import AuditEvent, DailyEntry, User
from app.permissions.policy import Access
from app.services import comments_history as comments
from app.services import entry_transitions as transitions
from app.utils.timeutil import utc_now
from tests.conftest import Env


def _user(session, username: str) -> User:
    user = session.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


def test_comments_validate_create_reply_and_group(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "john")
        other = _user(session, "validation-lead")
        entry = session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == actor.id, DailyEntry.work_date == date(2026, 11, 16)
            )
        )
        assert entry is not None

        with pytest.raises(DomainError) as error:
            comments.add_comment(session, None, actor, "not_an_entity", 1, "Hello")
        assert error.value.code == "invalid_entity"

        with pytest.raises(DomainError) as error:
            comments.add_comment(session, None, actor, "daily_entry", entry.id, "  ")
        assert error.value.code == "comment_required"

        with pytest.raises(DomainError) as error:
            comments.add_comment(session, None, actor, "daily_entry", entry.id, "x" * 4001)
        assert error.value.code == "comment_too_long"

        with pytest.raises(DomainError) as error:
            comments.add_comment(
                session, None, actor, "daily_entry", entry.id, "Reply", parent_id=999999
            )
        assert error.value.code == "invalid_parent"

        parent = comments.add_comment(session, None, actor, "daily_entry", entry.id, "Parent")
        session.flush()
        with pytest.raises(DomainError) as error:
            comments.add_comment(
                session, None, actor, "project", entry.id, "Wrong entity", parent_id=parent.id
            )
        assert error.value.code == "invalid_parent"

        reply = comments.add_comment(
            session,
            None,
            other,
            "daily_entry",
            entry.id,
            "Reply",
            parent_id=parent.id,
        )
        session.flush()
        with pytest.raises(DomainError) as error:
            comments.add_comment(
                session, None, actor, "daily_entry", entry.id, "Nested", parent_id=reply.id
            )
        assert error.value.code == "invalid_parent"

        session.commit()
        listed = comments.list_comments(session, "daily_entry", entry.id)
        assert [comment.id for comment in listed] == [parent.id]
        assert listed[0].replies[0].id == reply.id

        grouped = comments.list_comments_bulk(session, "daily_entry", [entry.id, entry.id + 1])
        assert grouped[entry.id][0].id == parent.id
        assert grouped[entry.id + 1] == []
        assert comments.list_comments_bulk(session, "daily_entry", []) == {}

        humanized = comments.humanize_key("works.workstream")
        assert humanized.startswith("Works") and humanized.endswith("Workstream")
        assert comments.humanize_key("") == ""
        assert comments.humanize_entity("daily_entry") == "Daily entry"
        assert comments.humanize_entity("custom_entity") == "Custom entity"
        assert comments.humanize_action("create") == "Created"
        assert comments.humanize_action("custom_action") == "Custom action"


def test_history_handles_changed_field_shapes_and_extra_targets(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "john")
        now = utc_now()
        events = [
            AuditEvent(
                occurred_at=now,
                actor_name="Tester",
                entity_type="coverage_entity",
                entity_id=1,
                action="update",
                changed_fields={"fields": ["name", "status"]},
                previous_values={"name": "Old", "status": "open"},
                new_values={"name": "New", "status": "closed"},
                correlation_id=str(uuid4()),
            ),
            AuditEvent(
                occurred_at=now,
                actor_name=None,
                entity_type="coverage_entity",
                entity_id=2,
                action="custom_action",
                changed_fields=["name"],
                previous_values={"name": "Old"},
                new_values={"name": "New"},
                correlation_id=str(uuid4()),
            ),
            AuditEvent(
                occurred_at=now,
                actor_name="Tester",
                entity_type="extra_entity",
                entity_id=3,
                action="update",
                changed_fields=None,
                previous_values={"a": 1, "same": 2},
                new_values={"a": 2, "same": 2},
                correlation_id=str(uuid4()),
            ),
        ]
        session.add_all(events)
        session.commit()

        history = comments.list_history(session, "coverage_entity", 1)
        assert history[0]["changes"] == [
            {"field": "Name", "old": "Old", "new": "New"},
            {"field": "Status", "old": "Open", "new": "Closed"},
        ]
        assert actor.id is not None

        history = comments.list_history(session, "coverage_entity", 2)
        assert history[0]["changes"] == [{"field": "Name", "old": "Old", "new": "New"}]
        assert history[0]["actor_name"] == "System"

        history = comments.list_history(
            session, "coverage_entity", 1, extra_targets=[("extra_entity", 3)]
        )
        assert {item["entity_type"] for item in history} == {"Coverage entity", "Extra entity"}
        extra = next(item for item in history if item["entity_type"] == "Extra entity")
        assert extra["changes"] == [
            {"field": "A", "old": 1, "new": 2},
            {"field": "Same", "old": 2, "new": 2},
        ]


def test_entry_transition_permissions_and_lifecycle(env: Env) -> None:
    with env.sessions() as session:
        john = _user(session, "john")
        lead = _user(session, "validation-lead")
        entry = session.scalar(
            select(DailyEntry).where(
                DailyEntry.user_id == john.id, DailyEntry.work_date == date(2026, 11, 16)
            )
        )
        assert entry is not None
        all_scopes = {
            "entry.review": "all",
            "entry.lock": "all",
            "entry.unlock": "all",
        }
        access = Access(actor=lead, session=session, scopes=all_scopes)

        with pytest.raises(DomainError) as error:
            transitions.transition_entry(session, None, access, entry, action="bogus")
        assert error.value.code == "invalid_transition"

        self_access = Access(actor=john, session=session, scopes=all_scopes)
        with pytest.raises(DomainError) as error:
            transitions.transition_entry(
                session, None, self_access, entry, action="review", reason="Self review"
            )
        assert error.value.code == "self_review_forbidden"

        with pytest.raises(HTTPException) as error:
            transitions.transition_entry(
                session,
                None,
                Access(actor=lead, session=session, scopes={}),
                entry,
                action="review",
            )
        assert error.value.status_code == 403

        with pytest.raises(DomainError) as error:
            transitions.transition_entry(
                session,
                None,
                Access(actor=lead, session=session, scopes={"entry.review": "own"}),
                entry,
                action="review",
            )
        assert error.value.code == "entry_out_of_scope"

        entry.status = "draft"
        with pytest.raises(DomainError) as error:
            transitions.transition_entry(session, None, access, entry, action="review")
        assert error.value.code == "invalid_transition"
        entry.status = "submitted"

        with pytest.raises(DomainError) as error:
            transitions.transition_entry(
                session, None, access, entry, action="return", reason="short"
            )
        assert error.value.code == "return_comment_required"

        work = entry.works[0]
        work.assignment_warning = True
        work.assignment_confirmed_by_id = None
        session.flush()
        with pytest.raises(DomainError) as error:
            transitions.transition_entry(
                session,
                None,
                access,
                entry,
                action="review",
                reason="Reviewed with assignment",
            )
        assert error.value.code == "assignment_confirmation_required"
        assert work.id in error.value.extra["work_ids"]

        transitions.transition_entry(
            session,
            None,
            access,
            entry,
            action="review",
            reason="Reviewed with assignment",
            confirmed_work_ids={work.id},
        )
        session.commit()
        assert entry.status == "reviewed"
        assert work.assignment_confirmed_by_id == lead.id

        actions = transitions.allowed_actions(access, entry)
        assert "lock" in actions and "comment" in actions and "unlock" in actions

        transitions.transition_entry(session, None, access, entry, action="lock")
        session.commit()
        assert entry.status == "locked"

        transitions.transition_entry(
            session,
            None,
            access,
            entry,
            action="unlock",
            reason="Please update the evidence",
        )
        session.commit()
        assert entry.status == "returned"
        assert entry.review_comments == "Please update the evidence"

        entry.status = "submitted"
        session.flush()
        transitions.transition_entry(
            session,
            None,
            access,
            entry,
            action="comment",
            reason="A review comment",
        )
        session.commit()
        assert entry.status == "submitted"
        assert any(comment.action == "comment" for comment in entry.comments)

        draft_access = Access(actor=lead, session=session, scopes={"entry.review": "all"})
        entry.status = "draft"
        assert transitions.allowed_actions(draft_access, entry) == []

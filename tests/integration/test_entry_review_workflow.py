import re
import shutil
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import audit_store
from app.audit_store import AuditEvent, AuditStore
from app.database import build_engine, get_session
from app.main import app
from app.models import DailyEntry, ProjectWorkEntry, User
from tests.conftest import TEST_PASSWORD

TestSession = sessionmaker[Session]


@pytest.fixture
def review_client(template_db: Path, tmp_path: Path) -> Iterator[tuple[TestClient, TestSession]]:
    path = tmp_path / "review.db"
    shutil.copy(template_db, path)
    test_engine = build_engine(f"sqlite:///{path.as_posix()}")
    test_sessions = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)
    store = AuditStore(path)
    previous_store = audit_store.set_store(store)

    def override_session() -> Iterator[Session]:
        with test_sessions() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    try:
        with TestClient(app, client=("127.0.0.1", 12345)) as client:
            yield client, test_sessions
    finally:
        app.dependency_overrides.pop(get_session, None)
        audit_store.set_store(previous_store)
        store.dispose()
        test_engine.dispose()


def _sign_in(client: TestClient, sessions: TestSession, name: str) -> int:
    with sessions() as session:
        user = session.scalar(select(User).where(User.display_name == name))
        assert user is not None and user.email
        email, user_id = user.email, user.id
    page = client.get("/login")
    csrf_token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    response = client.post(
        "/login",
        data={"email": email, "password": TEST_PASSWORD, "csrf_token": csrf_token},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    return user_id


def _entry_id(sessions: TestSession, username: str = "john") -> int:
    with sessions() as session:
        entry_id = session.scalar(
            select(DailyEntry.id)
            .join(User, User.id == DailyEntry.user_id)
            .where(User.username == username, DailyEntry.work_date == date(2026, 11, 16))
        )
    assert entry_id is not None
    return entry_id


def _transition(
    client: TestClient,
    entry_id: int,
    action: str,
    *,
    reason: str = "",
    confirmed_work_ids: list[int] | None = None,
):
    detail = client.get(f"/entries/{entry_id}")
    token = re.search(r'name="csrf_token" value="([^"]+)"', detail.text).group(1)
    data: dict[str, str | list[str]] = {"csrf_token": token, "action": action}
    if reason:
        data["reason"] = reason
    if confirmed_work_ids:
        data["confirmed_work_ids"] = [str(work_id) for work_id in confirmed_work_ids]
    return client.post(
        f"/entries/{entry_id}/transition",
        data=data,
        follow_redirects=False,
    )


def test_lead_can_review_then_lock_entry(review_client: tuple[TestClient, TestSession]) -> None:
    client, sessions = review_client
    _sign_in(client, sessions, "Validation Lead")
    entry_id = _entry_id(sessions)

    assert _transition(client, entry_id, "review").status_code == 303
    assert _transition(client, entry_id, "lock").status_code == 303

    with sessions() as session:
        entry = session.get(DailyEntry, entry_id)
    with sessions() as audit:
        actions = set(
            audit.scalars(
                select(AuditEvent.action).where(
                    AuditEvent.entity_type == "daily_entry",
                    AuditEvent.entity_id == entry_id,
                )
            ).all()
        )
    assert entry is not None and entry.status == "locked"
    assert {"status_transition", "review", "lock"}.issubset(actions)


def test_review_requires_confirmation_of_unassigned_work(
    review_client: tuple[TestClient, TestSession],
) -> None:
    client, sessions = review_client
    entry_id = _entry_id(sessions)
    with sessions() as session:
        work_id = session.scalar(
            select(ProjectWorkEntry.id)
            .where(ProjectWorkEntry.daily_entry_id == entry_id)
            .order_by(ProjectWorkEntry.id)
        )
        work = session.get(ProjectWorkEntry, work_id)
        assert work is not None
        work.assignment_warning = True
        session.commit()

    lead_id = _sign_in(client, sessions, "Validation Lead")
    assert _transition(client, entry_id, "review").status_code == 422
    assert (
        _transition(
            client,
            entry_id,
            "review",
            confirmed_work_ids=[work_id],
        ).status_code
        == 303
    )

    with sessions() as session:
        work = session.get(ProjectWorkEntry, work_id)
        assert work is not None and work.assignment_confirmed_by_id == lead_id


def test_owner_cannot_review_own_entry(review_client: tuple[TestClient, TestSession]) -> None:
    client, sessions = review_client
    _sign_in(client, sessions, "John")
    entry_id = _entry_id(sessions)

    response = _transition(client, entry_id, "review")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "self_review_forbidden"


def test_return_requires_a_meaningful_comment(
    review_client: tuple[TestClient, TestSession],
) -> None:
    client, sessions = review_client
    _sign_in(client, sessions, "Validation Lead")
    entry_id = _entry_id(sessions)

    assert _transition(client, entry_id, "return", reason="short").status_code == 422
    assert (
        _transition(
            client, entry_id, "return", reason="Please clarify the reported work."
        ).status_code
        == 303
    )
    with sessions() as session:
        entry = session.get(DailyEntry, entry_id)
        assert entry is not None
        assert entry.status == "returned"
        assert entry.review_comments == "Please clarify the reported work."

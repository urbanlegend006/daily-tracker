import re
import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app import audit_store
from app.audit_store import AuditStore
from app.auth import passwords
from app.cli import initialize_database
from app.database import build_engine, get_session
from app.main import app
from app.models import FormSubmissionToken, User
from app.services.seed import seed_defaults, seed_samples

# Shared by every sample user in tests. Not a real credential.
TEST_PASSWORD = "Sample-Test-Password-1"
CREATE_FORMS = {"/entries": "entry", "/projects/onboard": "project", "/followups": "followup"}
RAID_CREATE = re.compile(r"^/raid/(risks|blockers|dependencies|actions)$")

# Cheap Argon2 parameters keep the suite fast; production uses the library defaults.
passwords.configure(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


def _seeded_template(path: Path, *, include_acceptance: bool) -> Path:
    initialize_database(path)
    engine = build_engine(f"sqlite:///{path.as_posix()}")
    with sessionmaker(bind=engine)() as session:
        seed_defaults(session)
        seed_samples(
            session,
            password_hash=passwords.hash_password(TEST_PASSWORD),
            include_acceptance=include_acceptance,
        )
        session.commit()
    engine.dispose()
    return path


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A database created by the real Alembic migrations and seeded once per test session."""
    return _seeded_template(
        tmp_path_factory.mktemp("template") / "template.db", include_acceptance=True
    )


@pytest.fixture(scope="session")
def clean_template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Migrated database with defaults and sample users but without the acceptance scenario."""
    return _seeded_template(tmp_path_factory.mktemp("clean") / "clean.db", include_acceptance=False)


@dataclass
class Env:
    client: TestClient
    sessions: sessionmaker[Session]
    engine: Engine
    path: Path
    audit: AuditStore
    user_id_signed_in: int | None = field(default=None)

    def session(self) -> Session:
        return self.sessions()

    def user_id(self, username: str) -> int:
        with self.sessions() as session:
            user_id = session.scalar(select(User.id).where(User.username == username))
        assert user_id is not None
        return user_id

    def sign_in(self, identifier: str, password: str = TEST_PASSWORD) -> Any:
        token = csrf(self.client.get("/login").text)
        return self.client.post(
            "/login",
            data={"email": identifier, "password": password, "csrf_token": token},
            follow_redirects=False,
        )

    def login(self, username: str, password: str = TEST_PASSWORD) -> int:
        """Sign in as an existing user by username (looks up their sign-in email)."""
        with self.sessions() as session:
            user = session.scalar(select(User).where(User.username == username))
            assert user is not None
            identifier, user_id = user.email or user.username, user.id
        response = self.sign_in(identifier, password)
        assert response.status_code == 303, response.text
        self.user_id_signed_in = user_id
        return user_id

    def logout(self) -> None:
        self.client.post("/logout", data={"csrf_token": self.token()}, follow_redirects=False)
        self.user_id_signed_in = None

    def token(self, path: str = "/") -> str:
        return csrf(self.client.get(path).text)

    def form_token(self, path: str) -> str | None:
        """Issue the one-time token a create form would carry, for direct POSTs in tests."""
        purpose = CREATE_FORMS.get(path)
        if purpose is None and (match := RAID_CREATE.match(path)):
            purpose = f"raid-{match.group(1)}"
        if purpose is None or self.user_id_signed_in is None:
            return None
        token = f"test-{uuid4().hex}"
        with self.sessions() as session:
            session.add(
                FormSubmissionToken(token=token, user_id=self.user_id_signed_in, purpose=purpose)
            )
            session.commit()
        return token

    def post(self, path: str, data: dict[str, Any], **kwargs: Any) -> Any:
        payload = {"csrf_token": self.token(), **data}
        if "form_token" not in payload and (token := self.form_token(path)):
            payload["form_token"] = token
        return self.client.post(path, data=payload, follow_redirects=False, **kwargs)


def csrf(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html) or re.search(
        r'name="csrf-token" content="([^"]+)"', html
    )
    assert match, "CSRF token not found"
    return match.group(1)


@pytest.fixture(autouse=True)
def audit(tmp_path: Path) -> Iterator[AuditStore]:
    """Keep request logging for tests without a database away from the configured data.db."""
    store = AuditStore(tmp_path / "unused-audit.db")
    previous = audit_store.set_store(store)
    try:
        yield store
    finally:
        audit_store.set_store(previous)
        store.dispose()


def _make_env(source: Path, tmp_path: Path) -> Iterator[Env]:
    path = tmp_path / "test.db"
    shutil.copy(source, path)
    engine = build_engine(f"sqlite:///{path.as_posix()}")
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    store = AuditStore(path)
    previous_store = audit_store.set_store(store)

    def override() -> Iterator[Session]:
        with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            yield Env(client, sessions, engine, path, store)
    finally:
        app.dependency_overrides.pop(get_session, None)
        audit_store.set_store(previous_store)
        store.dispose()
        engine.dispose()


@pytest.fixture
def env(template_db: Path, tmp_path: Path, audit: AuditStore) -> Iterator[Env]:
    yield from _make_env(template_db, tmp_path)


@pytest.fixture
def clean_env(clean_template_db: Path, tmp_path: Path, audit: AuditStore) -> Iterator[Env]:
    yield from _make_env(clean_template_db, tmp_path)

import re
from types import SimpleNamespace

from sqlalchemy import select

from app.domain.errors import FieldError
from app.models import ProjectWorkEntry, User
from app.routes.common import flash_warnings
from app.services.demo_seed import _backfill_work_phases
from tests.conftest import Env


def test_flash_warnings_deduplicates_and_caps_at_five() -> None:
    request = SimpleNamespace(session={})
    flash_warnings(
        request,
        [
            FieldError("same", "Repeated warning", "a"),
            FieldError("same", "Repeated warning", "b"),
            *(FieldError("unique", f"Warning {index}", str(index)) for index in range(7)),
        ],
    )
    messages = [item["message"] for item in request.session["flash"]]
    assert len(messages) == 5
    assert messages.count("Repeated warning") == 1


def test_project_forms_reject_blank_code(env: Env) -> None:
    env.login("admin1")
    with env.sessions() as session:
        p1_id = session.execute(select(ProjectWorkEntry.project_id).limit(1)).scalar_one()

    created = env.post("/projects/onboard", {"code": "", "name": "Missing code"})
    assert created.status_code == 422
    assert "Project code is required." in created.text

    rejected = env.post(
        f"/projects/{p1_id}/edit", {"code": "", "name": "Missing code", "version": "1"}
    )
    assert rejected.status_code == 422
    assert "Project code is required." in rejected.text


def test_progress_keeps_selected_project_with_mismatched_filters(env: Env) -> None:
    with env.sessions() as session:
        p1_id = session.execute(select(ProjectWorkEntry.project_id).limit(1)).scalar_one()
    env.login("manager")
    page = env.client.get(
        "/projects/progress",
        params={"project_id": str(p1_id), "health": "red", "status": "archived"},
    )
    assert page.status_code == 200
    assert f'<option value="{p1_id}" selected>' in page.text
    assert "remains visible because it is selected" in page.text


def test_admin_user_edit_page_loads(env: Env) -> None:
    with env.sessions() as session:
        john_id = session.scalar(select(User.id).where(User.username == "john"))
    env.login("admin1")
    page = env.client.get(f"/admin/users/{john_id}")
    assert page.status_code == 200
    assert "Profile" in page.text


def test_backfill_work_phases_sets_missing_phase(env: Env) -> None:
    with env.sessions() as session:
        work = session.scalars(
            select(ProjectWorkEntry).where(ProjectWorkEntry.phase_id.is_not(None)).limit(1)
        ).one()
        original = work.phase_id
        work.phase_id = None
        session.commit()
        _backfill_work_phases(session)
        session.commit()
        session.refresh(work)
        assert work.phase_id is not None
        assert re.fullmatch(r"\d+", str(work.phase_id))
        assert original is not None

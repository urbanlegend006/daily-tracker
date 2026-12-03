import csv
import io

from sqlalchemy import select

from app.models import Project, Role
from tests.conftest import Env


def _project(env: Env, code: str) -> int:
    with env.sessions() as session:
        found = session.scalar(select(Project.id).where(Project.code == code))
    assert found is not None
    return int(found)


def _csv_header(env: Env, dataset: str) -> list[str]:
    response = env.client.get(f"/reports/export/{dataset}.csv")
    assert response.status_code == 200
    return next(csv.reader(io.StringIO(response.text.lstrip("\ufeff"))))


def test_stale_onboarding_metadata_and_raid_copy_are_gone(env: Env) -> None:
    project_id = _project(env, "P1")
    env.login("manager")
    detail = env.client.get(f"/projects/{project_id}")
    for stale in (
        "Business unit",
        "Customer",
        "Project manager",
        "Validation lead",
        "Current phase",
        "Planned effort",
        "Planned capacity",
        "Planned team size",
        "Planned test cases",
        "Baseline completion",
        "Initial scope",
        "Success criteria",
        "Milestones",
    ):
        assert stale not in detail.text, stale
    assert "Automation lead" in detail.text

    search = env.client.get("/search/activity")
    assert "RAID" not in search.text
    followup = env.client.get("/followups/new")
    assert "RAID" not in followup.text
    assert "Review status" in followup.text


def test_obsolete_settings_and_legacy_csv_columns_are_removed(env: Env) -> None:
    env.login("admin1")
    settings = env.client.get("/admin/settings")
    assert "followup_end_of_day" not in settings.text
    assert "override_max_review_days" not in settings.text

    daily = _csv_header(env, "daily-activity")
    assert "team" not in daily
    progress = _csv_header(env, "project-progress")
    assert "milestone_progress_pct" not in progress
    followups = _csv_header(env, "failure-follow-ups")
    assert "target_review_time_local" not in followups


def test_admin_roles_read_only_rows_do_not_have_orphan_labels(env: Env) -> None:
    env.login("admin1")
    page = env.client.get("/admin/roles")
    assert page.status_code == 200
    with env.sessions() as session:
        admin_role_id = session.scalar(select(Role.id).where(Role.code == "admin"))
    assert admin_role_id is not None
    assert f'for="g-{admin_role_id}-progress.override"' not in page.text
    assert f'id="g-{admin_role_id}-progress.override"' in page.text


def test_project_child_forms_use_novalidate(env: Env) -> None:
    project_id = _project(env, "P1")
    env.login("admin1")
    page = env.client.get(f"/projects/{project_id}?tab=team")
    assert "assignments" in page.text
    assert "novalidate" in page.text
    plan = env.client.get(f"/projects/{project_id}?tab=plan")
    assert "deliverables" in plan.text
    assert "novalidate" in plan.text


def test_navigation_keeps_admin_entry_for_backup_delegates() -> None:
    from app.permissions.catalog import PERMISSIONS
    from app.routes.common import NAVIGATION, navigation

    class FakeAccess:
        def can(self, code: str) -> bool:
            return code == "admin.backup"

        def can_on_project(self, code: str, project_id: int) -> bool:
            return False

    assert any(item[1] == "/admin" for item in NAVIGATION)
    titles = [item["title"] for item in navigation(FakeAccess())]  # type: ignore[arg-type]
    assert "Administration" in titles
    assert "admin.backup" in PERMISSIONS

import re

import pytest
from sqlalchemy import select

from app.models import DailyEntry, FailureFollowUp, Project, User
from tests.conftest import Env

LEAKS = re.compile(r">\s*(None|NaN|nan|undefined|Infinity|null)\s*<")


def _ids(env: Env) -> dict[str, int]:
    with env.sessions() as session:
        john = session.scalar(select(User.id).where(User.username == "john"))
        return {
            "p1": session.scalar(select(Project.id).where(Project.code == "P1")) or 0,
            "entry": session.scalar(select(DailyEntry.id).where(DailyEntry.user_id == john)) or 0,
            "followup": session.scalar(select(FailureFollowUp.id)) or 0,
        }


def _check(env: Env, path: str, expected: int = 200) -> str:
    response = env.client.get(path, headers={"accept": "text/html"})
    assert response.status_code == expected, f"{path}: {response.status_code} {response.text[:500]}"
    assert not LEAKS.search(response.text), f"{path} leaks a raw null value"
    return response.text


COMMON = [
    "/",
    "/entries",
    "/entries/new?work_date=2026-11-20",
    "/search/activity",
    "/search/activity?work_date=2026-11-16&sort=engineer&page_size=10",
    "/projects",
    "/projects/progress",
    "/projects/progress?project_id={p1}",
    "/projects/progress?project_id={p1}&start_date=2026-11-01&end_date=2026-11-30",
    "/projects/{p1}",
    "/projects/{p1}?tab=team",
    "/projects/{p1}?tab=plan",
    "/projects/{p1}?tab=progress",
    "/projects/{p1}?tab=health",
    "/projects/{p1}?tab=raid",
    "/projects/{p1}?tab=activity",
    "/raid",
    "/raid?tab=blockers",
    "/raid?tab=dependencies",
    "/raid?tab=actions&overdue=yes",
    "/raid/new?kind=risks&project_id={p1}",
    "/raid/new?kind=actions&project_id={p1}",
    "/followups",
    "/followups/{followup}",
    "/reports",
    "/entries/{entry}",
]


@pytest.mark.parametrize("username", ["john", "validation-lead", "manager"])
def test_pages_render_for_each_role(env: Env, username: str) -> None:
    ids = _ids(env)
    env.login(username)
    for path in COMMON:
        _check(env, path.format(**ids))


def test_lead_and_manager_only_pages(env: Env) -> None:
    ids = _ids(env)
    env.login("validation-lead")
    _check(env, "/projects/onboard")
    _check(env, f"/projects/{ids['p1']}/edit")
    _check(env, "/followups/new?metric_id=1")
    env.login("manager")
    _check(env, "/capacity")
    _check(env, "/audit")
    text = _check(env, "/?start_date=2026-11-01&end_date=2026-11-30")
    assert "Team submission status" in text


def test_admin_pages_are_for_the_admin_role_only(env: Env) -> None:
    admin_pages = (
        "/admin",
        "/admin/users",
        "/admin/users/new",
        "/admin/teams",
        "/admin/roles",
        "/admin/lookups/activity-types",
        "/admin/lookups/testing-categories",
        "/admin/settings",
        "/admin/backups",
    )
    env.login("admin1")
    for path in (*admin_pages, "/audit"):
        _check(env, path)
    env.login("manager")
    for path in admin_pages:
        response = env.client.get(path, headers={"accept": "text/html"})
        assert response.status_code == 403, path
        assert "Only the Admin" in response.text


def test_engineers_cannot_reach_lead_and_manager_pages(env: Env) -> None:
    env.login("john")
    for path, role in (
        ("/projects/onboard", "Automation Lead"),
        ("/audit", "Automation Manager"),
        ("/capacity", "Automation Manager"),
    ):
        response = env.client.get(path, headers={"accept": "text/html"})
        assert response.status_code == 403, path
        assert "Automation Engineer" in response.text and role in response.text
        assert "Ask the Admin to change your role" in response.text


def test_navigation_follows_the_signed_in_role(env: Env) -> None:
    env.login("john")
    nav = env.client.get("/").text
    for item in ("New Daily Entry", "Reports", "Projects"):
        assert item in nav
    for item in ("Project Onboarding", "Audit History", "Administration"):
        assert item not in nav
    env.login("admin1")
    assert "Administration" in env.client.get("/").text

import re
from pathlib import Path

from app.permissions.catalog import (
    ASSIGNABLE_ROLES,
    PERMISSIONS,
    PRIVILEGED_ROLE,
    ROLE_GRANTS,
    ROLE_NAMES,
    SCOPE_RANK,
)

DOCS = Path(__file__).resolve().parents[2] / "docs" / "permissions.md"


def test_every_grant_uses_known_permissions_and_scopes() -> None:
    for role, grants in ROLE_GRANTS.items():
        for code, scope in grants.items():
            assert code in PERMISSIONS, (role, code)
            assert scope in SCOPE_RANK, (role, scope)


def test_admin_only_permissions_are_reserved_for_admin() -> None:
    privileged = {code for code, (_, admin_only) in PERMISSIONS.items() if admin_only}
    assert set(ROLE_GRANTS[PRIVILEGED_ROLE]) == set(PERMISSIONS)
    for role, grants in ROLE_GRANTS.items():
        if role != PRIVILEGED_ROLE:
            assert not privileged & set(grants), role


def test_role_capabilities_follow_specification() -> None:
    engineer, lead, manager = ROLE_GRANTS["engineer"], ROLE_GRANTS["lead"], ROLE_GRANTS["manager"]
    assert "entry.review" not in engineer and "progress.update" not in engineer
    assert {"entry.review", "progress.update", "health.update", "raid.manage"} <= set(lead)
    assert {"capacity.manage", "audit.view", "dashboard.team"} <= set(manager)
    assert "progress.override" not in lead and "health.override" not in manager
    for grants in (engineer, lead, manager):
        assert grants["project.view"] == "all"
        assert grants["raid.create"] == "all"
        assert grants["followup.create"] == "all"


def test_permission_documentation_lists_every_permission() -> None:
    documented = set(
        re.findall(r"^\| `([a-z]+\.[a-z_]+)` \|", DOCS.read_text(encoding="utf-8"), re.MULTILINE)
    )
    assert documented == set(PERMISSIONS)


def test_roles_use_the_automation_names_and_admin_is_not_assignable() -> None:
    assert ROLE_NAMES == {
        "engineer": "Automation Engineer",
        "lead": "Automation Lead",
        "manager": "Automation Manager",
        "admin": "Admin",
    }
    assert PRIVILEGED_ROLE not in ASSIGNABLE_ROLES and "member" not in ROLE_GRANTS

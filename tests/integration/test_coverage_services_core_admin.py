from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.domain.errors import DomainError
from app.models import ActivityType, Role, RolePermission, User
from app.services import admin as admin_service
from tests.conftest import Env


def _user(session, username: str) -> User:
    user = session.scalar(select(User).where(User.username == username))
    assert user is not None
    return user


def _role(session, code: str) -> Role:
    role = session.scalar(select(Role).where(Role.code == code))
    assert role is not None
    return role


def _input(**overrides):
    data = {
        "display_name": "New Person",
        "email": "new.person@pfizer.com",
        "role_code": "engineer",
        "standard_daily_hours": "7.5",
    }
    data.update(overrides)
    return admin_service.UserInput(**data)


def test_save_user_create_edit_and_guards(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "admin1")
        created = admin_service.save_user(session, None, actor, _input())
        session.commit()
        created_id = created.id
    assert created.username.startswith("new.person")
    assert created.email == "new.person@pfizer.com"
    assert created.standard_daily_hours_min == 450
    assert created.job_title == "Automation Engineer"
    assert created.team_assignments

    with env.sessions() as session:
        actor = _user(session, "admin1")
        user = session.get(User, created_id)
        with pytest.raises(DomainError) as error:
            admin_service.save_user(
                session,
                None,
                actor,
                _input(email=_user(session, "john").email, display_name="Clash"),
            )
        assert error.value.code == "email_taken"

        with pytest.raises(DomainError) as error:
            admin_service.save_user(
                session, None, actor, _input(email="admin.role@pfizer.com", role_code="admin")
            )
        assert error.value.code == "admin_role_reserved"

        with pytest.raises(DomainError) as error:
            admin_service.save_user(
                session, None, actor, _input(email="missing.role@pfizer.com", role_code="missing")
            )
        assert error.value.code == "invalid_role"

        with pytest.raises(DomainError) as error:
            admin_service.save_user(session, None, actor, _input(email="not-allowed@example.com"))
        assert error.value.code == "email_domain"

        updated = admin_service.save_user(
            session,
            None,
            actor,
            _input(
                display_name="Renamed Person",
                email="renamed.person@pfizer.com",
                role_code="engineer",
                standard_daily_hours=None,
                version=user.version,
            ),
            user,
        )
        session.commit()
        assert updated.display_name == "Renamed Person"
        assert updated.email == "renamed.person@pfizer.com"
        assert updated.standard_daily_hours_min is None

        stale_version = user.version - 1
        with pytest.raises(DomainError) as error:
            admin_service.save_user(
                session,
                None,
                actor,
                _input(
                    display_name="Stale", email="renamed.person@pfizer.com", version=stale_version
                ),
                user,
            )
        assert error.value.code == "conflict"

        system_user = User(
            username="system-test",
            display_name="System",
            is_system=True,
            account_status="active",
            is_active=True,
            version=1,
        )
        session.add(system_user)
        session.flush()
        with pytest.raises(DomainError) as error:
            admin_service.save_user(
                session,
                None,
                actor,
                _input(display_name="Nope", email="system@pfizer.com", version=1),
                system_user,
            )
        assert error.value.code == "system_user"

        admin = _user(session, "admin1")
        admin_service.save_user(
            session,
            None,
            actor,
            _input(display_name="Admin Renamed", email=None, version=admin.version),
            admin,
        )
        session.commit()
        assert admin.email is None
        assert admin.display_name == "Admin Renamed"


def test_change_status_and_role_paths(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "admin1")
        engineer = _user(session, "john")
        engineer.account_status = "pending"
        engineer.is_active = False
        session.commit()

        with pytest.raises(DomainError) as error:
            admin_service.change_status(session, None, actor, engineer, "bogus")
        assert error.value.code == "invalid_action"

        with pytest.raises(DomainError) as error:
            admin_service.change_status(session, None, actor, actor, "activate")
        assert error.value.code == "self_protected"

        with pytest.raises(DomainError) as error:
            admin_service.change_status(session, None, actor, engineer, "deactivate")
        assert error.value.code == "invalid_status_change"

        admin_service.change_status(session, None, actor, engineer, "activate", "lead")
        session.commit()
        assert engineer.account_status == "active"
        assert engineer.is_active is True
        assert [role.code for role in engineer.roles] == ["lead"]
        assert engineer.job_title == "Automation Lead"

        admin_service.change_status(session, None, actor, engineer, "deactivate")
        session.commit()
        assert engineer.account_status == "deactivated"
        assert engineer.is_active is False
        assert engineer.credential.session_version >= 1

        with pytest.raises(DomainError) as error:
            admin_service.change_status(session, None, actor, engineer, "reject")
        assert error.value.code == "invalid_status_change"

        admin_service.change_status(session, None, actor, engineer, "reactivate")
        session.commit()
        assert engineer.account_status == "active"

        with pytest.raises(DomainError) as error:
            admin_service.set_role(session, None, actor, actor, "engineer")
        assert error.value.code == "self_protected"

        with pytest.raises(DomainError) as error:
            admin_service.set_role(session, None, actor, _user(session, "admin2"), "engineer")
        assert error.value.code == "admin_role_fixed"

        with pytest.raises(DomainError) as error:
            admin_service.set_role(session, None, actor, engineer, "missing")
        assert error.value.code == "invalid_role"

        admin_service.set_role(session, None, actor, engineer, "manager")
        session.commit()
        assert [role.code for role in engineer.roles] == ["manager"]


def test_set_role_grants_and_lookup_writes(env: Env) -> None:
    with env.sessions() as session:
        actor = _user(session, "admin1")
        engineer_role = _role(session, "engineer")
        admin_role = _role(session, "admin")

        with pytest.raises(DomainError) as error:
            admin_service.set_role_grants(session, None, actor, admin_role, {})
        assert error.value.code == "admin_role_fixed"

        with pytest.raises(DomainError) as error:
            admin_service.set_role_grants(
                session, None, actor, engineer_role, {"entry.view": "invalid"}
            )
        assert error.value.code == "invalid_grant"

        with pytest.raises(DomainError) as error:
            admin_service.set_role_grants(
                session, None, actor, engineer_role, {"entry.unlock": "all"}
            )
        assert error.value.code == "privileged_permission"

        admin_service.set_role_grants(
            session, None, actor, engineer_role, {"entry.view": "team", "project.view": "all"}
        )
        session.commit()
        grants = {
            code: scope
            for code, scope in session.execute(
                select(RolePermission.permission_id, RolePermission.scope).where(
                    RolePermission.role_id == engineer_role.id
                )
            ).all()
        }
        assert len(grants) == 2

        with pytest.raises(DomainError) as error:
            admin_service.save_lookup(
                session,
                None,
                actor,
                ActivityType,
                admin_service.LookupInput(code="ui_automation", label="Duplicate"),
            )
        assert error.value.code == "duplicate_code"

        item = admin_service.save_lookup(
            session,
            None,
            actor,
            ActivityType,
            admin_service.LookupInput(
                code="coverage_activity",
                label="Coverage activity",
                description="For tests",
                sort_order=5,
                is_active=True,
                is_testing=True,
            ),
        )
        session.commit()
        assert item.is_testing is True

        with pytest.raises(DomainError) as error:
            admin_service.save_lookup(
                session,
                None,
                actor,
                ActivityType,
                admin_service.LookupInput(
                    code="coverage_changed",
                    label="Changed",
                    version=item.version,
                ),
                item,
            )
        assert error.value.code == "code_immutable"

        with pytest.raises(DomainError) as error:
            admin_service.save_lookup(
                session,
                None,
                actor,
                ActivityType,
                admin_service.LookupInput(
                    code="coverage_activity",
                    label="Changed",
                    version=item.version + 5,
                ),
                item,
            )
        assert error.value.code == "conflict"

        admin_service.save_lookup(
            session,
            None,
            actor,
            ActivityType,
            admin_service.LookupInput(
                code="coverage_activity",
                label="Updated activity",
                version=item.version,
            ),
            item,
        )
        session.commit()
        assert item.label == "Updated activity"


def test_role_request_create_approve_reject(env: Env) -> None:
    with env.sessions() as session:
        manager = _user(session, "manager")
        admin = _user(session, "admin1")

        with pytest.raises(DomainError) as error:
            admin_service.create_role_request(
                session,
                None,
                manager,
                name=" ",
                code=None,
                description=None,
                grants={"entry.view": "team"},
            )
        assert error.value.code == "invalid_role_name"

        with pytest.raises(DomainError) as error:
            admin_service.create_role_request(
                session,
                None,
                manager,
                name="9 invalid",
                code="9invalid",
                description=None,
                grants={"entry.view": "team"},
            )
        assert error.value.code == "invalid_role_code"

        with pytest.raises(DomainError) as error:
            admin_service.create_role_request(
                session,
                None,
                manager,
                name="Existing role",
                code="engineer",
                description=None,
                grants={"entry.view": "team"},
            )
        assert error.value.code == "duplicate_code"

        with pytest.raises(DomainError) as error:
            admin_service.create_role_request(
                session,
                None,
                manager,
                name="No grants",
                code=None,
                description=None,
                grants={},
            )
        assert error.value.code == "permissions_required"

        with pytest.raises(DomainError) as error:
            admin_service.create_role_request(
                session,
                None,
                manager,
                name="Privileged",
                code=None,
                description=None,
                grants={"entry.unlock": "all"},
            )
        assert error.value.code == "privileged_permission"

        request = admin_service.create_role_request(
            session,
            None,
            manager,
            name="QA Observer",
            code=None,
            description="Read-only observer",
            grants={"entry.view": "team"},
        )
        session.commit()
        assert request.code == "qa_observer"

        with pytest.raises(DomainError) as error:
            admin_service.create_role_request(
                session,
                None,
                manager,
                name="QA Observer Again",
                code="qa_observer",
                description=None,
                grants={"entry.view": "team"},
            )
        assert error.value.code == "duplicate_request"

        role = admin_service.approve_role_request(session, None, admin, request, "Looks good")
        session.commit()
        assert role.code == "qa_observer"
        assert request.status == "approved"

        with pytest.raises(DomainError) as error:
            admin_service.approve_role_request(session, None, admin, request)
        assert error.value.code == "already_reviewed"

        second = admin_service.create_role_request(
            session,
            None,
            manager,
            name="QA Observer Two",
            code="qa_observer_two",
            description=None,
            grants={"entry.view": "own"},
        )
        session.flush()
        with pytest.raises(DomainError) as error:
            admin_service.approve_role_request(
                session,
                None,
                admin,
                admin_service.RoleRequest(
                    code="engineer",
                    name="Duplicate",
                    requested_permissions={},
                    status="pending",
                    requested_by_id=manager.id,
                ),
            )
        assert error.value.code == "duplicate_code"

        admin_service.reject_role_request(session, None, admin, second, "Not needed")
        session.commit()
        assert second.status == "rejected"
        with pytest.raises(DomainError) as error:
            admin_service.reject_role_request(session, None, admin, second)
        assert error.value.code == "already_reviewed"


def test_admin_user_routes_unlock_temporary_password_and_versions(env: Env) -> None:
    env.login("admin1")
    response = env.post(
        "/admin/users",
        {
            "display_name": "Routed User",
            "email": "routed.user@pfizer.com",
            "role_code": "engineer",
            "standard_daily_hours": "8",
        },
    )
    assert response.status_code == 200, response.text
    assert "temporary password" in response.text.lower()
    with env.sessions() as session:
        routed = session.scalar(select(User).where(User.email == "routed.user@pfizer.com"))
        assert routed is not None
        routed_id = routed.id

    duplicate = env.post(
        "/admin/users",
        {
            "display_name": "Duplicate",
            "email": "john.sample@pfizer.com",
            "role_code": "engineer",
        },
    )
    assert duplicate.status_code == 409 and "already uses this email" in duplicate.text

    stale = env.post(
        f"/admin/users/{routed_id}",
        {"display_name": "Stale", "email": "routed.user@pfizer.com", "version": "999"},
    )
    assert stale.status_code == 409 and "changed by someone else" in stale.text

    with env.sessions() as session:
        routed = session.get(User, routed_id)
        routed.credential.locked_until = datetime.now(UTC) + timedelta(minutes=15)
        routed.credential.failed_attempts = 5
        session.commit()
    unlocked = env.post(f"/admin/users/{routed_id}/unlock", {})
    assert unlocked.status_code == 303
    with env.sessions() as session:
        assert session.get(User, routed_id).credential.locked_until is None

    self_password = env.post(f"/admin/users/{env.user_id_signed_in}/temporary-password", {})
    assert self_password.status_code == 409 and "Change password" in self_password.text

    temp = env.post(f"/admin/users/{routed_id}/temporary-password", {})
    assert temp.status_code == 200 and "temporary password" in temp.text.lower()

    with env.sessions() as session:
        routed = session.get(User, routed_id)
        version = routed.version
    role_change = env.post(
        f"/admin/users/{routed_id}/role",
        {"role_code": "lead", "version": str(version)},
    )
    assert role_change.status_code == 303
    with env.sessions() as session:
        assert [role.code for role in session.get(User, routed_id).roles] == ["lead"]

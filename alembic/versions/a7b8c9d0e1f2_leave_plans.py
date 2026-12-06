"""Add leave_plans table and leave tracker permissions.

Revision ID: a7b8c9d0e1f2
Revises: f5a6b7c8d9e0
Create Date: 2026-12-06
"""

import sqlalchemy as sa

from alembic import op

revision = "a7b8c9d0e1f2"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "leave_plans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("leave_type", sa.String(length=32), nullable=False, server_default="planned_leave"),
        sa.Column("day_portion", sa.String(length=16), nullable=False, server_default="full"),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("end_date >= start_date", name="leave_plan_dates"),
        sa.CheckConstraint(
            "leave_type IN ('planned_leave','pto','sick','optional_holiday','other')",
            name="leave_plan_type",
        ),
        sa.CheckConstraint(
            "day_portion IN ('full','half_am','half_pm')",
            name="leave_plan_portion",
        ),
    )
    op.create_index("ix_leave_plans_user_id", "leave_plans", ["user_id"])
    op.create_index("ix_leave_plans_start_date", "leave_plans", ["start_date"])
    op.create_index("ix_leave_plans_end_date", "leave_plans", ["end_date"])
    op.create_index(
        "ix_leave_plans_user_dates", "leave_plans", ["user_id", "start_date", "end_date"]
    )

    conn = op.get_bind()
    for code, desc in (
        ("leave.manage_own", "Create, edit, and remove own leave plans"),
        ("leave.view_team", "View consolidated team leave calendar"),
    ):
        existing = conn.execute(
            sa.text("SELECT id FROM permissions WHERE code = :code"), {"code": code}
        ).scalar_one_or_none()
        if existing is None:
            conn.execute(
                sa.text(
                    "INSERT INTO permissions (code, description, requires_admin) "
                    "VALUES (:code, :desc, 0)"
                ),
                {"code": code, "desc": desc},
            )
    grants = {
        "leave.manage_own": [("engineer", "own"), ("lead", "own"), ("manager", "own"), ("admin", "all")],
        "leave.view_team": [("manager", "all"), ("admin", "all")],
    }
    for perm_code, role_scopes in grants.items():
        perm_id = conn.execute(
            sa.text("SELECT id FROM permissions WHERE code = :code"), {"code": perm_code}
        ).scalar_one()
        for role_code, scope in role_scopes:
            role_id = conn.execute(
                sa.text("SELECT id FROM roles WHERE code = :code"), {"code": role_code}
            ).scalar_one_or_none()
            if role_id is None:
                continue
            has_grant = conn.execute(
                sa.text(
                    "SELECT 1 FROM role_permissions "
                    "WHERE role_id = :rid AND permission_id = :pid"
                ),
                {"rid": role_id, "pid": perm_id},
            ).scalar_one_or_none()
            if has_grant is None:
                conn.execute(
                    sa.text(
                        "INSERT INTO role_permissions (role_id, permission_id, scope) "
                        "VALUES (:rid, :pid, :scope)"
                    ),
                    {"rid": role_id, "pid": perm_id, "scope": scope},
                )


def downgrade() -> None:
    op.drop_index("ix_leave_plans_user_dates", table_name="leave_plans")
    op.drop_index("ix_leave_plans_end_date", table_name="leave_plans")
    op.drop_index("ix_leave_plans_start_date", table_name="leave_plans")
    op.drop_index("ix_leave_plans_user_id", table_name="leave_plans")
    op.drop_table("leave_plans")

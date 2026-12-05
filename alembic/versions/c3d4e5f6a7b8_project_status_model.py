"""Narrow project status to pending/active/archived and map existing rows.

Revision ID: c3d4e5f6a7b8
Revises: b1c2d3e4f5a6
Create Date: 2026-12-05 00:10:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | None = "b1c2d3e4f5a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()

    # Proposed projects become pending hidden rows linked to a create request the Admin can approve.
    bind.exec_driver_sql(
        """
        INSERT INTO project_requests (
            request_type, status, requester_id, project_id, payload, target_version,
            reason, decided_by_id, decided_at, created_at, updated_at, version
        )
        SELECT 'create', 'pending', COALESCE(p.created_by_id, (SELECT MIN(id) FROM users)),
               p.id, NULL, NULL, 'Migrated from a proposed project.',
               NULL, NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1
        FROM projects p
        WHERE p.status = 'proposed'
          AND EXISTS (SELECT 1 FROM users)
        """
    )

    # on_hold projects keep their on-hold state as a flag on an active project.
    bind.exec_driver_sql("UPDATE projects SET on_hold = 1 WHERE status = 'on_hold'")

    bind.exec_driver_sql(
        """
        UPDATE projects SET status = CASE
            WHEN status = 'proposed' THEN 'pending'
            WHEN status IN ('onboarding', 'active', 'on_hold') THEN 'active'
            WHEN status IN ('completed', 'cancelled', 'archived') THEN 'archived'
            ELSE 'active'
        END
        """
    )

    bind.exec_driver_sql(
        "UPDATE projects SET archived_at = COALESCE(archived_at, CURRENT_TIMESTAMP) "
        "WHERE status = 'archived'"
    )
    bind.exec_driver_sql(
        "UPDATE projects SET current_health = 'not_assessed' "
        "WHERE current_health IN ('on_hold', 'completed')"
    )

    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_constraint("project_status", type_="check")
        batch_op.create_check_constraint(
            "project_status", "status IN ('pending','active','archived')"
        )


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("UPDATE projects SET status = 'proposed' WHERE status = 'pending'")
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_constraint("project_status", type_="check")
        batch_op.create_check_constraint(
            "project_status",
            "status IN ('proposed','onboarding','active','on_hold','completed','cancelled',"
            "'archived')",
        )

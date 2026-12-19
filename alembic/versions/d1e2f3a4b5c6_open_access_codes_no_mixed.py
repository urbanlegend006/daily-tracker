"""Open active project access for all roles, add entry/work codes, remove mixed execution type.

Revision ID: d1e2f3a4b5c6
Revises: c9d0e1f2a3b4
Create Date: 2026-12-19 08:55:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d1e2f3a4b5c6"
down_revision: str | None = "c9d0e1f2a3b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Convert all legacy 'mixed' test metrics to 'manual' and tighten CHECK constraint.
    op.execute(
        "UPDATE test_metric_entries SET execution_type = 'manual' WHERE execution_type = 'mixed'"
    )
    with op.batch_alter_table("test_metric_entries") as batch_op:
        batch_op.drop_constraint("metric_execution_type", type_="check")
        batch_op.create_check_constraint(
            "metric_execution_type", "execution_type IN ('manual','automated')"
        )

    # 2. Add immutable, unique, indexed DB codes to daily_entries and project_work_entries.
    with op.batch_alter_table("daily_entries") as batch_op:
        batch_op.add_column(sa.Column("entry_code", sa.String(length=24), nullable=True))
    op.execute(
        "UPDATE daily_entries SET entry_code = printf('DE-%06d', id) WHERE entry_code IS NULL"
    )
    with op.batch_alter_table("daily_entries") as batch_op:
        batch_op.alter_column("entry_code", existing_type=sa.String(length=24), nullable=False)
        batch_op.create_index(
            "ix_daily_entries_entry_code", ["entry_code"], unique=True
        )

    with op.batch_alter_table("project_work_entries") as batch_op:
        batch_op.add_column(sa.Column("work_code", sa.String(length=24), nullable=True))
    op.execute(
        "UPDATE project_work_entries SET work_code = printf('WT-%06d', id) WHERE work_code IS NULL"
    )
    with op.batch_alter_table("project_work_entries") as batch_op:
        batch_op.alter_column("work_code", existing_type=sa.String(length=24), nullable=False)
        batch_op.create_index(
            "ix_project_work_entries_work_code", ["work_code"], unique=True
        )

    # 3. Grant all roles access to view all projects and raise RAID/follow-ups without assignment.
    op.execute(
        """
        UPDATE role_permissions
        SET scope = 'all'
        WHERE permission_id IN (
            SELECT id FROM permissions
            WHERE code IN ('project.view', 'raid.create', 'followup.create')
        )
        """
    )
    # Only bump the marker when seed has already run on an existing DB;
    # fresh DBs must leave it unset so seed._sync_permissions runs a full_resync.
    op.execute(
        """
        UPDATE app_settings
        SET value = '7', updated_at = CURRENT_TIMESTAMP
        WHERE key = '_permission_catalog_version'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE role_permissions
        SET scope = 'project'
        WHERE role_id IN (SELECT id FROM roles WHERE code = 'engineer')
          AND permission_id IN (
              SELECT id FROM permissions WHERE code IN ('project.view', 'raid.create')
          )
        """
    )
    op.execute(
        """
        UPDATE app_settings SET value = '6', updated_at = CURRENT_TIMESTAMP
        WHERE key = '_permission_catalog_version'
        """
    )
    with op.batch_alter_table("project_work_entries") as batch_op:
        batch_op.drop_index("ix_project_work_entries_work_code")
        batch_op.drop_column("work_code")

    with op.batch_alter_table("daily_entries") as batch_op:
        batch_op.drop_index("ix_daily_entries_entry_code")
        batch_op.drop_column("entry_code")

    with op.batch_alter_table("test_metric_entries") as batch_op:
        batch_op.drop_constraint("metric_execution_type", type_="check")
        batch_op.create_check_constraint(
            "metric_execution_type", "execution_type IN ('manual','automated','mixed')"
        )

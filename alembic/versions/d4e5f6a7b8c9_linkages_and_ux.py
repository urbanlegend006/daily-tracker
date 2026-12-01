"""Add cross-object linkages (milestone on work entries, entry/work on RAID) and relax followup count.

Revision ID: d4e5f6a7b8c9
Revises: c2d3e4f5a6b7
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "c2d3e4f5a6b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("project_work_entries") as batch_op:
        batch_op.add_column(sa.Column("milestone_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_work_milestone_id", "project_milestones", ["milestone_id"], ["id"]
        )
        batch_op.create_index("ix_project_work_entries_milestone_id", ["milestone_id"])

    for table in ("risks", "dependencies", "action_items"):
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(sa.Column("daily_entry_id", sa.Integer(), nullable=True))
            batch_op.add_column(sa.Column("work_entry_id", sa.Integer(), nullable=True))
            batch_op.create_foreign_key(
                f"fk_{table}_daily_entry_id", "daily_entries", ["daily_entry_id"], ["id"]
            )
            batch_op.create_foreign_key(
                f"fk_{table}_work_entry_id",
                "project_work_entries",
                ["work_entry_id"],
                ["id"],
                ondelete="SET NULL",
            )

    with op.batch_alter_table("failure_follow_ups") as batch_op:
        batch_op.drop_constraint("followup_affected_tests", type_="check")
        batch_op.create_check_constraint("followup_affected_tests", "affected_tests >= 0")


def downgrade() -> None:
    with op.batch_alter_table("failure_follow_ups") as batch_op:
        batch_op.drop_constraint("followup_affected_tests", type_="check")
        batch_op.create_check_constraint("followup_affected_tests", "affected_tests >= 1")

    for table in ("action_items", "dependencies", "risks"):
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_constraint(f"fk_{table}_work_entry_id", type_="foreignkey")
            batch_op.drop_constraint(f"fk_{table}_daily_entry_id", type_="foreignkey")
            batch_op.drop_column("work_entry_id")
            batch_op.drop_column("daily_entry_id")

    with op.batch_alter_table("project_work_entries") as batch_op:
        batch_op.drop_index("ix_project_work_entries_milestone_id")
        batch_op.drop_constraint("fk_work_milestone_id", type_="foreignkey")
        batch_op.drop_column("milestone_id")

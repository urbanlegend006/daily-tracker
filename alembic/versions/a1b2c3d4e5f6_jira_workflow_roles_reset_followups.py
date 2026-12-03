"""Add role requests, password reset requests, entity comments, and updated follow-up phases.

Revision ID: a1b2c3d4e5f6
Revises: f3c5a8d91b72
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "f3c5a8d91b72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "role_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("requested_permissions", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column(
            "requested_by_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("reviewed_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('pending','approved','rejected')", name="role_request_status"),
    )
    op.create_index(op.f("ix_role_requests_status"), "role_requests", ["status"], unique=False)

    op.create_table(
        "password_reset_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("client_ip", sa.String(45), nullable=True),
        sa.Column("reviewed_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.String(500), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected')",
            name="password_reset_request_status",
        ),
    )
    op.create_index(
        op.f("ix_password_reset_requests_user_id"),
        "password_reset_requests",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_password_reset_requests_status"),
        "password_reset_requests",
        ["status"],
        unique=False,
    )

    op.create_table(
        "entity_comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column(
            "parent_id",
            sa.Integer(),
            sa.ForeignKey("entity_comments.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "author_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_entity_comments_target",
        "entity_comments",
        ["entity_type", "entity_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_entity_comments_parent_id"),
        "entity_comments",
        ["parent_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_entity_comments_created_at"),
        "entity_comments",
        ["created_at"],
        unique=False,
    )

    # Rebuild failure_follow_ups to make daily_entry_id/work_entry_id nullable and map
    # legacy review_status values to ('open', 'review', 'in_progress', 'closed').
    # Drop the legacy CHECK constraints FIRST: the data rewrite below writes new status
    # values that the old constraints reject on populated databases. Recreate them after.
    with op.batch_alter_table("failure_follow_ups", schema=None) as batch_op:
        batch_op.alter_column("daily_entry_id", existing_type=sa.Integer(), nullable=True)
        batch_op.alter_column("work_entry_id", existing_type=sa.Integer(), nullable=True)
        batch_op.drop_constraint("followup_review_status", type_="check")
        batch_op.drop_constraint("followup_resolution_required", type_="check")

    op.execute(
        """
        UPDATE failure_follow_ups
        SET resolution = COALESCE(resolution, 'Not required')
        WHERE review_status IN ('not_required', 'resolved', 'closed')
        """
    )
    op.execute(
        """
        UPDATE failure_follow_ups
        SET review_status = CASE review_status
            WHEN 'not_required' THEN 'closed'
            WHEN 'resolved' THEN 'closed'
            WHEN 'closed' THEN 'closed'
            WHEN 'pending_engineer_review' THEN 'review'
            WHEN 'pending_validation_lead_review' THEN 'review'
            WHEN 'pending_project_team_review' THEN 'review'
            WHEN 'under_investigation' THEN 'in_progress'
            WHEN 'action_identified' THEN 'in_progress'
            ELSE 'open'
        END
        """
    )
    with op.batch_alter_table("failure_follow_ups", schema=None) as batch_op:
        batch_op.create_check_constraint(
            "followup_review_status",
            "review_status IN ('open','review','in_progress','closed')",
        )
        batch_op.create_check_constraint(
            "followup_resolution_required",
            "review_status <> 'closed' OR resolution IS NOT NULL",
        )

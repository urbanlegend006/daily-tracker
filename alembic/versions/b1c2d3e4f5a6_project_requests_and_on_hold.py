"""Project request workflow table and on-hold flag.

Revision ID: b1c2d3e4f5a6
Revises: e6f7a8b9c0d1
Create Date: 2026-12-05 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b1c2d3e4f5a6"
down_revision: str | None = "e6f7a8b9c0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("on_hold", sa.Boolean(), nullable=False, server_default=sa.text("0"))
        )
        batch_op.add_column(sa.Column("on_hold_reason", sa.Text(), nullable=True))

    op.create_table(
        "project_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_type", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("requester_id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("target_version", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("decided_by_id", sa.Integer(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "request_type IN ('create','archive')", name="project_request_type"
        ),
        sa.CheckConstraint("status IN ('pending','approved')", name="project_request_status"),
        sa.ForeignKeyConstraint(["decided_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_project_requests_request_type", "project_requests", ["request_type"], unique=False
    )
    op.create_index("ix_project_requests_status", "project_requests", ["status"], unique=False)
    op.create_index(
        "ix_project_requests_requester_id", "project_requests", ["requester_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_project_requests_requester_id", table_name="project_requests")
    op.drop_index("ix_project_requests_status", table_name="project_requests")
    op.drop_index("ix_project_requests_request_type", table_name="project_requests")
    op.drop_table("project_requests")
    with op.batch_alter_table("projects", schema=None) as batch_op:
        batch_op.drop_column("on_hold_reason")
        batch_op.drop_column("on_hold")

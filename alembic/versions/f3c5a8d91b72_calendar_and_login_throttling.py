"""Shared non-working days and persistent login throttling.

Revision ID: f3c5a8d91b72
Revises: e4b8c1d2a7f3
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f3c5a8d91b72"
down_revision: str | None = "e4b8c1d2a7f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "mysql":
        return
    op.create_table(
        "non_working_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_non_working_days_work_date", "non_working_days", ["work_date"], unique=True
    )
    op.create_table(
        "login_attempt_windows",
        sa.Column("ip_hash", sa.String(64), primary_key=True),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("failed_attempts >= 0", name="login_attempts_nonnegative"),
    )


def downgrade() -> None:
    op.drop_table("login_attempt_windows")
    op.drop_index("uq_non_working_days_work_date", table_name="non_working_days")
    op.drop_table("non_working_days")

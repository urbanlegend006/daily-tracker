"""Add the generated active date used by MySQL's active-entry uniqueness index.

Revision ID: da3b6f281c04
Revises: f3c5a8d91b72
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "da3b6f281c04"
down_revision: str | None = "f3c5a8d91b72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The MySQL baseline already includes this generated column. Existing SQLite databases keep
    # their partial unique index; the virtual column is present for metadata parity only.
    if op.get_bind().dialect.name == "mysql":
        return
    op.add_column(
        "daily_entries",
        sa.Column(
            "active_work_date",
            sa.Date(),
            sa.Computed("CASE WHEN archived_at IS NULL THEN work_date ELSE NULL END", persisted=False),
            nullable=True,
        ),
    )


def downgrade() -> None:
    if op.get_bind().dialect.name == "mysql":
        raise RuntimeError("The MySQL metadata baseline cannot be downgraded safely.")
    op.drop_column("daily_entries", "active_work_date")

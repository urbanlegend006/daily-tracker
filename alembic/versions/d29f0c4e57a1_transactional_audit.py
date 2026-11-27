"""Store audit events alongside application data.

Revision ID: d29f0c4e57a1
Revises: b7d2e4f1a903
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d29f0c4e57a1"
down_revision: str | None = "b7d2e4f1a903"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "mysql":
        return
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_uid", sa.String(64), nullable=False, unique=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_user_id", sa.Integer()),
        sa.Column("actor_name", sa.String(120)),
        sa.Column("actor_role", sa.String(100)),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.Integer()),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("changed_fields", sa.JSON()),
        sa.Column("previous_values", sa.JSON()),
        sa.Column("new_values", sa.JSON()),
        sa.Column("reason", sa.String(1000)),
        sa.Column("correlation_id", sa.String(36), nullable=False),
        sa.Column("client_ip", sa.String(45)),
        sa.Column("user_agent", sa.String(200)),
        sa.Column("authenticated_windows_principal", sa.String(200)),
        sa.Column("legacy_id", sa.Integer(), unique=True),
    )
    op.create_index("ix_audit_events_entity", "audit_events", ["entity_type", "entity_id"])
    for column in ("occurred_at", "actor_user_id", "action"):
        op.create_index(f"ix_audit_events_{column}", "audit_events", [column])
    op.create_table(
        "request_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_uid", sa.String(64), nullable=False, unique=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("actor_user_id", sa.Integer()),
        sa.Column("actor_name", sa.String(120)),
        sa.Column("actor_role", sa.String(100)),
        sa.Column("method", sa.String(10), nullable=False),
        sa.Column("path", sa.String(500), nullable=False),
        sa.Column("query_string", sa.String(2000)),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("client_ip", sa.String(45)),
        sa.Column("user_agent", sa.String(200)),
        sa.Column("windows_principal", sa.String(200)),
    )
    for column in ("occurred_at", "actor_user_id", "path"):
        op.create_index(f"ix_request_logs_{column}", "request_logs", [column])
    for table in ("audit_events", "request_logs"):
        for operation in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{operation.lower()} BEFORE {operation} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
            )


def downgrade() -> None:
    raise RuntimeError("Audit history cannot be downgraded safely.")

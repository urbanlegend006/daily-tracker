"""Automation-only roles, locked standard phases, persistent overrides, single team name.

Revision ID: e6f7a8b9c0d1
Revises: d4e5f6a7b8c9
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: str | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STANDARD_PHASES: tuple[str, ...] = (
    "Initiation",
    "Requirements & Planning",
    "Environment & Data",
    "Test Design",
    "Test Automation Execution",
    "Defect Resolution",
    "Final Verification & Sign-off",
)

_PHASE_ALIASES: dict[str, str] = {
    "initiation": "Initiation",
    "requirements & planning": "Requirements & Planning",
    "requirements and planning": "Requirements & Planning",
    "environment & data": "Environment & Data",
    "environment and data": "Environment & Data",
    "test design": "Test Design",
    "test execution": "Test Automation Execution",
    "test automation execution": "Test Automation Execution",
    "automation": "Test Automation Execution",
    "defect resolution": "Defect Resolution",
    "validation & sign-off": "Final Verification & Sign-off",
    "validation and sign-off": "Final Verification & Sign-off",
    "final validation and sign-off": "Final Verification & Sign-off",
    "final verification & sign-off": "Final Verification & Sign-off",
    "closure": "Final Verification & Sign-off",
}


def _target_phase(name: str | None) -> str:
    key = (name or "").strip().lower()
    return _PHASE_ALIASES.get(key, "Initiation")


def _remap_project_phases(bind: sa.Connection) -> None:
    now = datetime.now(UTC).isoformat()
    project_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM projects")).all()]
    for project_id in project_ids:
        rows = bind.execute(
            sa.text(
                "SELECT id, name, sequence FROM project_phases "
                "WHERE project_id = :pid ORDER BY sequence, id"
            ),
            {"pid": project_id},
        ).all()
        if not rows:
            for sequence, name in enumerate(STANDARD_PHASES, start=1):
                bind.execute(
                    sa.text(
                        "INSERT INTO project_phases "
                        "(project_id, name, sequence, progress_bp, status, version, "
                        "created_at, updated_at) "
                        "VALUES (:pid, :name, :seq, 0, 'not_started', 1, :now, :now)"
                    ),
                    {"pid": project_id, "name": name, "seq": sequence, "now": now},
                )
            continue

        # Push existing sequences out of the standard 1..7 range so re-use cannot collide.
        for row in rows:
            bind.execute(
                sa.text("UPDATE project_phases SET sequence = :seq WHERE id = :id"),
                {"seq": int(row.sequence) + 1000, "id": row.id},
            )

        keepers: dict[str, int] = {}
        duplicates: list[tuple[int, str]] = []
        for row in rows:
            target = _target_phase(row.name)
            if target in keepers:
                duplicates.append((row.id, target))
            else:
                keepers[target] = row.id

        phase_ids: dict[str, int] = {}
        for sequence, name in enumerate(STANDARD_PHASES, start=1):
            if name in keepers:
                phase_id = keepers[name]
                bind.execute(
                    sa.text(
                        "UPDATE project_phases SET name = :name, sequence = :seq WHERE id = :id"
                    ),
                    {"name": name, "seq": sequence, "id": phase_id},
                )
            else:
                result = bind.execute(
                    sa.text(
                        "INSERT INTO project_phases "
                        "(project_id, name, sequence, progress_bp, status, version, "
                        "created_at, updated_at) "
                        "VALUES (:pid, :name, :seq, 0, 'not_started', 1, :now, :now)"
                    ),
                    {"pid": project_id, "name": name, "seq": sequence, "now": now},
                )
                phase_id = int(result.lastrowid or 0)
            phase_ids[name] = phase_id

        for duplicate_id, target in duplicates:
            keeper_id = phase_ids[target]
            bind.execute(
                sa.text(
                    "UPDATE project_work_entries SET phase_id = :keeper "
                    "WHERE phase_id = :old"
                ),
                {"keeper": keeper_id, "old": duplicate_id},
            )
            bind.execute(
                sa.text(
                    "UPDATE project_milestones SET phase_id = :keeper WHERE phase_id = :old"
                ),
                {"keeper": keeper_id, "old": duplicate_id},
            )
            bind.execute(
                sa.text("DELETE FROM project_phases WHERE id = :id"), {"id": duplicate_id}
            )

        keep = set(phase_ids.values())
        for row in rows:
            if row.id in keep or row.id in {dup for dup, _ in duplicates}:
                continue
            # Unknown/custom phase rows were mapped to Initiation but not reused above.
            bind.execute(
                sa.text(
                    "UPDATE project_work_entries SET phase_id = :keeper WHERE phase_id = :old"
                ),
                {"keeper": phase_ids["Initiation"], "old": row.id},
            )
            bind.execute(
                sa.text("UPDATE project_milestones SET phase_id = :keeper WHERE phase_id = :old"),
                {"keeper": phase_ids["Initiation"], "old": row.id},
            )
            bind.execute(sa.text("DELETE FROM project_phases WHERE id = :id"), {"id": row.id})


def upgrade() -> None:
    bind = op.get_bind()

    bind.execute(
        sa.text(
            """
            UPDATE project_assignments
            SET project_role = CASE lower(trim(project_role))
                WHEN 'automation_engineer' THEN 'engineer'
                WHEN 'engineer' THEN 'engineer'
                WHEN 'validation_lead' THEN 'lead'
                WHEN 'project_lead' THEN 'lead'
                WHEN 'lead' THEN 'lead'
                WHEN 'manager' THEN 'manager'
                ELSE 'engineer'
            END
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE daily_entries
            SET job_function = CASE lower(trim(job_function))
                WHEN 'automation engineer' THEN 'Automation Engineer'
                WHEN 'automation_engineer' THEN 'Automation Engineer'
                WHEN 'engineer' THEN 'Automation Engineer'
                WHEN 'automation lead' THEN 'Automation Lead'
                WHEN 'validation_lead' THEN 'Automation Lead'
                WHEN 'project_lead' THEN 'Automation Lead'
                WHEN 'lead' THEN 'Automation Lead'
                WHEN 'automation manager' THEN 'Automation Manager'
                WHEN 'manager' THEN 'Automation Manager'
                ELSE 'Automation Engineer'
            END
            """
        )
    )
    bind.execute(
        sa.text("UPDATE teams SET name = 'Automation Engineering' WHERE code = 'DEFAULT'")
    )

    _remap_project_phases(bind)

    # Persist overrides indefinitely: collapse the legacy milestone method first so the new
    # CHECK constraint accepts every surviving row.
    bind.execute(
        sa.text(
            "UPDATE project_progress_configurations SET method = 'weighted_dimensions' "
            "WHERE method = 'milestone_weighted'"
        )
    )
    with op.batch_alter_table("project_progress_configurations", schema=None) as batch_op:
        batch_op.drop_constraint("progress_method", type_="check")
        batch_op.create_check_constraint(
            "progress_method", "method IN ('weighted_dimensions')"
        )

    with op.batch_alter_table("project_progress_snapshots", schema=None) as batch_op:
        batch_op.drop_constraint("snapshot_override_reason", type_="check")
        batch_op.create_check_constraint(
            "snapshot_override_reason",
            "is_override = 0 OR (override_reason IS NOT NULL "
            "AND length(trim(override_reason)) >= 10 AND override_value_bp IS NOT NULL)",
        )

    with op.batch_alter_table("project_health_history", schema=None) as batch_op:
        batch_op.drop_constraint("health_override_reason", type_="check")
        batch_op.create_check_constraint(
            "health_override_reason",
            "is_override = 0 OR (override_reason IS NOT NULL "
            "AND length(trim(override_reason)) >= 10 AND override_health IS NOT NULL)",
        )

    bind.execute(
        sa.text(
            "DELETE FROM app_settings WHERE key IN "
            "('followup_end_of_day', 'override_max_review_days')"
        )
    )


def downgrade() -> None:
    # Data changes (role/phase remapping, deleted settings) are intentionally not reversed:
    # the original codes/labels cannot be reconstructed reliably.
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE project_progress_snapshots "
            "SET override_review_date = COALESCE(override_review_date, snapshot_date) "
            "WHERE is_override = 1"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE project_health_history "
            "SET override_expires_on = COALESCE(override_expires_on, as_of_date) "
            "WHERE is_override = 1"
        )
    )
    with op.batch_alter_table("project_health_history", schema=None) as batch_op:
        batch_op.drop_constraint("health_override_reason", type_="check")
        batch_op.create_check_constraint(
            "health_override_reason",
            "is_override = 0 OR (override_reason IS NOT NULL "
            "AND length(trim(override_reason)) >= 10 AND override_expires_on IS NOT NULL "
            "AND override_health IS NOT NULL)",
        )
    with op.batch_alter_table("project_progress_snapshots", schema=None) as batch_op:
        batch_op.drop_constraint("snapshot_override_reason", type_="check")
        batch_op.create_check_constraint(
            "snapshot_override_reason",
            "is_override = 0 OR (override_reason IS NOT NULL "
            "AND length(trim(override_reason)) >= 10 AND override_review_date IS NOT NULL "
            "AND override_value_bp IS NOT NULL)",
        )
    with op.batch_alter_table("project_progress_configurations", schema=None) as batch_op:
        batch_op.drop_constraint("progress_method", type_="check")
        batch_op.create_check_constraint(
            "progress_method", "method IN ('weighted_dimensions','milestone_weighted')"
        )

"""Retire deprecated permissions and backfill current project permissions.

Revision ID: f5a6b7c8d9e0
Revises: c3d4e5f6a7b8
Create Date: 2026-12-05 00:20:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f5a6b7c8d9e0"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Backfill the project-workflow permissions for existing databases (seed runs only via CLI).
    op.execute(
        """
        INSERT OR IGNORE INTO permissions (code, description, requires_admin) VALUES
            ('project.create', 'Create projects directly', 1),
            ('project.request_create', 'Submit project creation requests', 0),
            ('project.approve_request', 'Approve or reject project requests', 1)
        """
    )
    op.execute(
        """
        INSERT OR IGNORE INTO role_permissions (role_id, permission_id, scope)
        SELECT r.id, p.id, 'all'
        FROM roles r, permissions p
        WHERE r.code = 'admin'
          AND p.code IN ('project.create', 'project.request_create', 'project.approve_request')
        """
    )
    op.execute(
        """
        INSERT OR IGNORE INTO role_permissions (role_id, permission_id, scope)
        SELECT r.id, p.id, 'all'
        FROM roles r, permissions p
        WHERE r.code IN ('manager', 'lead')
          AND p.code = 'project.request_create'
        """
    )
    # Remove the retired permissions and their grants.
    op.execute(
        """
        DELETE FROM role_permissions WHERE permission_id IN (
            SELECT id FROM permissions
            WHERE code IN ('project.request_archive', 'progress.configure')
        )
        """
    )
    op.execute(
        "DELETE FROM permissions WHERE code IN ('project.request_archive', 'progress.configure')"
    )


def downgrade() -> None:
    op.execute(
        """
        INSERT OR IGNORE INTO permissions (code, description, requires_admin) VALUES
            ('project.request_archive', 'Submit project archive requests', 0),
            ('progress.configure', 'Configure progress method and weights', 0)
        """
    )

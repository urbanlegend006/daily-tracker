"""Add FTS5 full-text search tables and synchronization triggers.

Revision ID: f0a1b2c3d4e5
Revises: d1e2f3a4b5c6
Create Date: 2027-01-02 12:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f0a1b2c3d4e5"
down_revision: str | None = "d1e2f3a4b5c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS daily_entry_fts USING fts5("
        "entry_code, general_notes, tokenize='trigram')"
    )
    op.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS project_work_fts USING fts5("
        "work_code, title, description, tokenize='trigram')"
    )

    # Backfill existing rows (including populated databases upgraded in place).
    op.execute(
        "INSERT INTO daily_entry_fts(rowid, entry_code, general_notes) "
        "SELECT id, entry_code, coalesce(general_notes, '') FROM daily_entries"
    )
    op.execute(
        "INSERT INTO project_work_fts(rowid, work_code, title, description) "
        "SELECT id, work_code, title, coalesce(description, '') FROM project_work_entries"
    )

    op.execute(
        "CREATE TRIGGER IF NOT EXISTS daily_entry_fts_ai AFTER INSERT ON daily_entries BEGIN "
        "INSERT INTO daily_entry_fts(rowid, entry_code, general_notes) "
        "VALUES (new.id, new.entry_code, coalesce(new.general_notes, '')); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS daily_entry_fts_au "
        "AFTER UPDATE OF entry_code, general_notes ON daily_entries BEGIN "
        "DELETE FROM daily_entry_fts WHERE rowid = old.id; "
        "INSERT INTO daily_entry_fts(rowid, entry_code, general_notes) "
        "VALUES (new.id, new.entry_code, coalesce(new.general_notes, '')); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS daily_entry_fts_ad AFTER DELETE ON daily_entries BEGIN "
        "DELETE FROM daily_entry_fts WHERE rowid = old.id; END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS project_work_fts_ai AFTER INSERT ON project_work_entries "
        "BEGIN INSERT INTO project_work_fts(rowid, work_code, title, description) "
        "VALUES (new.id, new.work_code, new.title, coalesce(new.description, '')); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS project_work_fts_au "
        "AFTER UPDATE OF work_code, title, description ON project_work_entries BEGIN "
        "DELETE FROM project_work_fts WHERE rowid = old.id; "
        "INSERT INTO project_work_fts(rowid, work_code, title, description) "
        "VALUES (new.id, new.work_code, new.title, coalesce(new.description, '')); END"
    )
    op.execute(
        "CREATE TRIGGER IF NOT EXISTS project_work_fts_ad AFTER DELETE ON project_work_entries "
        "BEGIN DELETE FROM project_work_fts WHERE rowid = old.id; END"
    )


def downgrade() -> None:
    for trigger in (
        "daily_entry_fts_ai",
        "daily_entry_fts_au",
        "daily_entry_fts_ad",
        "project_work_fts_ai",
        "project_work_fts_au",
        "project_work_fts_ad",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    op.execute("DROP TABLE IF EXISTS daily_entry_fts")
    op.execute("DROP TABLE IF EXISTS project_work_fts")

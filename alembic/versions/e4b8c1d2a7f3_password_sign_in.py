"""Password sign-in, admin-only permissions, ID floors and activity retention.

Revision ID: e4b8c1d2a7f3
Revises: d29f0c4e57a1

Removes Windows/IIS identity (users.windows_principal), adds account status and local
credentials, makes the legacy audit_logs table independent of users so profiles can be
removed without touching audit history, and records the highest primary key issued per
table so IDs referenced by audit history are never reused. DDL is frozen here.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e4b8c1d2a7f3"
down_revision: str | None = "d29f0c4e57a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USER_COLUMNS = (
    "id, username, display_name, email, job_title, standard_daily_hours_min, is_active, "
    "is_system, created_at, updated_at, version"
)
AUDIT_LOG_COLUMNS = (
    "id, occurred_at, actor_user_id, entity_type, entity_id, action, changed_fields, "
    "previous_values, new_values, reason, correlation_id, client_ip, user_agent, "
    "authenticated_windows_principal"
)
UNTRACKED_TABLES = {"audit_events", "request_logs", "audit_logs"}


def upgrade() -> None:
    if op.get_bind().dialect.name == "mysql":
        return
    op.execute(
        """CREATE TABLE users_new (
	id INTEGER NOT NULL, 
	username VARCHAR(64) NOT NULL, 
	display_name VARCHAR(120) NOT NULL, 
	email VARCHAR(254), 
	job_title VARCHAR(100), 
	standard_daily_hours_min INTEGER, 
	is_active BOOLEAN NOT NULL, 
	is_system BOOLEAN NOT NULL, 
	account_status VARCHAR(16) NOT NULL, 
	requested_role VARCHAR(32), 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	version INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT user_account_status CHECK (account_status IN ('pending','active','rejected','deactivated')), 
	UNIQUE (email), 
	UNIQUE (username)
)"""
    )
    op.execute(
        f"INSERT INTO users_new ({USER_COLUMNS}, account_status) "
        "SELECT id, username, display_name, NULLIF(lower(trim(email)), ''), job_title, "
        "standard_daily_hours_min, is_active, is_system, created_at, updated_at, version, "
        "CASE WHEN is_active THEN 'active' ELSE 'deactivated' END FROM users"
    )
    op.execute("DROP TABLE users")
    op.execute("ALTER TABLE users_new RENAME TO users")
    op.execute("CREATE INDEX ix_users_display_name ON users (display_name)")
    op.execute("CREATE INDEX ix_users_is_active ON users (is_active)")

    op.execute("ALTER TABLE permissions RENAME COLUMN requires_windows_auth TO requires_admin")

    op.execute(
        """CREATE TABLE audit_logs_new (
	id INTEGER NOT NULL, 
	occurred_at DATETIME NOT NULL, 
	actor_user_id INTEGER, 
	entity_type VARCHAR(64) NOT NULL, 
	entity_id INTEGER, 
	action VARCHAR(32) NOT NULL, 
	changed_fields JSON, 
	previous_values JSON, 
	new_values JSON, 
	reason VARCHAR(1000), 
	correlation_id VARCHAR(36) NOT NULL, 
	client_ip VARCHAR(45), 
	user_agent VARCHAR(200), 
	authenticated_windows_principal VARCHAR(200), 
	PRIMARY KEY (id)
)"""
    )
    op.execute(
        f"INSERT INTO audit_logs_new ({AUDIT_LOG_COLUMNS}) "
        f"SELECT {AUDIT_LOG_COLUMNS} FROM audit_logs"
    )
    op.execute("DROP TABLE audit_logs")
    op.execute("ALTER TABLE audit_logs_new RENAME TO audit_logs")
    op.execute("CREATE INDEX ix_audit_logs_actor_user_id ON audit_logs (actor_user_id)")
    op.execute("CREATE INDEX ix_audit_logs_occurred_at ON audit_logs (occurred_at)")
    op.execute("CREATE INDEX ix_audit_entity ON audit_logs (entity_type, entity_id)")

    op.execute(
        """CREATE TABLE user_credentials (
	id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	must_change_password BOOLEAN NOT NULL, 
	failed_attempts INTEGER NOT NULL, 
	locked_until DATETIME, 
	password_changed_at DATETIME NOT NULL, 
	last_sign_in_at DATETIME, 
	session_version INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (user_id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)"""
    )
    op.execute(
        """CREATE TABLE id_floors (
	table_name VARCHAR(64) NOT NULL, 
	last_id INTEGER NOT NULL, 
	PRIMARY KEY (table_name)
)"""
    )
    op.execute(
        """CREATE TABLE activity_retention (
	id INTEGER NOT NULL, 
	cutoff DATETIME NOT NULL, 
	PRIMARY KEY (id)
)"""
    )
    op.execute(
        """CREATE TABLE idempotency_keys (
	user_id INTEGER NOT NULL, 
	"key" VARCHAR(128) NOT NULL, 
	method VARCHAR(10) NOT NULL, 
	path VARCHAR(500) NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, "key")
)"""
    )

    # Request activity may be deleted only below a recorded retention cutoff (after export).
    op.execute("DROP TRIGGER IF EXISTS request_logs_no_delete")
    op.execute(
        "CREATE TRIGGER request_logs_no_delete BEFORE DELETE ON request_logs "
        "WHEN OLD.occurred_at >= COALESCE((SELECT cutoff FROM activity_retention WHERE id = 1), '0') "
        "BEGIN SELECT RAISE(ABORT, 'request_logs is append-only until the retention cutoff'); END"
    )
    op.execute(
        "CREATE TRIGGER activity_retention_insert_guard BEFORE INSERT ON activity_retention "
        "WHEN NEW.id <> 1 OR datetime(NEW.cutoff) > datetime('now', '-1 day') "
        "BEGIN SELECT RAISE(ABORT, 'invalid activity retention cutoff'); END"
    )
    op.execute(
        "CREATE TRIGGER activity_retention_update_guard BEFORE UPDATE ON activity_retention "
        "WHEN NEW.id <> OLD.id OR NEW.cutoff < OLD.cutoff "
        "OR datetime(NEW.cutoff) > datetime('now', '-1 day') "
        "BEGIN SELECT RAISE(ABORT, 'the activity retention cutoff can only move forward'); END"
    )
    op.execute(
        "CREATE TRIGGER activity_retention_no_delete BEFORE DELETE ON activity_retention "
        "BEGIN SELECT RAISE(ABORT, 'activity_retention cannot be deleted'); END"
    )

    connection = op.get_bind()
    tables = [
        row[0]
        for row in connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND name NOT LIKE 'alembic_%'"
        )
    ]
    for table in tables:
        if table in UNTRACKED_TABLES:
            continue
        columns = {
            row[1]: (row[2].upper(), row[5])
            for row in connection.exec_driver_sql(f'PRAGMA table_info("{table}")')
        }
        if columns.get("id") != ("INTEGER", 1):
            continue
        highest = connection.exec_driver_sql(f'SELECT max(id) FROM "{table}"').scalar() or 0
        if table == "users":
            highest = max(
                highest,
                connection.exec_driver_sql(
                    "SELECT max(v) FROM (SELECT max(actor_user_id) AS v FROM audit_events "
                    "UNION ALL SELECT max(actor_user_id) FROM request_logs "
                    "UNION ALL SELECT max(entity_id) FROM audit_events WHERE entity_type = 'user' "
                    "UNION ALL SELECT max(actor_user_id) FROM audit_logs)"
                ).scalar()
                or 0,
            )
        if highest:
            connection.exec_driver_sql(
                "INSERT INTO id_floors (table_name, last_id) VALUES (?, ?)", (table, highest)
            )


def downgrade() -> None:
    raise RuntimeError("Sign-in and audit history changes cannot be downgraded safely.")

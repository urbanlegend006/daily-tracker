# Local setup and operations

The application is intended to run on a Windows host. Follow the MySQL Community installation and PowerShell setup in
the [README](../README.md). Once MySQL is configured and `.env` is set, start from the project directory:

```powershell
.\scripts\run.ps1
```

The launcher checks or starts the configured local MySQL Windows service and confirms database connectivity before
starting Uvicorn. It does not elevate itself; service-start permission failures must be resolved in Services or an
administrator PowerShell window.

## Database commands

```powershell
.\.venv\Scripts\python.exe -m app.cli check-db-connection     # verify DATABASE_URL
.\.venv\Scripts\python.exe -m app.cli init-db                 # create or upgrade operational schema
.\.venv\Scripts\python.exe -m app.cli import-sqlite --source .\data.db # SQLite to MySQL (empty target only)
.\.venv\Scripts\python.exe -m app.cli seed                    # idempotent: roles, permissions, lookups,
                                                              # settings and the default team (no users)
.\.venv\Scripts\python.exe -m app.cli create-admin            # Admin account + one-time password
.\.venv\Scripts\python.exe -m app.cli seed-dev-data           # development only: test account and data
.\.venv\Scripts\python.exe -m app.cli remove-sample-data --yes  # development only: remove old samples
.\.venv\Scripts\python.exe -m app.cli prune-activity --days 30  # archive and remove old request activity
.\.venv\Scripts\python.exe -m app.cli reset-dev --yes         # development only
```

Upgrading an existing database applies revision `b7d2e4f1a903`, which rebuilds tables to add integrity constraints
and converts free-text activity types and testing categories to lookups. **Take a backup first**; the migration has
no downgrade (restore the backup instead). Revision `e4b8c1d2a7f3` adds password sign-in (`user_credentials`,
account status), removes the Windows principal column, makes legacy audit rows independent of users, and adds ID
floors and activity retention; it also has no downgrade.

## Backup and restore

```powershell
.\.venv\Scripts\python.exe -m app.cli backup
.\.venv\Scripts\python.exe -m app.cli restore .\backups\daily-tracker_YYYYMMDD_HHMMSS.sql --yes
.\.venv\Scripts\python.exe -m app.cli restore <file> --yes     # non-interactive
```

Stop the application before restoring. MySQL backups use `mysqldump` to write a single `.sql` dump covering both
operational and audit tables, and MySQL restore runs the `mysql` client with `DATABASE_MIGRATION_URL` when configured.
SQLite fallback mode uses the SQLite online backup API paired with a `daily-tracker-audit_*.db` snapshot and merges
audit events by UID on restore. Schedule `app.cli backup` daily with Windows Task Scheduler; backups older than
`BACKUP_RETENTION_DAYS` are pruned automatically.

## Accounts on the host

```powershell
.\.venv\Scripts\python.exe -m app.cli seed-dev-admin           # dev only: admin/admin, forced change
.\.venv\Scripts\python.exe -m app.cli create-admin             # production: random one-time password
.\.venv\Scripts\python.exe -m app.cli reset-admin-password     # new one-time password for admin
.\.venv\Scripts\python.exe -m app.cli unlock-user admin        # or an email address
.\.venv\Scripts\python.exe -m app.cli create-user --email someone@pfizer.com --name "Full Name" --role lead
```

Development bootstrap creates `admin` / `admin` only under `APP_ENV=development` and forces a change. Production uses `create-admin`; temporary passwords are printed once and normal features stay blocked until the first password change. See [admin-guide.md](./admin-guide.md).

## Verification

```powershell
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe tools\check_no_ai.py
.\.venv\Scripts\python.exe -m pytest
Invoke-RestMethod http://127.0.0.1:8000/health
```

## Logging

Logs go to the console: one line per request with request id,
method, path, status and duration, plus warnings and exceptions. Request bodies, cookies and form contents are never
logged.

# Local setup and operations

The application is intended to run on a Windows host. Follow the PowerShell setup in
the [README](../README.md). Once `.env` is set, start from the project directory:

```powershell
.\scripts\run.ps1
```

The launcher checks database readiness, initializes and seeds a new database if needed, and starts Uvicorn.

`run.ps1` is a development launcher, not a Windows Service. Production hosts should use the NSSM or
Task Scheduler runbook in [production-deployment.md](./production-deployment.md). For the short
development command guide, see [quickstart.md](./quickstart.md).

## Database commands

```powershell
.\.venv\Scripts\python.exe -m app.cli init-db                 # create or upgrade operational schema
.\.venv\Scripts\python.exe -m app.cli seed                    # idempotent: roles, permissions, lookups,
                                                              # settings and the default team (no users)
.\.venv\Scripts\python.exe -m app.cli create-admin            # Admin account + one-time password
.\.venv\Scripts\python.exe -m app.cli seed-demo               # development only: 5 demo users, 12 projects, 2 months activity
.\.venv\Scripts\python.exe -m app.cli seed-dev-data           # development only: single test account and data
.\.venv\Scripts\python.exe -m app.cli remove-sample-data --yes  # development only: remove old samples
.\.venv\Scripts\python.exe -m app.cli import-legacy-audit <file> # merge retired audit DB into audit_events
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
.\.venv\Scripts\python.exe -m app.cli restore .\backups\daily-tracker_YYYYMMDD_HHMMSS.db --yes
.\.venv\Scripts\python.exe -m app.cli restore <file> --yes     # non-interactive
```

Stop the application before restoring. A backup uses the SQLite online backup API and
restore keeps audit events recorded after the backup (merged by UID). The app includes a built-in daily scheduler (~02:00 local time) that creates a scheduled backup, prunes read notifications older than 90 days, and reassesses health for active projects; Windows Task Scheduler can also run `app.cli backup` daily. Backups older than `BACKUP_RETENTION_DAYS` are pruned automatically.

## Accounts on the host

```powershell
.\.venv\Scripts\python.exe -m app.cli seed-dev-admin           # dev only: admin/admin, forced change
.\.venv\Scripts\python.exe -m app.cli create-admin             # production: random one-time password
.\.venv\Scripts\python.exe -m app.cli reset-admin-password     # new one-time password for admin
.\.venv\Scripts\python.exe -m app.cli unlock-user admin        # or an email address
.\.venv\Scripts\python.exe -m app.cli create-user --email someone@pfizer.com --name "Full Name" --role lead
```

Development bootstrap (`seed-dev-admin`) creates `admin` / `admin` only under `APP_ENV=development` and forces a password change at first sign-in; `seed-demo` keeps `admin` / `admin` and loads the four `demo.*@pfizer.com` accounts (`Demo-Pass-123`) ready to use without forcing a change. Production uses `create-admin`; temporary passwords are printed once and normal features stay blocked until the first password change. See [admin-guide.md](./admin-guide.md).

## Verification

```powershell
.\scripts\seed.ps1                                             # backup + migrate + seed demo data (or scripts\seed.bat)
.\scripts\seed.ps1 -CleanOnly                                  # reset back to a clean slate before .\scripts\run.ps1
.\scripts\test.ps1                                             # full gate; resets data.db and reseeds random demo data
.\scripts\test.ps1 -SkipSeed                                   # full gate against the existing data.db
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe tools\check_no_ai.py
.\.venv\Scripts\python.exe -m pytest
Invoke-RestMethod http://127.0.0.1:8000/health
```

`scripts\test.ps1` deliberately resets the local `data.db` via `seed.ps1 -Reset` so each run starts with randomized demo data. The automated suites still use their own temporary migrated databases. Use `-SkipSeed` to preserve the current development database.

## Logging

When the app runs from `run.ps1`, logs go to the console: one line per request with request id,
method, path, status and duration, plus warnings and exceptions. Request bodies, cookies and form contents are never
logged. In the database, `request_logs` records writes, errors (`>= 400`), and slow requests (`>= 1000 ms`) excluding
`/static/*` and `/health` (storing query parameter names only).

When the app runs as an NSSM service, the same output is written to the configured `AppStdout` and
`AppStderr` files. The production examples use:

```text
C:\ProgramData\DailyTracker\logs\daily-tracker.out.log
C:\ProgramData\DailyTracker\logs\daily-tracker.err.log
```

The temporary NSSM test service on this workstation uses the `daily-tracker-test.out.log` and
`daily-tracker-test.err.log` variants in the same folder.

- `.out.log` contains Uvicorn access/startup output.
- `.err.log` contains the application structured logs, warnings and exceptions.
- NSSM rotates the files at 10 MB (`AppRotateFiles` and `AppRotateBytes`).
- Audit history is stored in the application database, not in these log files.

```powershell
Get-ChildItem C:\ProgramData\DailyTracker\logs
Get-Content C:\ProgramData\DailyTracker\logs\daily-tracker-test.err.log -Tail 100
Get-Content C:\ProgramData\DailyTracker\logs\daily-tracker-test.out.log -Tail 100
```

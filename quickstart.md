# Daily Tracker - Quickstart

This is the short command guide for starting Daily Tracker on a development machine or shared
development host. For the full application documentation, see [README.md](./README.md). For a
production Windows host, see [docs/production-deployment.md](./docs/production-deployment.md).

> **Data warning:** `clean-start.ps1`, `seed.ps1 -Reset` and `seed.ps1 -CleanOnly` delete the
> current development database. Stop the app first. `clean-start.ps1` makes a backup by default.

## 1. Choose how to start

| Goal | Command | What happens to `data.db` |
|---|---|---|
| Start with the data already there | `.\scripts\run.ps1` | Kept; migrations are applied if needed |
| Start clean with only the admin account | `.\scripts\clean-start.ps1` | Backed up, deleted and recreated |
| Add demo users, projects and activity | `.\scripts\seed.ps1` | Kept; missing demo data is added |
| Wipe and reload demo data | `.\scripts\seed.ps1 -Reset` | Backed up, deleted, recreated and seeded |
| Reset without demo data | `.\scripts\seed.ps1 -CleanOnly` | Deleted and recreated with defaults and admin |
| First-time machine setup | `.\scripts\setup.ps1` | Created if missing |

Every `.ps1` script has a matching `.bat` wrapper for Command Prompt. The `.bat` wrapper forwards
the same arguments, for example `scripts\clean-start.bat -Force`.

## 2. Before you start

- Windows 10/11 or Windows Server.
- Python 3.12 or 3.13.
- A terminal in the project folder.
- `.env` present. `setup.ps1`, `run.ps1` and `seed.ps1` can create it from `.env.example` if it is
  missing, but you should review the values.
- The app is stopped before a reset or restore.
- The default local address is `http://127.0.0.1:8000`.

## 3. First-time setup

From the project folder:

```powershell
.\scripts\setup.ps1
```

Command Prompt:

```bat
scripts\setup.bat
```

This creates `.venv`, installs dependencies, copies `.env.example` to `.env` when needed, applies
migrations, seeds default roles/settings and creates the development admin.

After setup, edit `.env` if needed:

```env
APP_ENV=development
APP_HOST=127.0.0.1
APP_PORT=8000
SESSION_SECRET=replace-with-at-least-32-random-bytes
DATABASE_PATH=./data.db
```

Then start the app:

```powershell
.\scripts\run.ps1
```

Open `http://127.0.0.1:8000` and check:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

Expected values include `db: ok`, `migrations: current` and `foreign_keys: true`.

## 4. Start with existing data

```powershell
.\scripts\run.ps1
```

The launcher:

- Checks whether the database is ready.
- Applies pending migrations if needed.
- Starts Uvicorn in the foreground.
- Uses the existing `data.db`.
- Does **not** add demo users, projects or activity.
- Stops with Ctrl+C.

On a completely missing database it initializes the schema/defaults and the development admin, but
it still does not load the demo dataset.

## 5. Start clean with only `admin`

```powershell
.\scripts\clean-start.ps1
```

This is the recommended one-step clean launch. It:

1. Asks for confirmation.
2. Stops the app if it is running on the configured port.
3. Backs up the current database to `backups\`.
4. Deletes and recreates `data.db`.
5. Seeds only roles, permissions, lookups, settings and the default team.
6. Ensures the development `admin` account.
7. Starts the app.

The clean database has no demo users, projects, entries, RAID items or activity.

Sign in with:

```text
username: admin
password: admin
```

Development does not force a password change at first sign-in; change it under **Change password**. This credential is for development only. Production always requires a one-time password change.

Options:

| Option | Meaning |
|---|---|
| `-Force` | Skip the confirmation prompt |
| `-NoBackup` | Do not back up the existing database |
| `-Force -NoBackup` | Unattended destructive reset |

If the configured port is already in use by a process that does not look like this app's Uvicorn
server, the script refuses to stop it.

## 6. Load demo data

For rich charts, dashboards and Leave Tracker previews:

```powershell
.\scripts\seed.ps1
```

Options:

```powershell
.\scripts\seed.ps1            # back up, migrate, add missing demo data
.\scripts\seed.ps1 -Reset     # back up, delete/recreate, then seed demo data
.\scripts\seed.ps1 -CleanOnly # reset to defaults and admin only
```

The demo seed adds:

- 5 demo users.
- 12 projects.
- About two months of weekday activity.
- Risks, blockers, dependencies, actions, follow-ups, leave plans and progress snapshots.

Demo accounts use password `Demo-Pass-123`:

- `admin`
- `demo.manager@pfizer.com`
- `demo.lead@pfizer.com`
- `demo.eng1@pfizer.com`
- `demo.eng2@pfizer.com`

The demo activity window is relative to the day you run the seed (roughly the previous 60 days).
Existing daily entries for the same user and date are skipped when the seed is run again.

## 7. Stop, back up and restore

Stop the foreground app with `Ctrl+C`. For the Windows service, use `nssm stop DailyTracker` or the
Windows Services console.

Back up:

```powershell
.\scripts\backup.bat
```

Restore (stop the app first):

```powershell
.\scripts\restore.bat .\backups\daily-tracker_YYYYMMDD_HHMMSS.db
```

The backup command creates a snapshot of the application database, which includes all audit history.

## 8. Scripts and flags

| Script | Purpose | Flags |
|---|---|---|
| `run.ps1` / `run.bat` | Start the app with current data. Use `run.bat` if PowerShell blocks the `.ps1` scripts (execution policy). | None |
| `clean-start.ps1` / `.bat` | Reset, create `admin/admin`, start | `-Force`, `-NoBackup` |
| `seed.ps1` / `seed.bat` | Add or reset demo data | `-Reset`, `-CleanOnly` |
| `setup.ps1` / `setup.bat` | Prepare environment/database | `-PrepareOnly`, `-DatabaseOnly` |
| `backup.ps1` / `backup.bat` | Create a database backup | None documented |
| `restore.ps1` / `restore.bat` | Restore a backup | Passed to the restore CLI |
| `test.ps1` / `test.bat` | Full quality gate | `-SkipSeed`, `-SkipBrowser`, `-BrowserChannel chrome|msedge` |

Examples:

```powershell
.\scripts\setup.ps1 -PrepareOnly     # dependencies and .env only
.\scripts\setup.ps1 -DatabaseOnly    # migrations/defaults only
.\scripts\test.ps1 -SkipSeed         # test without replacing the current database
.\scripts\test.ps1 -SkipBrowser      # backend gate only
```

`test.ps1` resets and reseeds the development database by default.

## 9. First login and roles

- Clean development start: `admin` / `admin`; password change is required.
- Demo seed: all demo users, including `admin`, use `Demo-Pass-123`.
- New registrations are created as pending accounts.
- The Admin activates or rejects pending registrations under **Administration -> Users**.
- The Admin role cannot be requested from the registration form.
- A user with a temporary password can only reach the password-change page until the password is
  changed.

## 10. Logs and health

When the app runs from `run.ps1`, logs appear in the terminal that launched it.

When it runs as an NSSM service, the configured stdout and stderr files hold the logs. The production
examples use `daily-tracker.out.log` and `daily-tracker.err.log`; the test service used during this
setup writes:

```text
C:\ProgramData\DailyTracker\logs\daily-tracker-test.out.log
C:\ProgramData\DailyTracker\logs\daily-tracker-test.err.log
```

- `.out.log` contains Uvicorn access and startup messages.
- `.err.log` contains the application `daily_tracker` logs, request ids, warnings and exceptions.
- NSSM rotates these files at 10 MB.
- Audit history is stored in the application database (`data.db`) and shown under **Audit History**.

```powershell
Get-Content C:\ProgramData\DailyTracker\logs\daily-tracker-test.err.log -Tail 100
Get-Content C:\ProgramData\DailyTracker\logs\daily-tracker-test.out.log -Tail 100
Invoke-RestMethod http://<host>:<port>/health
```

Use the log paths, address and port configured for your installation.

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| `Port 8000 is already in use` | Stop the other app, or change `APP_PORT` in `.env` |
| `database is locked` | Stop the other process using `data.db` and retry |
| `/health` says `migrations: pending` | Stop the app and run `python -m app.cli init-db` |
| Login says no Admin exists | Run `python -m app.cli seed-dev-admin` in development |
| Admin password lost | Run `python -m app.cli reset-admin-password` |
| Demo data did not appear | Run `.\scripts\seed.ps1` while the app is stopped |
| Clean start refuses the port | Another non-app process owns the port; stop it manually |
| `clean-start` asks for confirmation in automation | Add `-Force` |

## 12. Production

Development launchers are not a production service manager. Production uses NSSM or Task Scheduler,
has no default `admin/admin`, and uses a one-time password from `create-admin`.

Continue with:

- [Production deployment guide](./docs/production-deployment.md)
- [Operations guide](./docs/operations.md)
- [Admin guide](./docs/admin-guide.md)
- [Main README](./README.md)

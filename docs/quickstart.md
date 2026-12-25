# Daily Tracker — Quickstart

A fast, scannable guide to starting Daily Tracker locally and taking your first steps in the app.

- **Full documentation:** [Main README](../README.md) · [End-User Guide](./user-guide.md) · [Admin Guide](./admin-guide.md)
- **Production hosting:** [Production Deployment Guide](./production-deployment.md) · [Operations Guide](./operations.md)

> **Data warning:** `clean-start.ps1`, `seed.ps1 -Reset`, and `seed.ps1 -CleanOnly` delete and recreate `data.db`. Stop
> the app first (`Ctrl+C`). `clean-start.ps1` and `seed.ps1` create a backup in `backups\` by default.

---

## 1. Choose how to start

| Goal | Command (PowerShell) | What happens to `data.db` |
|---|---|---|
| **Start with your current data** | `.\scripts\run.ps1` | Kept; migrations applied if needed (creates clean DB + `admin` if missing) |
| **Explore with realistic demo data** *(5 users, 12 projects, ~60 days)* | `.\scripts\seed.ps1` then `.\scripts\run.ps1` | Kept; missing demo data is added |
| **Wipe and reload demo data** | `.\scripts\seed.ps1 -Reset` then `.\scripts\run.ps1` | Backed up, deleted, recreated, and seeded |
| **Start clean with only `admin`** | `.\scripts\clean-start.ps1` | Backed up, deleted, recreated with defaults + `admin`, then started |
| **First-time environment setup only** | `.\scripts\setup.ps1` | `.venv`, `.env`, and migrated `data.db` prepared without starting |

> **Command Prompt users:** Every `.ps1` script has a matching `.bat` wrapper (for example `scripts\run.bat` or
> `scripts\clean-start.bat -Force`). If PowerShell blocks `.ps1` scripts due to execution policy, use the `.bat`
> wrappers — they forward the same flags without changing system policies.

---

## 2. Before you start

- **OS & Python:** Windows 10/11 (or Windows Server) and **Python 3.12 or 3.13** (SQLite ≥ 3.35 is bundled).
- **Terminal:** Open PowerShell or Command Prompt in the project root folder.
- **Stop before resetting/restoring:** Press `Ctrl+C` in the running terminal before calling `seed.ps1`, `clean-start.ps1`, or `restore.ps1`.
- **Default URL:** `http://127.0.0.1:8000` (configure `APP_HOST` and `APP_PORT` in `.env`).

---

## 3. First-time setup & launch

From the project folder:

**PowerShell:**

```powershell
.\scripts\setup.ps1
.\scripts\run.ps1
```

**Command Prompt:**

```bat
scripts\setup.bat
scripts\run.bat
```

`setup.ps1` creates `.venv`, installs pinned dependencies from `requirements.txt`, copies `.env.example` to `.env` if
missing, applies Alembic migrations, seeds system defaults, and prepares the development `admin` account. *(Running
`.\scripts\run.ps1` alone on a fresh checkout will also trigger this setup automatically.)*

Review `.env` if you need custom host/network settings:

```env
APP_ENV=development
APP_HOST=127.0.0.1
APP_PORT=8000
SESSION_SECRET=replace-with-at-least-32-random-bytes
DATABASE_PATH=./data.db
```

Once started, open **http://127.0.0.1:8000** in your browser and verify health:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

Expected response: `status: ok` (HTTP `200` after verifying database connectivity, Alembic head currency, and foreign-key enforcement internally).

---

## 4. Launch modes explained

### A. Start with existing data (`run.ps1`)

```powershell
.\scripts\run.ps1
```

- Verifies DB readiness and runs pending setup if the database is missing.
- Starts Uvicorn in the foreground using your existing `data.db`.
- Does **not** overwrite data or inject demo users/projects.
- Press `Ctrl+C` to stop.

### B. Explore with demo data (`seed.ps1`)

Stop the app first, then run:

```powershell
.\scripts\seed.ps1
.\scripts\run.ps1
```

Available flags:

- `.\scripts\seed.ps1` — Back up `data.db` (if present), migrate, and add missing demo data.
- `.\scripts\seed.ps1 -Reset` — Back up, wipe/recreate `data.db`, then seed fresh demo data.
- `.\scripts\seed.ps1 -CleanOnly` — Reset to system defaults and `admin` only (no demo users/projects).

Demo accounts sign in immediately with password **`Demo-Pass-123`** (no password-change prompt); the seeded dev `admin` account uses **`admin` / `admin`**:

| Username / Email | Role |
|---|---|
| `admin` | Admin *(0 daily entries; password `admin`)* |
| `demo.manager@pfizer.com` | Automation Manager |
| `demo.lead@pfizer.com` | Automation Lead |
| `demo.eng1@pfizer.com` | Automation Engineer |
| `demo.eng2@pfizer.com` | Automation Engineer |

> Demo activity spans roughly the 60 days preceding today. After flushing snapshots and RAID items, `demo_seed` evaluates
> each demo project's health with `health-v2` (`assess_health`) so header badges match the seeded data. Re-running
> `seed.ps1` skips existing `(user, date)` entries.

### C. Clean start with only `admin` (`clean-start.ps1`)

```powershell
.\scripts\clean-start.ps1
```

Stops any app instance listening on the configured port *(refuses to kill non-tracker processes)*, backs up `data.db`
to `backups\`, recreates a blank database with only system defaults and `admin`, and launches the app.

Sign in with:

```text
username: admin
password: admin
```

> **First sign-in:** `clean-start.ps1` (`seed-dev-admin`) and `setup.ps1` both require you to choose a new password at
> first sign-in. Only `.\scripts\seed.ps1` creates demo accounts that skip this prompt. Change your password anytime under
> **Change password**.

Flags: `-Force` (skip confirmation prompt), `-NoBackup` (skip pre-reset backup), or both (`-Force -NoBackup`).

---

## 5. First steps inside the app

Once signed in at `http://127.0.0.1:8000`:

1. **New teammate account?** Anyone with an `@pfizer.com` email can click **Register for an account** (`/register`).
   Accounts stay **pending** until `admin` activates them under **Administration → Users → Pending**.
2. **Forgot your password?** Click **Request a reset** (`/forgot-password`) on `/login`; `admin` reviews pending resets
   and issues a one-time temporary password (only `/account/password` is accessible until replaced).
3. **Complete the Dashboard checklist:** On `/` (**Dashboard**), follow the 4-step **Getting Started** checklist until
   done (add phone details in **My Profile**, save a draft, submit an entry, optionally plan leave).
4. **Log your day faster:** Open **New Daily Entry** (`/entries/new`). Use **Copy previous entry** or **Repeat same
   weekday last week** to pre-fill project/metric shells with hours and counts reset to `0`. Planned leaves and shared
   holidays pre-fill leave/holiday hours automatically.
5. **Submit a full week:** Open **My Daily Activity → Week view** (`/entries?week=today`) to review the Monday–Sunday
   grid and click **Submit week**.

For full user features (Activity Search `q=` & saved filter presets, Follow-ups, RAID, Project Dashboard, Leave Tracker),
see [user-guide.md](./user-guide.md).

---

## 6. Stop, back up, and restore

- **Stop the app:** Press `Ctrl+C` in the running terminal (or stop the Windows Service via `nssm stop DailyTracker`).
- **Create a backup:**

  ```powershell
  .\scripts\backup.ps1        # or scripts\backup.bat
  ```

- **Restore a backup** *(stop the app first)*:

  ```powershell
  .\scripts\restore.ps1 .\backups\daily-tracker_YYYYMMDD_HHMMSS.db
  ```

  The script prompts for `YES` confirmation and invokes the CLI restore command (which takes a pre-restore safety backup
  and merges audit records by UID). For non-interactive scripts, call:

  ```powershell
  .\.venv\Scripts\python.exe -m app.cli restore .\backups\daily-tracker_YYYYMMDD_HHMMSS.db --yes
  ```

> **Automatic maintenance:** When the app is running, an in-app daily scheduler (~02:00 local time) automatically creates
> a backup, prunes read notifications older than 90 days, and reassesses active project health.

---

## 7. Scripts and flags reference

| Script | Purpose | Supported flags / arguments |
|---|---|---|
| `run.ps1` / `run.bat` | Start app with existing data | None |
| `clean-start.ps1` / `.bat` | Reset DB, ensure `admin`, start app | `-Force`, `-NoBackup` |
| `seed.ps1` / `.bat` | Seed or reset demo data | `-Reset`, `-CleanOnly` |
| `setup.ps1` / `.bat` | Prepare `.venv`, `.env`, and DB | `-PrepareOnly`, `-DatabaseOnly` |
| `backup.ps1` / `.bat` | Write online SQLite backup to `backups\` | None |
| `restore.ps1` / `.bat` | Restore a `.db` snapshot | `<backup-file>` (prompts `YES`) |
| `test.ps1` / `.bat` | Full quality, coverage & browser gate | `-SkipSeed`, `-SkipBrowser`, `-BrowserChannel chrome\|msedge` |

Common examples:

```powershell
.\scripts\setup.ps1 -PrepareOnly                # dependencies and .env only
.\scripts\setup.ps1 -DatabaseOnly               # migrations and defaults only
.\scripts\test.ps1 -SkipSeed                    # run full test suite without resetting local data.db
.\scripts\test.ps1 -SkipBrowser                 # static checks (ruff, mypy, no-AI) + 100% backend coverage
.\scripts\test.ps1 -BrowserChannel msedge       # use installed Edge if Chromium download is blocked
```

> `test.ps1` recreates and reseeds `data.db` with demo data by default so local charts stay populated; pass `-SkipSeed`
> to keep your local database untouched. Automated tests always run against isolated temporary databases.

---

## 8. Logs and health

- **Foreground (`run.ps1`):** Structured request and application logs print directly to the terminal.
- **NSSM service (production):** Output writes to `AppStdout` / `AppStderr` (for example `C:\ProgramData\DailyTracker\logs\daily-tracker.out.log` and `daily-tracker.err.log`, rotated at 10 MB).
  - `.out.log`: Uvicorn startup and HTTP access messages.
  - `.err.log`: `daily_tracker` application logs, request IDs, warnings, and exceptions.
- **Audit trail:** Stored inside `data.db` (`audit_events` and `request_logs`, viewable under **Audit History**), never in log files.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

---

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| `Port 8000 is already in use` | Stop the other app, or change `APP_PORT` in `.env` |
| `database is locked` | Stop any other process reading/writing `data.db` and retry |
| `/health` returns `503 {"status": "not_ready"}` | Stop the app and run `.\.venv\Scripts\python.exe -m app.cli init-db` |
| Login says no Admin exists | In development, run `.\.venv\Scripts\python.exe -m app.cli seed-dev-admin` |
| Admin password lost | Run `.\.venv\Scripts\python.exe -m app.cli reset-admin-password` and sign in with the printed password |
| `No module named app` or `fastapi` | Use `.\.venv\Scripts\python.exe` instead of global `python` |
| Demo data did not appear | Stop the app and run `.\scripts\seed.ps1` |
| `clean-start` refuses to stop the port | Another non-tracker process owns `APP_PORT`; stop it manually or change `APP_PORT` |
| `clean-start` prompts in automation | Add `-Force` |

---

## 10. Next steps for production

Development launchers (`run.ps1`, `clean-start.ps1`) are not service managers. Production hosts use NSSM or Windows
Task Scheduler over HTTPS, forbid `admin/admin`, and bootstrap `admin` with a random one-time password via `create-admin`.

Continue with:

- [Production Deployment Guide](./production-deployment.md)
- [Operations Guide](./operations.md)
- [Admin Guide](./admin-guide.md)
- [User Guide](./user-guide.md)
- [Main README](../README.md)

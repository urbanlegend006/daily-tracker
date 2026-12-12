# Daily Tracker

An offline, browser-based application for recording engineers' daily activity, capacity, test execution, project
progress, project health, risks, blockers, dependencies and action items — with search, dashboards, CSV export and a
full audit trail.

The application is deterministic: every figure comes from documented formulas, SQL queries and configurable
thresholds. It contains **no AI, LLM, machine-learning, embedding, vector-search or semantic-search functionality**,
and `tools/check_no_ai.py` (run as part of the test suite) fails the build if any is introduced.

For a one-page command reference covering every start mode and flag, see [quickstart.md](./quickstart.md).
For a production Windows host, see [docs/production-deployment.md](./docs/production-deployment.md).

## Run locally (development quick start)

Prerequisites: Windows 10/11, Python 3.12 or 3.13, and internet access for the first dependency install.

The app can run from any user-writable folder. The examples below use `C:\dev\daily-tracker`. Do not copy an
existing `.venv` or `__pycache__` folder from another machine; run setup on the target machine so the environment is
created locally.

1. Copy or clone the project into a folder such as `C:\dev\daily-tracker`, then open a terminal in that folder.

   PowerShell:

   ```powershell
   Set-Location "C:\dev\daily-tracker"
   ```

   Command Prompt:

   ```bat
   cd /d "C:\dev\daily-tracker"
   ```

2. Run the one-time setup. This creates `.venv`, installs the pinned dependencies, copies `.env.example` to `.env`
   when needed, applies database migrations, and seeds the default data.

   PowerShell:

   ```powershell
   .\scripts\setup.ps1
   ```

   Command Prompt:

   ```bat
   scripts\setup.bat
   ```

3. Review `.env`. For development the defaults work, but set a unique `SESSION_SECRET` of at least 32 random
   characters before sharing the app with other machines. The database, backup, and archive paths are relative, so
   the folder can be moved between machines.

4. Start the app.

   PowerShell:

   ```powershell
   .\scripts\run.ps1
   ```

   Command Prompt:

   ```bat
   scripts\run.bat
   ```

   If PowerShell blocks the `.ps1` scripts (execution policy), use `scripts\run.bat`. It runs the same launcher with
   `-ExecutionPolicy Bypass` for that process only; the system policy is not changed.

   `run.ps1`/`run.bat` also performs setup automatically when the virtual environment or database is missing, so a
   fresh checkout can often be started with just this command.

5. Open http://127.0.0.1:8000 in a browser. The first development database initializes the Admin account as
   **admin / admin**. Development does not force a password change at first sign-in; change it under **Change password**.
   Production always requires a one-time password change (this exemption applies only when `APP_ENV=development`).

6. Stop the app with `Ctrl+C` in the terminal.

The `.bat` scripts in `scripts/` mirror the `.ps1` scripts: `setup.bat`, `run.bat`, `test.bat`, `backup.bat`, and
`restore.bat`. They accept the same arguments, for example `scripts\test.bat -SkipBrowser` or
`scripts\test.bat -BrowserChannel chrome`.

## Features

- **Daily entries** — one per engineer per day; non-project time (leave, holiday, meetings, training, admin, support,
  other); any number of project-work sections, each with any number of test-metric groups (UI and API metrics are
  separate records); Draft → Submitted → Reviewed → Locked, with Returned and Admin unlock; copy a
  previous entry; unsaved-change warning; server-calculated live totals; inline validation; duplicate-submit guard.
- **Capacity and utilization** — available capacity, productive hours, capacity and project-allocation utilization,
  overtime (with required explanation above a threshold) and unaccounted time.
- **Test metrics** — 17 counts per group, all KPI rates with "Not applicable" for zero denominators, cross-field
  validation in the browser and on the server.
- **Failed-test follow-ups** — structured owner, review status, root cause, priority and due time; overdue highlighting.
- **Projects** — onboarding, team assignments (overlap and allocation checks), phases, milestones (weights, dependencies,
  cycle detection), deliverables, status history, archive/restore.
- **Progress and health** — weighted-dimension or milestone progress, snapshots with history, planned vs actual,
  effort and schedule variance, forecast completion; rule-based health with the triggering rules recorded; progress
  and health overrides restricted to the Admin.
- **Risks, blockers, dependencies, action items** — probability × impact matrix, severity bands, ownership rules,
  overdue logic, "assigned to me" views.
- **Activity Search** — 17 structured filters, sorting, pagination, expandable full detail, CSV export.
- **Leave Tracker** — self-service planned leaves (no approval workflow) alongside organization holidays, plus an
  Admin/Manager consolidated **Week** and **Month** calendar view across all employees.
- **Project Dashboard** — tagged-project overview, onboarding details, team, effort by engineer/activity/week, test
  development & execution trends, test execution velocity, automation savings trend, defect density, pass/fail trends,
  RAID, health history and accessible ECharts visualizations.
- **Dashboards** — tabbed **My Overview** (personal) and **Team & Portfolio** (lead/manager/admin: submission status, missing entries, utilization, capacity exceptions, project allocation, health, at-risk projects, blockers, pending reviews, overdue actions, test volume and rates, planned vs actual) with deterministic template-based summaries and Light/Dark themes.
- **CSV exports** — ten datasets ([data dictionary](docs/csv-data-dictionary.md)).
- **Accounts and administration** — `@pfizer.com` registration with Admin activation, Argon2id-hashed passwords,
  lockout and temporary passwords; users, teams, role grants, lookup values, settings, backups; read-only audit
  history.
- **JSON API** — `/api/v1` with Pydantic schemas; OpenAPI document at `/api/openapi.json`.

## Architecture

FastAPI + Jinja2 server-rendered pages with HTMX, Bootstrap 5, Bootstrap Icons and Apache ECharts (all served from
`app/static/vendor`, no CDN); SQLAlchemy 2 + Alembic with SQLite 3 (WAL mode) for operational, audit, and request-history
data. See [docs/architecture.md](docs/architecture.md).

```
app/        main.py · config.py · database.py · cli.py
            api/ (JSON API) · routes/ (pages, HTMX partials) · schemas/ · services/ · calculations/
            permissions/ · models/ · domain/ · utils/ · templates/ · static/
alembic/    migrations          tests/   unit · integration · e2e
docs/       design and guides   tools/   check_no_ai.py      scripts/  setup · run · test · backup · restore
```

## Prerequisites

- Windows 10/11 and Python 3.12 or 3.13 (SQLite ≥ 3.35 is bundled with Python).
- Internet access only during installation (PyPI). The application runs fully offline afterwards.

## Local setup

### Prepare the app and configure `.env`

Using PowerShell or Command Prompt, change to the project directory and prepare Python dependencies and `.env`.

PowerShell:

```powershell
Set-Location <installation folder>
.\scripts\setup.ps1 -PrepareOnly
```

Command Prompt:

```bat
cd /d <installation folder>
scripts\setup.bat -PrepareOnly
```

If `.env` does not exist, setup copies `.env.example`. Edit `.env` and set:

- A unique `SESSION_SECRET` of at least 32 random bytes.
- `DATABASE_PATH` (normally `./data.db`). Audit history is kept in this same database.

`.env` is local configuration and must not be committed.

### Start the database and app

Use the launcher rather than starting Uvicorn directly:

```powershell
.\scripts\run.ps1
```

The launcher checks schema/default-data readiness and starts the app. On a new empty database it
applies migrations and seeds the default roles and lookup data. Open the configured `APP_HOST` and `APP_PORT` address
(the default is http://127.0.0.1:8000). Stop the app with Ctrl+C.

The first database initialization in development now creates `admin` / `admin` and requires a password change at
first sign-in. Never use that credential outside development. The explicit development bootstrap command remains
available and is idempotent:

```powershell
.\.venv\Scripts\python.exe -m app.cli seed-dev-admin
```

### Launch with a clean database (admin only)

To start the app with an empty database containing only the required system defaults and the
development administrator account, run:

```powershell
.\scripts\clean-start.ps1
```

Or from Command Prompt:

```bat
scripts\clean-start.bat
```

The launcher:

1. Stops the app if it is already running on the configured port.
2. Backs up the current database to `backups/`.
3. Deletes and recreates `data.db`.
4. Seeds only roles, permissions, lookups, settings and the default team.
5. Ensures the development account **`admin` / `admin`** exists.
6. Starts the app with `scripts\run.ps1`.

The clean database contains **no demo users, projects, daily entries, RAID items or activity**.
Sign in with `admin` / `admin`. Development does not force a password change; change it under **Change password**.

The script asks for confirmation before deleting anything. It also refuses to stop a process on the
port unless that process looks like this app's Uvicorn server.

Options:

```powershell
.\scripts\clean-start.ps1 -Force       # skip the confirmation prompt
.\scripts\clean-start.ps1 -NoBackup    # do not back up the existing database
.\scripts\clean-start.ps1 -Force -NoBackup
```

To add the demo users, projects and two months of activity afterwards, run
`.\scripts\seed.ps1` while the app is stopped.

The app is bound to `127.0.0.1` by default. To allow colleagues to connect, set `APP_HOST` in `.env` to this
computer's corporate interface address and follow [Reaching the app from other VDIs](#reaching-the-app-from-other-vdis).

### Reaching the app from other VDIs

This development host is an Amazon WorkSpaces VDI. Windows Firewall is turned off on it by Group Policy, so no
firewall rule or administrator rights are needed here. Whether another VDI can connect depends on things that can't
be checked from inside this VDI:

1. **AWS network rules.** The WorkSpaces security group and network ACLs must allow inbound TCP 8000 from other VDIs.
   Many organizations block VDI-to-VDI traffic; ask the WorkSpaces/network team.
2. **Corporate segmentation and endpoint policy.** Routing between VDI subnets, or a CrowdStrike firewall policy, can
   block inbound connections.
3. **Availability.** The app runs in your signed-in session. If the WorkSpace auto-stops, restarts or you sign out,
   the app stops; start it again with the command above.
4. **Changing address.** The corporate address comes from DHCP and can change after a restart or rebuild. The host
   name also resolves to an unreachable WorkSpaces management address (`198.19.x.x`), so share the `10.x` address.
5. **Policy.** Running a network service on a VDI may need approval under Pfizer IT policy.

To test, ask a colleague on another VDI to open `http://<host corporate address>:8000/health`. A timeout means one of the
network blockers applies; a JSON response means sign-in will work. `ALLOWED_CLIENT_NETWORKS` (see below) further
restricts which addresses the app accepts.

> **Plain HTTP on the network.** This development setup does not provide TLS, so passwords travel unencrypted when
> colleagues connect. Use development-only passwords, never your corporate network password.

### Environment configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `production` enforces a strong `SESSION_SECRET`, secure cookies, and restricts a one-time Admin password to login/password-change until replaced |
| `DATABASE_PATH` | `./data.db` | SQLite operational database path |
| `BACKUP_DIR`, `BACKUP_RETENTION_DAYS` | `./backups`, `30` | Backup location and pruning |
| `ARCHIVE_DIR`, `ACTIVITY_RETENTION_DAYS` | `./archive`, `30` | Where old request activity is exported before removal, and how many days to keep |
| `ALLOWED_EMAIL_DOMAIN` | `pfizer.com` | Only addresses in this domain can register or sign in |
| `LOCKOUT_THRESHOLD`, `LOCKOUT_MINUTES` | `10`, `30` | Failed sign-ins before an account locks, and for how long |
| `LOGIN_IP_FAILURE_LIMIT`, `LOGIN_IP_WINDOW_MINUTES` | `60`, `15` | Failed sign-ins from one client IP before a temporary throttle |
| `SESSION_IDLE_TIMEOUT_MINUTES` | `60` | Inactivity before a signed-in session expires; absolute session age remains 12 hours |
| `DISPLAY_TIMEZONE` | `Asia/Kolkata` | Display time zone ("today", follow-up due times, lockout times) |
| `STANDARD_WORKDAY_HOURS` | `8` | Default standard capacity |
| `SESSION_SECRET` | — | ≥ 32 random bytes |
| `ALLOWED_CLIENT_NETWORKS` | — | Comma-separated CIDR allowlist, for example `10.0.0.0/8` |
| `MAX_REQUEST_BYTES`, `LOG_LEVEL` | — | Body limit, logging |

Business thresholds (capacity, health, risk bands, report limits) are edited in **Administration → Settings**.

### Accounts, roles and access

- **Register:** open **Register**, enter your full name, your `@pfizer.com` email, a password of at least 12
  characters, and the role you need. New accounts start as **Automation Engineer** and stay **pending** until the
  Admin activates them, confirming the role.
- **Sign in** with your email and password. Every failure says exactly what went wrong: unknown email, wrong
  password (with attempts left), locked account (with the unlock time), pending, rejected or deactivated account,
  expired page or session. After 10 failed attempts the account locks for 30 minutes.
- **Roles:** Automation Engineer (own work), Automation Lead (reviews the team's entries; manages project plans,
  progress and risks), Automation Manager (adds capacity, audit history and all projects), and **Admin** (users,
  roles, settings, backups, unlock and overrides). There is one Admin account and its role can't be assigned in the
  application. Nobody can review their own entries.
- **Forgotten password:** ask the Admin to issue a temporary password (shown once); you must change it at your next
  sign-in. If the Admin is locked out or forgets their password, run `reset-admin-password` or `unlock-user admin` on
  the host (below).
- Passwords are stored only as salted Argon2id hashes in the `user_credentials` table of the operational database. Sign-in is
  isolated in `app/auth` so that Azure AD can replace it in a later release.

Changes, sign-ins and request activity are recorded in `audit_events` and `request_logs` inside the application database (`DATABASE_PATH`)
and shown under **Audit History** (*Changes* and *Activity log* tabs). Static assets and `/health` are excluded from
request activity. Request activity older than 30 days is exported to `ARCHIVE_DIR` and removed daily; change history is
kept permanently.

### Development & demo seed data

For rich charts, dashboards, and Leave Tracker previews, run the standalone seed script (kept separate from `run.ps1` / `run.bat` so normal app startup stays clean):

```powershell
.\scripts\seed.ps1            # backs up data.db if present, migrates, and seeds 5 demo users + 12 projects + 2 months of weekday entries
.\scripts\seed.ps1 -Reset     # recreates a fresh DB first, then seeds demo data
.\scripts\seed.ps1 -CleanOnly # resets to system defaults; use .\scripts\clean-start.ps1 for a one-step admin-only clean launch
```

(Or use `scripts\seed.bat` from Command Prompt.)

Demo accounts (password **`Demo-Pass-123`**, immediate login):
- `admin` (Admin — 0 daily entries)
- `demo.manager@pfizer.com` (Automation Manager)
- `demo.lead@pfizer.com` (Automation Lead)
- `demo.eng1@pfizer.com`, `demo.eng2@pfizer.com` (Automation Engineers)

Legacy single-user helper commands remain available under `APP_ENV=development`:
- `.\.venv\Scripts\python.exe -m app.cli seed-dev-data` (single test account `anitkumar.sarkar@pfizer.com` + 2 projects)
- `.\.venv\Scripts\python.exe -m app.cli remove-sample-data --yes` (removes legacy test samples)

### Account commands (run on the host)

```text
.\.venv\Scripts\python.exe -m app.cli create-admin
.\.venv\Scripts\python.exe -m app.cli reset-admin-password
.\.venv\Scripts\python.exe -m app.cli unlock-user someone@pfizer.com
.\.venv\Scripts\python.exe -m app.cli create-user --email someone@pfizer.com --name "Full Name" --role engineer
```

Temporary passwords are printed once and must be changed at the first sign-in.

In **production**, `seed-dev-admin` is refused. An authorized operator on the production host runs `create-admin` instead; it prints a random one-time password. The service may start so the Admin can visit `/login` and `/account/password`, but that account is restricted to the password-change page until a new password is chosen. Self-registration never creates an Admin, and a second Admin cannot be assigned.

## Database and migrations

```text
.\.venv\Scripts\python.exe -m app.cli init-db                     # alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current                     # show revision
.\.venv\Scripts\python.exe -m app.cli prune-activity --days 30    # archive and remove old request activity
.\.venv\Scripts\python.exe -m app.cli reset-dev --yes             # development only: recreate with defaults
```

## Tests and quality

Install the optional development and browser-test dependencies once:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,e2e]"
```

```text
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing --cov-fail-under=100  # all tests
.\.venv\Scripts\python.exe tools\check_no_ai.py
```

The backend suite enforces **100% line coverage for every `app/**/*.py` module**. The Playwright suite covers every
non-API UI route and records each flow in `tests/e2e/ui_coverage_manifest.json`; `test_ui_manifest_covers_every_ui_route`
fails if a new UI route is added without a manifest entry, and `test_ui_manifest_pages_load` opens every manifest page in a
real browser. Run `scripts\test.ps1` for the complete quality gate (lint, format, types, AI-prohibition check, demo seed script `scripts\seed.ps1`, full backend coverage and browser tests).

**Demo database reset is intentional:** `scripts\test.ps1` runs `scripts\seed.ps1 -Reset` by default, which **recreates `data.db`** and reseeds it with randomized demo users, projects and activity so dashboards and charts look realistic on every run. Pass `-SkipSeed` to keep your existing local database:

```powershell
.\scripts\test.ps1 -SkipSeed
```

Browser tests use Playwright (`pip install -e ".[dev,e2e]"` and then
`python -m playwright install chromium`). If Chromium downloads are blocked but Chrome or Edge is installed, run
`scripts/test.ps1 -BrowserChannel chrome` or `scripts/test.ps1 -BrowserChannel msedge`; the browser suite then uses
that installed browser.

## Backup and restore

```text
.\.venv\Scripts\python.exe -m app.cli backup
.\.venv\Scripts\python.exe -m app.cli restore .\backups\daily-tracker_YYYYMMDD_HHMMSS.db --yes
```

Stop the application before restoring.

Installations that still have a retired `audit.db` file (from before audit history moved into the application
database) merge it once, then delete it. The command is safe to re-run:

```text
.\.venv\Scripts\python.exe -m app.cli import-legacy-audit .\audit.db
``` `backup` uses SQLite's online backup API to create
`daily-tracker_YYYYMMDD_HHMMSS.db`, which includes all audit history. `restore` merges
audit records by event UID so append-only history is preserved. Schedule `app.cli backup` daily with Windows Task
Scheduler.

## Production considerations

If `APP_ENV=production` is used, set a unique `SESSION_SECRET`, serve over HTTPS (secure cookies are enforced), change
the Admin's temporary password, and restrict access to `.env`, `archive`, `backups`, and the SQLite `.db` files. Errors
show a reference id; stack traces only go to the log. See
[docs/production-deployment.md](docs/production-deployment.md) for the Windows NSSM and Task Scheduler runbooks,
[docs/security.md](docs/security.md) for the threat model and [docs/architecture.md](docs/architecture.md) for the
deployment topology.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `/health` returns `migrations: pending` | Stop the server and run `.\.venv\Scripts\python.exe -m app.cli init-db`. |
| "Change not saved" | Nothing was saved. Choose **Yes, try again** once the database is available. If the connection dropped instead, check the record before resubmitting. |
| "Your registration is waiting for Admin activation" | The Admin activates it under **Administration → Users → Pending**. |
| "Account locked until …" | Wait until the time shown, or ask the Admin to unlock it (`unlock-user` on the host). |
| Admin password lost | Run `reset-admin-password` on the host and sign in with the printed temporary password. |
| "The page expired" | Reload the page and submit again. |
| Colleagues can't open the app | See [Reaching the app from other VDIs](#reaching-the-app-from-other-vdis). |
| `database is locked` | Stop other processes using the `.db` file and retry. |
| Browser tests skipped | Install Playwright and Chromium (see above). |

## Known limitations

- Sign-in uses local passwords over plain HTTP in development; use HTTPS before production deployment.
- Self-registration has no email verification; the Admin confirms each registration before activating it.
- SQLite supports one writer at a time (mitigated with WAL mode and a 5-second busy timeout).
- The interactive Swagger UI is not served (it would require a CDN); the OpenAPI JSON is available.
- Daily backups are scheduled outside the application (Windows Task Scheduler).

## Documentation

[docs/index.md](docs/index.md) lists every design document. Start here: [quickstart.md](quickstart.md).
Guides: [user](docs/user-guide.md), [admin](docs/admin-guide.md), [production deployment](docs/production-deployment.md).
Dependencies and licenses: [docs/open-source-dependencies.md](docs/open-source-dependencies.md),
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

See [LICENSE](LICENSE). Publication and licensing remain subject to the owning organization's policies.


## Recent Architectural & Feature Updates

- **Admin Team Management (`/admin/teams`):** Create/edit teams, assign managers, and toggle active status (`admin.users`).
- **Bulk Lead Review (`POST /dashboard/team/bulk-review`):** Batch-mark `submitted` team entries as `reviewed` (`entry.review`).
- **Security & Integrity Hardening:** Enforced `entry.view` scope on `/entries/{id}` and `/comments/daily_entry/{id}`, restricted project archiving in `project_update` to `project.archive`, made `GET /projects/progress` strictly read-only, restored `save_project` onboarding baseline fields, and fixed ECharts dark-slate palette and Y-axis label clipping.

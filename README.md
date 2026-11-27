# Daily Tracker

An offline, browser-based application for recording engineers' daily activity, capacity, test execution, project
progress, project health, risks, blockers, dependencies and action items — with search, dashboards, CSV export and a
full audit trail.

The application is deterministic: every figure comes from documented formulas, SQL queries and configurable
thresholds. It contains **no AI, LLM, machine-learning, embedding, vector-search or semantic-search functionality**,
and `tools/check_no_ai.py` (run as part of the test suite) fails the build if any is introduced.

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
- **Project Search and Progress** — onboarding details, team, effort by engineer/activity/week, test metrics by
  category, pass/fail and defect trends, RAID, overdue milestones, health history; ten accessible charts.
- **Dashboards** — personal, and lead/manager (submission status, missing entries, utilization, capacity exceptions,
  project allocation, health, at-risk projects, blockers, pending reviews, overdue actions, test volume and rates,
  planned vs actual) with deterministic template-based summaries.
- **CSV exports** — ten datasets ([data dictionary](docs/csv-data-dictionary.md)).
- **Accounts and administration** — `@pfizer.com` registration with Admin activation, Argon2id-hashed passwords,
  lockout and temporary passwords; users, teams, role grants, lookup values, settings, backups; read-only audit
  history.
- **JSON API** — `/api/v1` with Pydantic schemas; OpenAPI document at `/api/openapi.json`.

## Architecture

FastAPI + Jinja2 server-rendered pages with HTMX, Bootstrap 5, Bootstrap Icons and Apache ECharts (all served from
`app/static/vendor`, no CDN); SQLAlchemy 2 + Alembic on SQLite (`data.db`, WAL, foreign keys on). See
[docs/architecture.md](docs/architecture.md).

```
app/        main.py · config.py · database.py · cli.py
            api/ (JSON API) · routes/ (pages, HTMX partials) · schemas/ · services/ · calculations/
            permissions/ · models/ · domain/ · utils/ · templates/ · static/
alembic/    migrations          tests/   unit · integration · e2e
docs/       design and guides   tools/   check_no_ai.py      scripts/  setup · run · test · backup · restore
```

## Prerequisites

- Windows 10/11 (other OSes work with equivalent commands), Python 3.12 or newer.
- Internet access only during installation (PyPI). The application runs fully offline afterwards.

## Local setup

Use Command Prompt or an interactive PowerShell terminal. No PowerShell scripts are needed. First, change to the
project directory:

```cmd
cd /d C:\dev\daily-tracker
```

In PowerShell use `Set-Location C:\dev\daily-tracker` instead. For first-time installation:

```text
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create `.env` only if it does not already exist. In Command Prompt:

```cmd
if not exist .env copy .env.example .env
```

In PowerShell:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set a unique `SESSION_SECRET` in `.env`. Stop any running server before upgrading an existing database, then run these
commands in either terminal:

```text
.\.venv\Scripts\python.exe -m app.cli init-db
.\.venv\Scripts\python.exe -m app.cli seed
.\.venv\Scripts\python.exe -m app.cli check-db
.\.venv\Scripts\python.exe -m app.cli seed-dev-admin
```

`seed` creates roles, permissions, lookups, settings and the default team; it never creates users. Upgrading to a
newer permission catalogue resets customised built-in role grants to the defaults once. **Development only:**
`seed-dev-admin` pre-registers the convenient `admin` / `admin` account and marks it for an immediate password change
at first sign-in. Never use this credential in production or expose the app to other VDIs before changing it.

For subsequent starts, run `check-db`; if it reports pending migrations or missing default data, run `init-db` and
`seed` again.

### Starting the server

Only on this computer:

```text
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Then open http://127.0.0.1:8000. To let colleagues on the corporate network connect, bind to this machine's corporate
address instead (find it with `ipconfig`; on the development VDI it is `10.117.62.119` at the time of writing):

```text
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 10.117.62.119 --port 8000 --no-proxy-headers
```

and open `http://10.117.62.119:8000`. Stop the server with Ctrl+C.

> **Plain HTTP on the network.** No certificate is available for this development set-up, so passwords travel
> unencrypted on the network. Use development-only passwords, never your Pfizer network password. Production will use
> Azure AD sign-in instead.

### Reaching the app from other VDIs

This development host is an Amazon WorkSpaces VDI. Windows Firewall is turned off on it by Group Policy, so no
firewall rule or administrator rights are needed here. Whether another VDI can connect depends on things that can't
be checked from inside this VDI:

1. **AWS network rules.** The WorkSpaces security group and network ACLs must allow inbound TCP 8000 from other VDIs.
   Many organisations block VDI-to-VDI traffic; ask the WorkSpaces/network team.
2. **Corporate segmentation and endpoint policy.** Routing between VDI subnets, or a CrowdStrike firewall policy, can
   block inbound connections.
3. **Availability.** The app runs in your signed-in session. If the WorkSpace auto-stops, restarts or you sign out,
   the app stops; start it again with the command above.
4. **Changing address.** The corporate address comes from DHCP and can change after a restart or rebuild. The host
   name also resolves to an unreachable WorkSpaces management address (`198.19.x.x`), so share the `10.x` address.
5. **Policy.** Running a network service on a VDI may need approval under Pfizer IT policy.

To test, ask a colleague on another VDI to open `http://10.117.62.119:8000/health`. A timeout means one of the
network blockers applies; a JSON response means sign-in will work. `ALLOWED_CLIENT_NETWORKS` (see below) further
restricts which addresses the app accepts.

### Environment configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `production` enforces a strong `SESSION_SECRET`, secure cookies, and restricts a one-time Admin password to login/password-change until replaced |
| `DATABASE_PATH` | `./data.db` | SQLite database file (data, credentials and audit history) |
| `AUDIT_DATABASE_PATH` | `./audit.db` | Read-only archive imported once when upgrading from the former separate audit database |
| `BACKUP_DIR`, `BACKUP_RETENTION_DAYS` | `./backups`, `30` | Backup location and pruning |
| `ARCHIVE_DIR`, `ACTIVITY_RETENTION_DAYS` | `./archive`, `30` | Where old request activity is exported before removal, and how many days to keep |
| `ALLOWED_EMAIL_DOMAIN` | `pfizer.com` | Only addresses in this domain can register or sign in |
| `LOCKOUT_THRESHOLD`, `LOCKOUT_MINUTES` | `10`, `30` | Failed sign-ins before an account locks, and for how long |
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
- Passwords are stored only as salted Argon2id hashes in the `user_credentials` table of `data.db`. Sign-in is
  isolated in `app/auth` so that Azure AD can replace it in a later release.

Changes, sign-ins and request activity are recorded in `data.db` and shown under **Audit History** (*Changes* and
*Activity log* tabs). Static assets and `/health` are excluded from request activity. Changes and their audit events
commit together; if the database rejects either, nothing is saved and the app offers to try again. Request activity
older than 30 days is exported to `ARCHIVE_DIR` and removed daily; change history is kept permanently.

### Development test data

```text
.\.venv\Scripts\python.exe -m app.cli seed-dev-data
```

Creates the test account **anitkumar.sarkar@pfizer.com** (Automation Engineer) with a one-time temporary password,
plus two projects (LIMS-UPG and CDP-API), last week's daily entries (four submitted, one draft), UI and API test
metrics, a failed-test follow-up and a risk. It also creates the Admin account if it doesn't exist. To remove the
original sample users and projects (John, Validation Lead, Team Manager, P1, P2…) from an existing database, run
`.\.venv\Scripts\python.exe -m app.cli remove-sample-data --yes`; it takes a backup first and keeps audit history.
Both commands only run when `APP_ENV=development`.

### Account commands (run on the host)

```text
.\.venv\Scripts\python.exe -m app.cli create-admin
.\.venv\Scripts\python.exe -m app.cli reset-admin-password
.\.venv\Scripts\python.exe -m app.cli unlock-user someone@pfizer.com
.\.venv\Scripts\python.exe -m app.cli create-user --email someone@pfizer.com --name "Full Name" --role engineer
```

Temporary passwords are printed once and must be changed at the first sign-in.

In **production**, `seed-dev-admin` is refused. An authorised operator on the production host runs `create-admin` instead; it prints a random one-time password. The service may start so the Admin can visit `/login` and `/account/password`, but that account is restricted to the password-change page until a new password is chosen. Self-registration never creates an Admin, and a second Admin cannot be assigned.

## Database and migrations

```text
.\.venv\Scripts\python.exe -m app.cli init-db                     # alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current                     # show revision
.\.venv\Scripts\python.exe -m app.cli prune-activity --days 30    # archive and remove old request activity
.\.venv\Scripts\python.exe -m app.cli reset-dev --yes             # development only: recreate with defaults
```

## Tests and quality

```text
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe -m pytest  # all tests
.\.venv\Scripts\python.exe tools\check_no_ai.py
```

Browser tests use Playwright (`pip install -r requirements-dev.txt` then
`python -m playwright install chromium`); they are skipped automatically when Playwright is unavailable.

## Backup and restore

```text
.\.venv\Scripts\python.exe -m app.cli backup
.\.venv\Scripts\python.exe -m app.cli restore .\backups\daily-tracker_YYYYMMDD_HHMMSS.db --yes
```

Stop the application before restoring. Restore verifies and stages the backup, saves a `pre-restore` backup, merges
current audit history and keeps record IDs from being reused before replacing `data.db`. Schedule the direct
`app.cli backup` command daily with Windows Task Scheduler.

## Production and Azure AD

Production is planned on SQL Server with Azure AD (Microsoft Entra ID) sign-in, which will replace the local password
module in `app/auth`. Until then, if `APP_ENV=production` is used: set a unique `SESSION_SECRET`, serve over HTTPS
(secure cookies are enforced), change the Admin's temporary password before starting, and restrict NTFS permissions
on `data.db`, the archived `audit.db`, `archive` and `backups`. Errors show a reference id; stack traces only go to
the log. See [docs/security.md](docs/security.md) and the migration notes in [docs/architecture.md](docs/architecture.md).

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
| `database is locked` | Only one Uvicorn worker is supported; stop other processes using `data.db`. |
| Backup fails with "used by another process" | Close tools holding `data.db` open (e.g. a DB browser) and retry. |
| Browser tests skipped | Install Playwright and Chromium (see above). |

## Known limitations

- Sign-in uses local passwords over plain HTTP in development; Azure AD and HTTPS are planned for production.
- Self-registration has no email verification; the Admin confirms each registration before activating it.
- SQLite supports one writer at a time: run a single Uvicorn worker. Migration notes for SQL Server are in
  [docs/architecture.md](docs/architecture.md).
- The interactive Swagger UI is not served (it would require a CDN); the OpenAPI JSON is available.
- Daily backups are scheduled outside the application (Windows Task Scheduler).

## Documentation

[docs/index.md](docs/index.md) lists every design document. Guides: [user](docs/user-guide.md),
[admin](docs/admin-guide.md). Dependencies and licences: [docs/open-source-dependencies.md](docs/open-source-dependencies.md),
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Licence

See [LICENSE](LICENSE). Publication and licensing remain subject to the owning organisation's policies.

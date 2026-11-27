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
`app/static/vendor`, no CDN); SQLAlchemy 2 + Alembic with MySQL Community for operational, audit, and request-history
data (SQLite remains available when `DATABASE_URL` is blank). See [docs/architecture.md](docs/architecture.md).

```
app/        main.py · config.py · database.py · cli.py
            api/ (JSON API) · routes/ (pages, HTMX partials) · schemas/ · services/ · calculations/
            permissions/ · models/ · domain/ · utils/ · templates/ · static/
alembic/    migrations          tests/   unit · integration · e2e
docs/       design and guides   tools/   check_no_ai.py      scripts/  setup · run · test · backup · restore
```

## Prerequisites

- Windows 10/11, Python 3.12 or 3.13, and MySQL Community Server 8.4 LTS for the MySQL setup.
- Internet access only during installation (PyPI). The application runs fully offline afterwards.

## Local setup

### Install and configure MySQL

Install MySQL Community Server on the same Windows computer as the app. The MySQL 8.4 Windows MSI also installs
MySQL Configurator; the official [Windows installation guide](https://dev.mysql.com/doc/refman/8.4/en/windows-installation.html)
describes both. MySQL 8.4 requires the Microsoft Visual C++ 2019 Redistributable.

1. Download the **MySQL Community Server 8.4 MSI** from [MySQL Downloads](https://dev.mysql.com/downloads/mysql/)
   and run the installer. Use MySQL Configurator to configure a standalone development server.
2. Enable TCP/IP on port **3306**. Configure it as a Windows service named **MySQL84** and select automatic start
   with Windows. Set a strong administrator password and finish the configuration.
3. Create an application account and a separate migration account from MySQL Workbench or the MySQL command-line
   client. Replace the example passwords before running these statements:

   ```sql
   CREATE DATABASE daily_tracker
     CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
   CREATE USER 'daily_tracker_app'@'127.0.0.1' IDENTIFIED BY 'replace-with-a-strong-password';
   GRANT SELECT, INSERT, UPDATE, DELETE ON daily_tracker.*
     TO 'daily_tracker_app'@'127.0.0.1';
   CREATE USER 'daily_tracker_migrator'@'127.0.0.1' IDENTIFIED BY 'replace-with-another-strong-password';
   GRANT ALL PRIVILEGES ON daily_tracker.*
     TO 'daily_tracker_migrator'@'127.0.0.1';
   ```

   The application account is used by the running app. The migration account is used for schema changes and restore.
   Do not grant the application account DDL privileges. If MySQL Configurator chose another service name, pass it to
   `run.ps1` as described below.

### Prepare the app and configure `.env`

In PowerShell, change to the project directory and prepare Python dependencies and `.env`:

```powershell
Set-Location C:\dev\daily-tracker
.\scripts\setup.ps1 -PrepareOnly
```

If `.env` does not exist, setup copies `.env.example`. Edit `.env` and set:

- `DATABASE_URL` to the `daily_tracker_app` account.
- `DATABASE_MIGRATION_URL` to the `daily_tracker_migrator` account.
- A unique `SESSION_SECRET` of at least 32 random bytes.
- `AUDIT_DATABASE_PATH` if using SQLite fallback mode (normally `./audit.db`).

For example, keep the URL structure in `.env.example` and replace each password with its URL-encoded value. Characters
such as `@`, `:`, `/`, `%`, and `#` must be percent-encoded in a URL password. `.env` is local configuration and must
not be committed.

`DATABASE_PATH` identifies the SQLite operational file when `DATABASE_URL` is blank, and is also the default source
path for the one-time SQLite importer. With MySQL configured, operational records, credentials, audit events, and
request activity live in MySQL; `AUDIT_DATABASE_PATH` is used only in SQLite fallback mode.

### Start the database and app

Use the launcher rather than starting Uvicorn directly:

```powershell
.\scripts\run.ps1
```

The launcher checks the MySQL service, attempts to start it if stopped, waits up to 30 seconds for a successful
database connection, checks schema/default-data readiness, and only then starts the app. On a new empty database it
applies migrations and seeds the default roles and lookup data. Open the configured `APP_HOST` and `APP_PORT` address
(the default is http://127.0.0.1:8000). Stop the app with Ctrl+C.

For a new development database, create the convenient Admin account after the first startup:

```powershell
.\.venv\Scripts\python.exe -m app.cli seed-dev-admin
```

It creates `admin` / `admin` and requires a password change at first sign-in. Never use that credential outside
development.

Starting a Windows service can require elevated rights. `run.ps1` does not elevate itself. If it cannot start MySQL,
open PowerShell as an administrator or use **Services** to start the service, then run the launcher again. To use a
different service name or wait longer:

```powershell
.\scripts\run.ps1 -MySqlServiceName "MySQL84" -MySqlStartTimeoutSeconds 60
```

The app is bound to `127.0.0.1` by default. To allow colleagues to connect, set `APP_HOST` in `.env` to this
computer's corporate interface address and follow [Reaching the app from other VDIs](#reaching-the-app-from-other-vdis).
Starting Uvicorn directly bypasses the service and connection preflight.

### Migrate an existing SQLite installation

Stop the app and leave `.env` configured for SQLite for the source-upgrade step. Make a backup before changing the
database configuration:

```powershell
.\.venv\Scripts\python.exe -m app.cli backup
.\.venv\Scripts\python.exe -m app.cli init-db
```

The SQLite migration command upgrades the source schema to the current revision; the backup includes both the
operational database and its SQLite audit companion. Install/configure MySQL and create the database and accounts
above. Then update `DATABASE_URL` and `DATABASE_MIGRATION_URL` in `.env` and run:

```powershell
.\.venv\Scripts\python.exe -m app.cli check-db-connection
.\.venv\Scripts\python.exe -m app.cli init-db
.\.venv\Scripts\python.exe -m app.cli import-sqlite --source .\data.db
.\.venv\Scripts\python.exe -m app.cli seed
.\.venv\Scripts\python.exe -m app.cli check-db
```

`import-sqlite` reads its source without modifying it, preserves operational IDs and password hashes, and refuses a
MySQL target that already contains operational rows. Run the import before `run.ps1`; otherwise its first-run setup
will seed the empty target and the importer will correctly refuse to merge into that non-empty database. In MySQL mode,
audit and request tables live in the MySQL database itself (note that `import-sqlite` imports operational tables only).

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

> **Plain HTTP on the network.** This development setup does not provide TLS, so passwords travel unencrypted when
> colleagues connect. Use development-only passwords, never your corporate network password. The MySQL migration
> does not change the app's local password sign-in.

### Environment configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `production` enforces a strong `SESSION_SECRET`, secure cookies, and restricts a one-time Admin password to login/password-change until replaced |
| `DATABASE_URL` | MySQL Community URL in `.env.example`; blank uses SQLite | Operational database connection; use `mysql+pymysql`, `utf8mb4`, and the least-privilege application account |
| `DATABASE_MIGRATION_URL` | blank (uses `DATABASE_URL`) | Optional separate MySQL account used for schema migrations and restore; recommended for DDL separation |
| `DATABASE_PATH` | `./data.db` | SQLite operational database path when `DATABASE_URL` is blank; otherwise the default SQLite source path for `import-sqlite` |
| `AUDIT_DATABASE_PATH` | `./audit.db` | Local SQLite audit file used only in SQLite fallback mode |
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

Changes, sign-ins and request activity are recorded in `audit_events` and `request_logs` inside the configured
database (MySQL in the standard setup; `AUDIT_DATABASE_PATH` in SQLite fallback mode) and shown under **Audit History**
(*Changes* and *Activity log* tabs). Static assets and `/health` are excluded from request activity. In MySQL mode,
change events commit in the same InnoDB transaction as the operational change. Request activity older than 30 days is
exported to `ARCHIVE_DIR` and removed daily; change history is kept permanently.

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
.\.venv\Scripts\python.exe -m app.cli check-db-connection        # SELECT 1 against DATABASE_URL
.\.venv\Scripts\python.exe -m app.cli init-db                     # alembic upgrade head (migration URL if configured)
.\.venv\Scripts\python.exe -m app.cli import-sqlite --source .\data.db  # one-time operational import to MySQL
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
.\.venv\Scripts\python.exe -m pytest  # all tests
.\.venv\Scripts\python.exe tools\check_no_ai.py
```

Browser tests use Playwright (`pip install -e ".[dev,e2e]"` and then
`python -m playwright install chromium`). If Chromium downloads are blocked but Chrome or Edge is installed, run
`scripts/test.ps1 -BrowserChannel chrome` or `scripts/test.ps1 -BrowserChannel msedge`; the browser suite then uses
that installed browser.

## Backup and restore

```text
.\.venv\Scripts\python.exe -m app.cli backup
.\.venv\Scripts\python.exe -m app.cli restore .\backups\daily-tracker_YYYYMMDD_HHMMSS.sql --yes
```

Stop the application before restoring. For MySQL, `backup` calls `mysqldump` with a single consistent transaction
to create `daily-tracker_YYYYMMDD_HHMMSS.sql` (which includes operational, audit, and request tables); `restore` calls
the MySQL client and uses `DATABASE_MIGRATION_URL` when configured. MySQL's `mysqldump.exe` and `mysql.exe` must be on
`PATH` or in the standard MySQL Server 8.4 `bin` directory. SQLite mode uses SQLite's online backup API with a
matching `daily-tracker-audit_*.db` snapshot and merges audit records by event UID on restore. Schedule
`app.cli backup` daily with Windows Task Scheduler.

## Production considerations

The MySQL migration retains local password sign-in; it does not add SSO or MFA. If `APP_ENV=production` is used, set
a unique `SESSION_SECRET`, serve over HTTPS (secure cookies are enforced), change the Admin's temporary password,
and restrict access to `.env` (MySQL credentials), `archive`, `backups`, and any SQLite files. Errors show a reference id;
stack traces only go to the log. See [docs/security.md](docs/security.md) and
[docs/architecture.md](docs/architecture.md).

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
| MySQL service was not found | Install/configure MySQL Community Server 8.4 as a Windows service or pass `-MySqlServiceName` to `run.ps1`. |
| MySQL would not start | Start it from **Services** or run `Start-Service -Name MySQL84` in an elevated PowerShell window. Check the MySQL `.err` log if the service stops again. |
| Database connection fails | Check `DATABASE_URL`, database/user/password, TCP port 3306, and that the MySQL service accepts TCP connections. Do not paste the URL into logs or tickets because it contains credentials. |
| MySQL migration fails with permission denied | Set `DATABASE_MIGRATION_URL` to the schema-migration account and rerun `init-db`. |
| `database is locked` | In SQLite mode, stop other processes using the operational or audit `.db` file and retry. |
| MySQL backup/restore cannot find a client | Add the MySQL Server `bin` folder to `PATH` or install MySQL Community Server 8.4. |
| Browser tests skipped | Install Playwright and Chromium (see above). |

## Known limitations

- Sign-in uses local passwords over plain HTTP in development; use HTTPS before production deployment.
- Self-registration has no email verification; the Admin confirms each registration before activating it.
- SQLite supports one writer at a time; MySQL is the selected database for operational, audit, and request-history
  data in this migration (SQLite remains a development fallback).
- The interactive Swagger UI is not served (it would require a CDN); the OpenAPI JSON is available.
- Daily backups are scheduled outside the application (Windows Task Scheduler).

## Documentation

[docs/index.md](docs/index.md) lists every design document. Guides: [user](docs/user-guide.md),
[admin](docs/admin-guide.md). Dependencies and licences: [docs/open-source-dependencies.md](docs/open-source-dependencies.md),
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Licence

See [LICENSE](LICENSE). Publication and licensing remain subject to the owning organisation's policies.

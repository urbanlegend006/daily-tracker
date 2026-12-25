# Daily Tracker

An offline, browser-based application for recording engineers' daily activity, capacity, test execution, project
progress, project health, risks, blockers, dependencies and action items — with search, dashboards, CSV export and a
full audit trail.

Every number in Daily Tracker is deterministic: KPIs come from documented formulas, parameterized SQL queries, and
Admin-configured thresholds. The codebase contains **no AI, LLM, machine-learning, embedding, vector-search or
semantic-search functionality**, and `tools/check_no_ai.py` (enforced by the test suite) fails the build if any is
introduced.

- **New user?** Start with [First 5 minutes in the app](#first-5-minutes-in-the-app) or the full [User Guide](./docs/user-guide.md).
- **Running locally?** See [Start the app locally](#start-the-app-locally) or the one-page [Quickstart](./docs/quickstart.md).
- **Admin or operator?** See the [Admin Guide](./docs/admin-guide.md) and [Production Deployment Runbook](./docs/production-deployment.md).

## Contents

- [Start the app locally](#start-the-app-locally)
- [First 5 minutes in the app](#first-5-minutes-in-the-app)
- [Features](#features)
- [Roles and access](#roles-and-access)
- [Configuration (`.env` and Admin Settings)](#configuration-env-and-admin-settings)
- [Reaching the app from other VDIs](#reaching-the-app-from-other-vdis)
- [Architecture](#architecture)
- [Host CLI, backup and restore](#host-cli-backup-and-restore)
- [Tests and quality gate](#tests-and-quality-gate)
- [Troubleshooting and known limitations](#troubleshooting-and-known-limitations)
- [Documentation](#documentation)

---

## Start the app locally

**Prerequisites:** Windows 10/11 (or Windows Server) and **Python 3.12 or 3.13** (SQLite ≥ 3.35 is bundled with
Python). Internet access is only needed once to install dependencies; afterwards the app runs completely offline.

> Every PowerShell script in `scripts\` has a matching `.bat` wrapper for Command Prompt (for example `scripts\run.bat`
> or `scripts\test.bat -SkipBrowser`), so you never need to change system PowerShell execution policies. Do **not** copy
> an existing `.venv` or `__pycache__` folder between machines — let setup create `.venv` locally.

### 1. Copy the folder and run Setup (first time)

```powershell
Set-Location "C:\dev\daily-tracker"
.\scripts\setup.ps1          # or scripts\setup.bat
```

This creates `.venv`, installs pinned dependencies from `requirements.txt`, copies `.env.example` to `.env` if missing,
runs database migrations, and seeds default roles, lookups, settings, and the development `admin` account.

### 2. Choose how to launch

| Goal | PowerShell / Cmd | Sign-in credentials |
|---|---|---|
| **Start with your current data** | `.\scripts\run.ps1` (`scripts\run.bat`) | Your existing users (or `admin` / `admin` on a fresh DB, prompting a password change on first login) |
| **Explore with realistic demo data** *(5 users, 12 projects, ~60 days of history)* | `.\scripts\seed.ps1` then `.\scripts\run.ps1` | Password **`Demo-Pass-123`** (no password change prompt) for `demo.eng1@pfizer.com`, `demo.eng2@pfizer.com`, `demo.lead@pfizer.com`, `demo.manager@pfizer.com`; **`admin`** / **`admin`** for the dev Admin account |
| **Wipe & start clean (Admin only)** *(backs up `data.db` first)* | `.\scripts\clean-start.ps1` | `admin` / `admin` (prompts you to choose a new password on first login) |

Open **http://127.0.0.1:8000** in your browser. Press `Ctrl+C` in the terminal to stop the server.

> **Shortcut:** Running `.\scripts\run.ps1` on a fresh checkout automatically creates `.venv`, `.env`, and `data.db`
> when missing, so you can launch with a single command. Before letting colleagues connect over the network, set a
> unique 32+ character `SESSION_SECRET` in `.env`.

---

## First 5 minutes in the app

### Step 1: Sign in or register

- **Already have an account (or trying demo mode)?** Sign in on `/login` with your email (or username `admin`) and password.
- **New team member?** Click **Register for an account** (`/register`), enter your full name, your `@pfizer.com` email,
  a password (12+ characters, not equal to your email, and never your corporate Windows password), and the role you
  need. An Admin activates your account under **Administration → Users → Pending** before your first sign-in.
- **Forgot your password?** Click **Request a reset** (`/forgot-password`) on the sign-in page to submit a request to
  your Admin, who issues a one-time temporary password you replace on your next sign-in.

### Step 2: Finish the Dashboard Getting Started checklist

When you land on **Dashboard** (`/`), a **Getting Started** checklist tracks four quick setup steps until complete:

1. Add your phone/contact details under **My Profile** (`/account/profile`, from the bottom-left user menu).
2. Save your first daily entry draft.
3. Submit your first daily entry.
4. Plan an upcoming day off (optional check-off) in **Leave Tracker** (`/leaves`).

### Step 3: Log your workday cleanly

1. Open **New Daily Entry** (`/entries/new`) or click **Start today's entry** on the Dashboard:
   - **Don't retype yesterday:** Use **Copy previous entry** or **Repeat same weekday last week** at the top of the
     form to pre-fill projects, phases, workstreams, and metric shells (hours and counts reset to `0` so you review
     every figure).
   - **Leave & holidays prefill automatically:** Entries created on your planned leave days or organization holidays
     pre-fill leave/holiday hours so available capacity adjusts immediately.
   - **Project work & Test metrics:** Add one section per project (all active projects are accessible by default, grouped with your assigned projects first). Picking a testing activity opens the **Test metrics** panel automatically—always record **Manual** and **Automated** metrics as separate groups (and **UI** / **API** separately).
   - **Live Calculated totals:** The right-hand card asks the server to recompute hours, capacity utilization, overtime, unaccounted time, rates, and submission blockers as you type.
2. Save as **Draft** anytime (unsaved-change prompts prevent accidental data loss), or **Submit entry** once complete. Each entry and task receives an immutable database ID (`DE-000001` / `WT-000001`) you can copy and search directly.
3. On the submitted entry page, work items are grouped by project (single project expanded, multiple projects collapsed by default with **Expand all / Collapse all**), displaying clean work & test-metric tables, per-project subtotals, and an all-projects totals bar at the bottom.
4. Open **My Daily Activity → Week view** (`/entries?week=today`) to scan your whole week in one grid and submit any remaining Draft/Returned entries together with **Submit week**.
5. If a metric group records test failures, click **Follow-up** on the saved entry to track root cause, owner, and due time.

### Step 4: Search, review, and monitor

- **Find past work:** Use **Activity Search** (`/search/activity`) to search directly by entry/task ID (`DE-000001`,
  `WT-000001`, or numeric ID) or filter by date range, project, engineer, team, status, keyword (`q`), risk/blocker/follow-up
  flags, expand any row inline, or click **Save filter** / **Load saved** to keep your favorite presets in the browser.
- **Review as a Lead or Manager:** Switch to the **Team & Portfolio** tab on `/` to review team submission completeness,
  missing entries, capacity exceptions, at-risk projects, and batch-mark `submitted` entries as `reviewed` using the
  **Pending reviews** checkboxes (`Bulk review`).
- **Deep-dive a project:** Use **Project Dashboard** (`/projects/progress`) for grouped delivery, quality, and
  governance charts — each with an `(i)` info tooltip explaining the formula — including the **Estimated vs. Actual
  Effort & Daily Burn** combo chart (RAG-colored line: Green ≤ +10%, Amber +10% to +15%, Red > +15% vs. estimated
  effort to date; clearly marked *not evaluated* when no estimate is set), plus one-click **Export progress CSV** /
  **Export project work CSV**.

---

## Features

- **Daily entries & Weekly view** — One entry per engineer per day; non-project time (leave, holiday, meetings,
  training, admin, support, other); unlimited project-work sections and test-metric groups (UI and API stored
  separately); lifecycle `Draft → Submitted → Reviewed → Locked` (with `Returned` and Admin unlock); copy previous /
  repeat last week; week grid & bulk week submit; never-submitted draft discard; live server-calculated totals;
  duplicate-submit and optimistic-concurrency guards.
- **Capacity and utilization** — Available capacity (`standard − leave − holiday`), productive hours (configurable by
  non-project category), capacity & allocation utilization, overtime (with required explanation above threshold), and
  unaccounted time.
- **Test metrics & follow-ups** — 17 non-negative counts per group, zero-denominator safe rates (`"Not applicable"` /
  `—`), client and server cross-field validation, and failed-test follow-ups with owner, due timestamp, and overdue
  badges.
- **Projects & onboarding templates** — Onboarding templates (*Standard automation*, *Computer system validation*,
  *Migration / platform cutover*), project creation requests (`/project-requests`) with Admin approval queue,
  assignments (overlap and allocation checks), editable phases, milestones (weights, dependencies, cycle checks),
  deliverables, status history, on-hold, and Admin archive/restore.
- **Progress and rule-based health** — Weighted-dimension or milestone progress snapshots, planned vs actual, effort and
  schedule variance, linear forecast completion, deterministic rule-based health with recorded triggers, and
  Admin-only progress/health overrides.
- **Risks, blockers, dependencies, action items (RAID)** — 5×5 probability × impact matrix, configurable severity
  bands, automatic blocker creation from blocked project work, overdue calculation, and "assigned to me" filters.
- **Search, dashboards & exports** — 17+ filters + keyword search (`q`) + browser-saved presets in Activity Search;
  **My Overview** and **Team & Portfolio** dashboards with bulk review, SLA age badges, **Team Leave Calendar**,
  **Capacity Forecast** (`/capacity/forecast`), in-app **Notifications** bell & inbox, deterministic template summaries,
  Light/Dark themes, and **10 CSV exports** ([data dictionary](./docs/csv-data-dictionary.md)).
- **Accounts, administration & JSON API** — `@pfizer.com` self-registration, self-service `/forgot-password` requests,
  `/roles/request` custom role requests, Argon2id passwords, IP & per-account lockout, users/teams/role-grants/lookups/
  work-calendar/settings/backup management, read-only audit & request logs, and `/api/v1` JSON API (authenticated
  OpenAPI schema at `/api/openapi.json`).

---

## Roles and access

| Role | What they can do |
|---|---|
| **Automation Engineer** | Manage own daily entries, leave plans, and follow-ups; view all active projects, raise RAID items and follow-ups on any active project without assignment approval, and view personal dashboard/reports. |
| **Automation Lead** | Everything Engineers can do, plus review/lock team entries (never their own), resolve follow-ups, onboard/edit assigned projects, record progress snapshots, recalculate health, and submit project creation requests. |
| **Automation Manager** | Portfolio-wide project/RAID visibility, Team & Portfolio dashboard, consolidated Team Leave Calendar, team capacity management (`/capacity`), role requests, and team audit history. *(Cannot override progress/health.)* |
| **Admin** *(single `admin` account)* | Activate/reject registrations, approve password & project requests, assign roles, manage teams/lookups/work-calendar/settings/backups, unlock entries, archive projects, and apply audited progress/health overrides. Cannot be requested or granted in-app. |

Full permission matrix: [docs/permissions.md](./docs/permissions.md).

---

## Configuration (`.env` and Admin Settings)

Infrastructure settings live in `.env` (copied from `.env.example`, never committed); business thresholds (workday
hours, increments, productive-hour flags, end-of-day cutoff, reportable statuses, health thresholds, risk bands, report
range limits) are configured in **Administration → Settings** and audited.

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `production` requires a strong `SESSION_SECRET`, sets `Secure` cookies (HTTPS), and restricts bootstrap Admins until they change their temporary password |
| `APP_HOST`, `APP_PORT` | `127.0.0.1`, `8000` | Server bind address and port (set `APP_HOST` to your corporate `10.x` IP to share on LAN) |
| `DATABASE_PATH` | `./data.db` | Single SQLite database holding operational data, `audit_events`, and `request_logs` |
| `BACKUP_DIR`, `BACKUP_RETENTION_DAYS` | `./backups`, `30` | Online SQLite backup directory and retention window |
| `ARCHIVE_DIR`, `ACTIVITY_RETENTION_DAYS` | `./archive`, `30` | JSON Lines archive location and retention days for `request_logs` (change history is permanent) |
| `ALLOWED_EMAIL_DOMAIN` | `pfizer.com` | Permitted email domain for registration and sign-in |
| `LOCKOUT_THRESHOLD`, `LOCKOUT_MINUTES` | `10`, `30` | Account lockout threshold and duration |
| `LOGIN_IP_FAILURE_LIMIT`, `LOGIN_IP_WINDOW_MINUTES` | `60`, `15` | Per-IP sign-in failure throttle window |
| `SESSION_IDLE_TIMEOUT_MINUTES` | `60` | Session inactivity timeout (absolute session age max 12 hours) |
| `DISPLAY_TIMEZONE` | `Asia/Kolkata` | Display time zone ("today", follow-up due times, lockout displays) |
| `STANDARD_WORKDAY_HOURS` | `8` | Default standard capacity |
| `SESSION_SECRET` | — | Signing secret (**≥ 32 random bytes** required in production) |
| `ALLOWED_CLIENT_NETWORKS` | — | Optional comma-separated CIDR allowlist (e.g. `10.0.0.0/8`) |
| `MAX_REQUEST_BYTES`, `LOG_LEVEL` | `1048576`, `INFO` | Request body size limit (bytes) and log level |

---

## Reaching the app from other VDIs

The app binds to `127.0.0.1` by default. To let colleagues connect, set `APP_HOST` in `.env` to this machine's
corporate `10.x` address (never share `.env` or use your corporate network password over development HTTP):

1. **AWS network rules:** WorkSpaces security groups and network ACLs must allow inbound TCP `8000` between VDIs.
2. **Segmentation / endpoint firewall:** Subnet routing or endpoint rules may block VDI-to-VDI traffic.
3. **Host session:** The foreground process stops if your VDI sleeps, restarts, or signs out. For always-on hosting, see [docs/production-deployment.md](./docs/production-deployment.md).
4. **DHCP & hostname:** Share your `10.x` IP (`ipconfig`), not the `198.19.x.x` management interface.

Ask a colleague to open `http://<corporate-ip>:8000/health` — getting `{"status":"ok"}` confirms network reachability.

---

## Architecture

FastAPI + Jinja2 server-rendered pages with locally vendored Bootstrap 5, Bootstrap Icons, HTMX, and Apache ECharts (no
CDN calls); SQLAlchemy 2 + Alembic over SQLite 3 (WAL mode, foreign keys, 20-second `PRAGMA busy_timeout`);
`GZipMiddleware(minimum_size=1024)` + `/static/*` middleware fast-path; eager batch loading (`selectinload`) on
dashboard and progress endpoints; and Argon2id passwords isolated in `app/auth`. See
[docs/architecture.md](./docs/architecture.md).

```text
app/        main.py · config.py · database.py · cli.py
            api/ (JSON API) · routes/ (pages, HTMX partials) · schemas/ · services/ · calculations/
            permissions/ · models/ · domain/ · utils/ · templates/ · static/
alembic/    migrations          tests/   unit · integration · e2e
docs/       design and guides   tools/   check_no_ai.py      scripts/  setup · run · clean-start · seed · test · backup · restore
```

---

## Host CLI, backup and restore

```powershell
# Schema & migrations
.\.venv\Scripts\python.exe -m app.cli init-db                     # alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current                     # show current revision

# Host account management
.\.venv\Scripts\python.exe -m app.cli create-admin                # production bootstrap (random one-time password)
.\.venv\Scripts\python.exe -m app.cli reset-admin-password        # new one-time password for admin
.\.venv\Scripts\python.exe -m app.cli seed-dev-admin              # dev only: admin/admin (forced change on 1st login)
.\.venv\Scripts\python.exe -m app.cli create-user --email someone@pfizer.com --name "Full Name" --role engineer
.\.venv\Scripts\python.exe -m app.cli unlock-user someone@pfizer.com

# Development demo & cleanup helpers (APP_ENV=development only)
.\.venv\Scripts\python.exe -m app.cli seed-demo                   # 5 demo users, 12 projects, ~60 days of activity
.\.venv\Scripts\python.exe -m app.cli seed-dev-data               # single test account + 2 projects
.\.venv\Scripts\python.exe -m app.cli remove-sample-data --yes    # remove legacy sample data
.\.venv\Scripts\python.exe -m app.cli reset-dev --yes             # wipe and recreate dev DB with defaults

# Backups, restore (stop the server first), and retention
.\.venv\Scripts\python.exe -m app.cli backup                      # online SQLite backup to backups\
.\.venv\Scripts\python.exe -m app.cli restore .\backups\daily-tracker_YYYYMMDD_HHMMSS.db --yes
.\.venv\Scripts\python.exe -m app.cli prune-activity --days 30    # archive and prune old request logs
.\.venv\Scripts\python.exe -m app.cli import-legacy-audit .\audit.db
```

`backup` uses SQLite's online backup API to write a snapshot containing both operational data and audit history;
`restore` merges audit records by event UID so append-only history is kept. An in-app daily scheduler (~02:00 local
time) also creates automatic backups, prunes old read notifications, and reassesses active project health; schedule
`app.cli backup` in Windows Task Scheduler as well for offline/host-level guarantees.

---

## Tests and quality gate

Install optional dev and browser-test dependencies once:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,e2e]"
.\.venv\Scripts\python.exe -m playwright install chromium
```

Run the full quality gate:

```powershell
.\scripts\test.ps1                # format + lint + mypy + no-AI check + seed -Reset + 100% backend coverage + Playwright & UI gates
.\scripts\test.ps1 -SkipSeed      # keep your existing data.db instead of resetting demo data
.\scripts\test.ps1 -SkipBrowser   # run static checks and backend coverage only
.\scripts\test.ps1 -BrowserChannel msedge   # or chrome, if Chromium download is blocked by proxy
```

Individual checks:

```powershell
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe tools\check_no_ai.py
.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing:skip-covered --cov-fail-under=100 --ignore-glob=tests/e2e/test_browser_*.py --ignore=tests/e2e/test_visual_regression.py --ignore=tests/e2e/test_ui_coverage_gate.py
```

Backend tests enforce **100% coverage across `app/`**, while `tests/e2e/test_browser_*.py`,
`test_visual_regression.py`, and `test_ui_coverage_gate.py` verify every non-API route, interactive workflow, WCAG AA
accessibility check (`axe-playwright-python`), and light/dark visual baselines.

---

## Troubleshooting and known limitations

### Troubleshooting

| Symptom | Fix |
|---|---|
| `/health` returns `503 {"status": "not_ready"}` | Stop the server and run `.\.venv\Scripts\python.exe -m app.cli init-db`. |
| "Change not saved" (503) | Nothing was written. Choose **Yes, try again** once the database is free (or verify the record before resubmitting if the connection dropped). |
| "Your registration is waiting for Admin activation" | Ask the Admin to activate the user under **Administration → Users → Pending**. |
| "Account locked until …" | Wait until the unlock time, or ask the Admin to unlock it (`unlock-user` on the host or **Users** screen). |
| Admin password lost | Run `.\.venv\Scripts\python.exe -m app.cli reset-admin-password` on the host and sign in with the printed one-time password. |
| "The page expired" | Reload the page and submit again (one-time form or CSRF token expired). |
| Colleagues can't connect | Verify `APP_HOST` is the `10.x` IP, `ALLOWED_CLIENT_NETWORKS` allows them, and see [Reaching the app from other VDIs](#reaching-the-app-from-other-vdis). |
| `database is locked` | Stop other processes holding `data.db` and retry. |
| Clean start refuses the port | Another non-app process already owns `APP_PORT`; stop it manually or update `APP_PORT` in `.env`. |
| Browser tests skipped | Install `pip install -e ".[dev,e2e]"` and run `playwright install chromium` (or pass `-BrowserChannel msedge`). |

### Known limitations

- Development uses local passwords over plain HTTP; deploy behind HTTPS before broader production use.
- Self-registration does not send verification emails; the Admin verifies and activates pending registrations manually.
- SQLite allows one writer at a time (mitigated with WAL mode, a 20-second busy timeout, and request-log retry backoff;
  one Uvicorn worker is the supported topology).
- Interactive Swagger UI / ReDoc HTML pages are disabled (they require a CDN); the OpenAPI JSON is served to signed-in
  users at `/api/openapi.json`.
- While the in-app scheduler creates a daily backup (~02:00 local time) when running, external scheduling (Windows Task
  Scheduler) is recommended for guaranteed backups regardless of app uptime.

---

## Documentation

- **Start here:** [Quickstart](./docs/quickstart.md) · [User Guide](./docs/user-guide.md) · [Admin Guide](./docs/admin-guide.md)
- **Operations & deployment:** [Local Operations](./docs/operations.md) · [Production Deployment](./docs/production-deployment.md) · [Security](./docs/security.md)
- **Design & specs:** [Documentation Index](./docs/index.md) · [Architecture](./docs/architecture.md) · [API & Route Overview](./docs/api-overview.md) · [Database Schema](./docs/database-schema.md) · [Business Rules](./docs/business-rules.md) · [KPI Definitions](./docs/kpi-definitions.md) · [CSV Data Dictionary](./docs/csv-data-dictionary.md) · [UI Specification](./docs/ui-specification.md) · [UI Design Language](./docs/ui-design-language.md) · [Test Strategy](./docs/test-strategy.md)
- **Dependencies & licenses:** [Open-Source Dependencies](./docs/open-source-dependencies.md) · [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md) · [LICENSE](./LICENSE)

## License

See [LICENSE](./LICENSE). Publication and licensing remain subject to the owning organization's policies.

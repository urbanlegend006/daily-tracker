# Assumptions

Single source of truth for assumptions and stakeholder decisions. Referenced by all design documents.
"SD" = stakeholder decision (confirmed in planning); "A" = documented assumption (non-blocking).

## Stakeholder decisions

| ID | Decision |
|---|---|
| SD-1 | **Email and password sign-in (interim).** IIS is unavailable, so users sign in with an `@pfizer.com` email and a password stored as an Argon2id hash in `user_credentials` (MySQL operational DB; SQLite fallback). Users self-register; the Admin activates them. Azure AD may replace this later. The session is kept in a signed, HTTP-only, SameSite=Lax cookie. |
| SD-2 | Role-based permissions are enforced centrally for the signed-in user. Roles: Automation Engineer, Automation Lead, Automation Manager and Admin. |
| SD-3 | Administrative and override actions are restricted to the single Admin account. Development has an explicit `admin` / `admin` bootstrap with forced first change; production has no default password and is bootstrapped by an authorised host operator with a random one-time password. |
| SD-4 | Every state-changing request is audited with acting user, UTC timestamp, client IP, truncated user agent and correlation ID in `audit_events` (same MySQL InnoDB database/transaction in MySQL mode, or SQLite audit store in SQLite fallback mode); request activity is kept 30 days, then archived to a file. |
| SD-5 | Teammates reach the app over plain HTTP on the corporate network (no certificate available); Uvicorn binds to the host's corporate address. Accepted for development only. |
| SD-6 | Activity on a project the engineer is not assigned to: **warn, allow save, flag**; a Lead/Manager/Admin must confirm the flag when reviewing the entry. |
| SD-7 | **Git is not used.** No Git commands, hooks, Git-based versioning or Git-dependent dependencies. Distribution is by folder copy/zip. |
| SD-8 | Daily database backup scheduled with Windows Task Scheduler (`python -m app.cli backup`, producing `.sql` via `mysqldump` in MySQL mode or `.db` + SQLite audit snapshot in SQLite mode) plus manual backup/restore commands and an Administration → Backups page. An in-application scheduler was not added. |
| SD-9 | Code and database live in `C:\dev\daily-tracker` (outside OneDrive). |
| SD-10 | Design (Phases 0–1) is reviewed by the stakeholder before implementation. |
| SD-11 | Exactly one Admin account has override and administration permissions. MySQL Community 8.4 is the selected operational database; local password sign-in remains unchanged for this migration. |

## Platform and environment

| ID | Assumption |
|---|---|
| A-1 | Host OS is Windows 10/11 (currently an Amazon WorkSpaces VDI); Python 3.12+ (3.13.7 present). IIS is not available. Node.js is not required. |
| A-2 | PyPI and the npm registry (for one-time download of vendored front-end assets) are reachable during installation only. |
| A-3 | MySQL Community Server 8.4 LTS is the Windows target for operational and audit data; SQLite ≥ 3.35 (bundled with Python 3.12+) remains as an optional local fallback. SQLite enables WAL, foreign keys, and a 5-second busy timeout. |
| A-4 | One application process (one Uvicorn worker) is the supported deployment until multi-worker behavior is validated. |
| A-5 | Playwright browser tests use the Playwright Chromium headless build (`python -m playwright install chromium`) and are skipped when Playwright is unavailable. |

## Data and time

| ID | Assumption |
|---|---|
| A-10 | Dates are stored as ISO `DATE`; timestamps stored as UTC (`DATETIME`, timezone-aware in Python). |
| A-11 | Display time zone is configurable, default `Asia/Kolkata`. "Today" for overdue logic is evaluated in the display time zone. |
| A-12 | Hours are stored as **integer minutes** and presented as decimal hours (2 dp). Entry increment default 0.25 h (configurable to any value that is a whole number of minutes). |
| A-13 | Percentages that are *inputs* (allocation, weights, progress, milestone %) are stored as integer **basis points** (1/100 of a percent) and presented with up to 2 dp. Calculated rates are never stored. |
| A-14 | Standard workday 8.0 h (configurable globally; per-user override on the user record; per-entry value captured at entry creation for history). |
| A-15 | Maximum recorded time per calendar day: 24 h (leave + holiday + all recorded hours). The `max_daily_hours` setting may lower this limit but never exceed 24 (also enforced by a DB CHECK at 1440 minutes). |
| A-16 | Overtime explanation required when overtime > 2.0 h (configurable). |
| A-17 | Productive non-project hours (configurable): meetings **yes**, support **yes**, training no, administrative no, other no. |
| A-18 | KPI/report calculations include only **reportable** daily-entry statuses: Submitted, Reviewed, Locked (configurable). Search can show all statuses the viewer may see. |
| A-19 | "End of day" for follow-up targets = 22:00 Asia/Kolkata (configurable). |
| A-20 | Business records are archived (soft-deleted) via `archived_at`/`archived_by`; submitted daily entries are never hard-deleted through normal screens. Only Draft entries that were never submitted may be discarded by their owner (audited "controlled delete"). |
| A-21 | One active daily entry per engineer per work date (MySQL generated active-date column and unique key; SQLite partial unique index). No versioning of entries; history via audit log. |

## Organisation

| ID | Assumption |
|---|---|
| A-30 | Initial deployment: one team of ~12 people; multiple teams supported. |
| A-31 | A user may hold several roles; effective permissions are the union. |
| A-32 | Lead/Manager "scope": members of teams they lead/manage **plus** projects where they are project manager, validation lead, engineering lead or assigned with a lead project role. |
| A-33 | Data stored is operational and non-confidential: names, work descriptions and metrics only. No patient, GxP-regulated, financial or personal-sensitive data should be entered (stated on the registration page and in the user guide). |

## Calculations

| ID | Assumption |
|---|---|
| A-40 | Rates with a zero denominator are *not applicable* (null), never 0, unless the KPI definition states otherwise. |
| A-41 | Rates are displayed with 1 decimal place using round-half-up; whole numbers are displayed without decimals (75 %, not 75.0 %). |
| A-42 | Progress dimensions are capped to [0, 100]. Metric-level rates (e.g. defect closure) may exceed 100 % and are shown as-is. |
| A-43 | Not-applicable progress dimensions are excluded and their weights re-normalised across applicable dimensions. |
| A-44 | Forecast completion uses linear extrapolation of actual progress over elapsed calendar days (deterministic arithmetic, not prediction modelling). |
| A-45 | Risk scoring: probability 1–5 × impact 1–5; severity bands Low 1–4, Medium 5–9, High 10–14, Critical 15–25 (configurable). |
| A-46 | Whether other VDIs can reach the app depends on AWS WorkSpaces security groups, network ACLs and corporate segmentation, which can't be checked from the host (see the README). |
| A-47 | Self-registration has no email verification; the Admin confirms each registration before activating it. |
| A-48 | "Overwrite" means the spec's project progress and project health overrides. Daily-entry changes continue through the audited return/unlock workflow; no direct database overwrite is available in normal application screens. |

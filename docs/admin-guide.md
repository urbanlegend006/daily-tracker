# Administrator Guide

## Responsibilities

There is one **Admin** account (username `admin`). The Admin activates registrations, assigns roles, issues
temporary passwords, unlocks accounts, manages teams, role grants, lookup values, settings and backups, and performs
project archive/restore, entry unlock and progress/health overrides. The Admin role can't be assigned in the
application. Automation Managers handle team capacity (`/capacity`) and can read audit history for their team.

## Setting up the Admin account

In **development**, run `.\.venv\Scripts\python.exe -m app.cli seed-dev-admin` to pre-register `admin` / `admin`;
the password must be changed at first sign-in and this command refuses in production.

In **production**, an authorized host operator runs `.\.venv\Scripts\python.exe -m app.cli create-admin`. It prints a
random one-time temporary password; there is no default password. The service can start in bootstrap mode so the
Admin can sign in and visit `/account/password`, but every other page and API stays blocked until a permanent
password is chosen. If the Admin password is lost or the account locks, run `reset-admin-password` or
`unlock-user admin` on the host.

## Users and teams

- **Administration → Users** lists accounts by status (Pending, Active, Deactivated, Rejected) with the role, the role
  requested at registration, lockout and temporary-password badges and the last sign-in.
  - **Activate** a pending registration and choose its role (pre-selected from the request), or **Reject** it. Check
    that the person really owns the email address; registration has no email verification.
  - **Change role** between Automation Engineer, Automation Lead and Automation Manager.
  - **Deactivate** leavers (they're signed out immediately; history is kept) or **Reactivate** them.
  - **Unlock** an account locked after 10 failed sign-ins.
  - **Issue temporary password** for forgotten passwords. It's shown once; give it to the user privately. Their open
    sessions end and they must change it at the next sign-in.
  - **New user** creates an active account directly and shows its temporary password.
  - You can't change the status or role of your own account; use **Change password** for your own password.
- **Administration → Teams**: team code, name, lead and manager; add or end memberships (one primary team per user).
  Activated users join the default team automatically.
- **Team capacity** (`/capacity`, managers and the Admin): per-person standard daily hours.

## Roles and permissions

**Administration → Roles** sets the scope (own, project, team, all) of each non-admin permission for Automation
Engineer, Automation Lead and Automation Manager. Admin-only permissions and the Admin role are fixed. Default matrix:
[permissions.md](./permissions.md). Re-running `app.cli seed` doesn't overwrite your role changes, except once when a
release raises the permission catalog version.

## Lookup values

- **Administration → Lookup values** (`/admin/lookups`): manage **Activity types**, **Testing categories**, and **Job functions** — add values, rename labels, reorder, mark activity types as testing (opens the metrics section automatically) and deactivate values. Codes are permanent; deactivated values stay on existing records.

## Settings

**Administration → Settings** controls standard hours, entry increment, maximum daily hours, overtime-explanation
threshold, future/back-entry windows, productive-hour flags, follow-up end-of-day time, working weekdays, health
thresholds (progress lag, failure rate and window, effort overrun amber/red `%`, forecast grace), risk bands, override review limit
and report range limit. Inconsistent combinations (e.g. amber ≥ red) are rejected. Every change is audited. A sticky bottom **Save settings** bar stays accessible as you scroll.

**Administration → Work calendar** adds or removes named shared holidays. Holidays are excluded from expected-entry
and submission-completeness calculations for all teams. They do not prevent users from recording work on a holiday.

## Overrides

Project → *Progress* tab → **Override progress** (value, reason ≥ 10 characters, review date ≤ 90 days). Project →
*Health* tab → **Override health** (value, reason, expiry). Calculated values are always kept alongside; overrides stop
applying after their review/expiry date at the next snapshot or assessment.

## Backups and restore

- Manual: **Administration → Backups → Create backup now**, or `.\.venv\Scripts\python.exe -m app.cli backup`. This uses SQLite's online
  backup API to write a `.db` snapshot that includes all audit history. Backups
  are pruned after `BACKUP_RETENTION_DAYS`.
- Daily: create a Windows Task Scheduler task running `<installation folder>\.venv\Scripts\python.exe` with
  arguments `-m app.cli backup` and start-in directory `<installation folder>` once a day, and copy the
  `backups` folder to separate storage regularly.
- Restore (application stopped): pass the `.db` backup to
  `.\.venv\Scripts\python.exe -m app.cli restore <backup-file> --yes`.
  Restore merges audit events by UID. Backups made before audit history moved into the database also merge their
  companion `daily-tracker-audit_*.db` file.
  Restore creates a pre-restore backup first.
- Verify: start the app and open `/health` — it must report `"status": "ok"`.

## File permissions

Keep `.env`, the backups folder, `archive`, and the SQLite database files readable only by the application account and administrators.
Restrict the operational file and its parent directory, for example:

```powershell
icacls <installation folder>\data.db /inheritance:r /grant:r "$env:USERNAME:(F)" "Administrators:(F)"
icacls <installation folder>\backups /inheritance:r /grant:r "$env:USERNAME:(OI)(CI)(F)" "Administrators:(OI)(CI)(F)"
```

Keep `data.db-wal` and `data.db-shm` with `data.db`; never copy a live database file — use the backup
command instead.

## Audit history

Audit and request records are stored in `audit_events` and `request_logs` inside the application database (`DATABASE_PATH`) with append-only SQLite triggers.
**Audit History → Changes** lists important changes (create, update, submit,
review, return, lock, unlock, override, archive, restore, controlled delete, status transitions, assignment and
settings changes) and account events (register, activate, reject, deactivate, reactivate, role change, sign-in,
failed sign-in, lockout, unlock, password change and reset, sign-out) with changed fields, previous and new values,
reason, actor and a request reference. Passwords are never recorded. It is read-only; there is no way to edit or
delete audit rows in the application. **Audit History → Activity log** records state-changing requests (writes),
errors (`>= 400`), and slow requests (`>= 1000 ms`) excluding static assets and `/health`, with actor name and role,
path and query parameter names only (not filter values), status, duration, client IP and user agent; request bodies and
cookies are never stored. Activity older than
`ACTIVITY_RETENTION_DAYS` (30) is exported daily to a JSON Lines file in `ARCHIVE_DIR` and then removed. Change history
is never removed. Protect the archive folder and backups like the database credentials. Older records may show
a Windows principal from the former IIS setup.

## Development data

`python -m app.cli remove-sample-data --yes` removes the original sample users and projects (taking a backup first
and keeping audit history). `python -m app.cli seed-dev-data` creates the test account and realistic data described
in the README. Both refuse to run unless `APP_ENV=development`.

## Development reset

`python -m app.cli reset-dev --yes` deletes and recreates the database with default data, including its current audit
history; run `seed-dev-admin` afterwards. Production databases use `create-admin` on the host. Take a backup first. It refuses to run unless `APP_ENV=development`.


## Team management (`/admin/teams`)

Administrators with `admin.users` can create and update teams (`name`, `code`, `lead_user_id`, `manager_user_id`, and `is_active`) at `/admin/teams` (linked from `/admin`).

## Recent Configuration & Scheduler Updates

- **Job functions lookup (`/admin/lookups/job-functions`):** Configurable job functions used on daily entries and entry validation.
- **Cutoff & reportable status settings (`/admin/settings`):** `end_of_day_time` (default `22:00`) controls when missing-entry reminders include today; `reportable_entry_statuses` controls which statuses count toward KPIs.
- **In-app daily scheduler:** Runs daily maintenance (~02:00 local time) to create a scheduled backup, prune read notifications older than 90 days, and reassess health for active projects.

## Security & integrity updates

- **Entry & comment scope:** `GET /entries/{id}` and `/comments/daily_entry/{id}` enforce `entry.view` scope (`own`/`team`/`all`).
- **Project archiving:** Archiving via `project_update` requires `project.archive` (`admin_only`).
- **Read-only progress dashboard:** `GET /projects/progress` is strictly read-only and does not auto-commit snapshot rows.
- **Bulk lead review:** Leads/Managers with `entry.review` can batch-mark `submitted` entries as `reviewed` from the `Pending reviews` card on `Team & Portfolio` (`POST /dashboard/team/bulk-review`), which also displays SLA age badges.

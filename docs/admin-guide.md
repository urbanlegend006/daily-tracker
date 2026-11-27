# Administrator Guide

## Responsibilities

There is one **Admin** account (username `admin`). The Admin activates registrations, assigns roles, issues
temporary passwords, unlocks accounts, manages teams, role grants, lookup values, settings and backups, and performs
project archive/restore, entry unlock and progress/health overrides. The Admin role can't be assigned in the
application. Automation Managers handle team capacity (`/capacity`) and can read audit history for their team.

## Setting up the Admin account

In **development**, run `.\.venv\Scripts\python.exe -m app.cli seed-dev-admin` to pre-register `admin` / `admin`;
the password must be changed at first sign-in and this command refuses in production.

In **production**, an authorised host operator runs `.\.venv\Scripts\python.exe -m app.cli create-admin`. It prints a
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
release raises the permission catalogue version.

## Lookup values

**Administration → Activity types / Testing categories**: add values, rename labels, reorder, mark activity types as
testing (opens the metrics section automatically) and deactivate values. Codes are permanent; deactivated values stay
on existing records.

## Settings

**Administration → Settings** controls standard hours, entry increment, maximum daily hours, overtime-explanation
threshold, future/back-entry windows, productive-hour flags, follow-up end-of-day time, working weekdays, health
thresholds (progress lag, failure rate and window, effort variance, forecast grace), risk bands, override review limit
and report range limit. Inconsistent combinations (e.g. amber ≥ red) are rejected. Every change is audited.

**Administration → Work calendar** adds or removes named shared holidays. Holidays are excluded from expected-entry
and submission-completeness calculations for all teams. They do not prevent users from recording work on a holiday.

## Overrides

Project → *Progress* tab → **Override progress** (value, reason ≥ 10 characters, review date ≤ 90 days). Project →
*Health* tab → **Override health** (value, reason, expiry). Calculated values are always kept alongside; overrides stop
applying after their review/expiry date at the next snapshot or assessment.

## Backups and restore

- Manual: **Administration → Backups → Create backup now**, or `.\.venv\Scripts\python.exe -m app.cli backup`. SQLite mode uses SQLite's online
  backup API to write a `.db` snapshot. MySQL mode uses `mysqldump` to create `daily-tracker_YYYYMMDD_HHMMSS.sql`
  and a matching `daily-tracker-audit_YYYYMMDD_HHMMSS.db` SQLite snapshot; keep the pair together. Backups are
  pruned after `BACKUP_RETENTION_DAYS`.
- Daily: create a Windows Task Scheduler task running `C:\dev\daily-tracker\.venv\Scripts\python.exe` with
  arguments `-m app.cli backup` and start-in directory `C:\dev\daily-tracker` once a day, and copy the
  `backups` folder to separate storage regularly.
- Restore (application stopped): pass the `.db` backup in SQLite mode or the `.sql` backup in MySQL mode to
  `.\.venv\Scripts\python.exe -m app.cli restore <backup-file> --yes`.
  MySQL restore requires the `mysql` client and its paired audit snapshot. Restore creates a pre-restore backup first
  and merges audit events by UID.
- Verify: start the app and open `/health` — it must report `"status": "ok"`.

## File permissions

Keep `.env`, the backups folder and SQLite audit file readable only by the application account and administrators.
MySQL passwords belong only in `.env`, never in committed files or command-line arguments. MySQL runtime access is
granted to the least-privilege app account; schema changes use the separate migration account. In MySQL mode,
operational access is enforced by MySQL grants. For local SQLite mode, restrict the operational file and its parent
directory, for example:

```powershell
icacls C:\dev\daily-tracker\data.db /inheritance:r /grant:r "$env:USERNAME:(F)" "Administrators:(F)"
icacls C:\dev\daily-tracker\backups /inheritance:r /grant:r "$env:USERNAME:(OI)(CI)(F)" "Administrators:(OI)(CI)(F)"
```

In SQLite mode, keep `data.db-wal` and `data.db-shm` with `data.db`; never copy a live database file — use the backup
command instead. For MySQL, protect the MySQL data directory with the service account's ACLs and keep the paired
`.sql` and audit `.db` backups together.

## Audit history

Audit records are stored in the SQLite file configured by `AUDIT_DATABASE_PATH`, separate from operational records.
**Audit History → Changes** lists important changes (create, update, submit,
review, return, lock, unlock, override, archive, restore, controlled delete, status transitions, assignment and
settings changes) and account events (register, activate, reject, deactivate, reactivate, role change, sign-in,
failed sign-in, lockout, unlock, password change and reset, sign-out) with changed fields, previous and new values,
reason, actor and a request reference. Passwords are never recorded. It is read-only; there is no way to edit or
delete audit rows in the application, and SQLite triggers reject updates and deletes. In MySQL mode, operational
data commits before its audit event is written to SQLite; these stores cannot share one atomic transaction, so an
audit write failure is logged for operator follow-up. **Audit History → Activity log** lists requests except
static assets and `/health` (page views, exports, API calls) with actor name and role, path and query, status,
duration, client IP and user agent; request bodies and cookies are never stored. Activity older than
`ACTIVITY_RETENTION_DAYS` (30) is exported daily to a JSON Lines file in `ARCHIVE_DIR` and then removed; a trigger
only permits deleting rows older than the recorded retention cutoff, which can only move forward. Change history is
never removed. During SQLite-to-MySQL migration, existing operational audit/request rows are copied to the configured
audit store; the source SQLite database remains unchanged. Protect the archive folder and backups like the audit file.
Triggers do not prevent someone with filesystem access from replacing a SQLite database file. Older records may show
a Windows principal from the former IIS setup.

## Development data

`python -m app.cli remove-sample-data --yes` removes the original sample users and projects (taking a backup first
and keeping audit history). `python -m app.cli seed-dev-data` creates the test account and realistic data described
in the README. Both refuse to run unless `APP_ENV=development`.

## Development reset

`python -m app.cli reset-dev --yes` deletes and recreates the database with default data, including its current audit
history; run `seed-dev-admin` afterwards. Production databases use `create-admin` on the host. Take a backup first. It refuses to run unless `APP_ENV=development`.

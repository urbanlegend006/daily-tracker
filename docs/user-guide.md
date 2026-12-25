# User Guide

## Getting started

1. Open the tracker in your browser at the address your team uses (for example `http://127.0.0.1:8000` on the host, or
   `http://<host address>:8000` from another computer).
2. New here? Select **Register for an account**. Enter your full name, your `@pfizer.com` email, a password of at least
   12 characters (not your email, and not your Pfizer network password) and the role you need. The Admin activates
   your account and confirms the role; until then, signing in says the registration is waiting for activation.
3. **Sign in** with your email and password. If something is wrong, the page says exactly what: unknown email, wrong
   password (with the attempts left), a locked account (with the time it unlocks), or a pending, rejected or
   deactivated account. After 10 failed attempts the account locks for 30 minutes; the Admin can unlock it sooner.
4. Forgot your password? Use **Request a reset** (`/forgot-password`) on `/login` or ask the Admin for a temporary
   password. After signing in with a temporary password you must choose a new one. You can change your password at any
   time with **Change password**, or update your phone number under **My Profile**, in the user menu; **Sign out**
   ends your session. Every change you make and recorded errors/writes are tracked in the audit log. Do not enter
   confidential, patient or personal data.
5. The left navigation (a menu button on small screens) shows only the areas your role can use.

## Recording your day (Automation Engineers, Leads and Managers)

Open **New Daily Entry** (or **Start today's entry** on the dashboard).

1. **Day details** — work date, your role for the day, standard capacity (defaults to your configured hours), overall
   day status and notes.
2. **Time not linked to a project** — leave, holiday, meetings, training, administrative, support and other hours.
   Enter hours in increments of a quarter hour (0.25 h).
3. **Project work** — select **Add project work** for every project or activity. Choose the project, phase, activity
   type and title; record hours, status, progress, work completed/pending, next activity and any blocker, risk or
   dependency. Selecting **Blocker** asks for a blocker title; a blocker record is created for the project.
4. **Test metrics** (optional) — open *Test metrics* and **Add test-metric group** per testing category. Record UI and
   API results as **separate groups**. The form checks that passed + failed + blocked + skipped never exceeds
   executed; *not run* is never counted as executed. If executed exceeds planned, or automated exceeds candidates,
   add a variance explanation.
5. **Calculated totals** (right-hand panel) are recalculated by the server as you type: project and non-project hours,
   available capacity, utilization, overtime, unaccounted time, test rates, plus anything that must be fixed before
   submission and any warnings.
6. Select **Save draft** to keep incomplete work, or **Submit entry** when finished. Leaving the page with unsaved
   changes asks for confirmation. Clicking twice cannot create duplicates.

Tips:

- **Copy previous entry** (top of the form, or *Copy to new draft* on an entry) creates a new Draft with the same
  projects and metric groups; hours, counts and statuses are reset so you can review every value. You can also use
  **Repeat same weekday last week** to copy your entry from seven days earlier.
- **Week view & bulk submit** (`/entries?week=today`) shows your weekly grid and lets you submit all Draft/Returned
  entries for the week in one action.
- **Getting started checklist** appears on your personal dashboard until you complete your profile mobile number, first
  entry, first submission, and leave plan.
- **Project onboarding templates** (`/projects/onboard`) let you choose *Standard automation*, *Computer system
  validation*, or *Migration / platform cutover* to pre-populate phases and milestones.
- **Project Dashboard CSV exports** (`/projects/progress`) provide **Export progress CSV** and **Export project work
  CSV** for the selected project.
- **Activity Search** (`/search/activity`) puts **Keyword or ID (`q`)** (matching `DE-000001`, `WT-000001`, numeric ID, titles, descriptions, and notes) on the top bar with remaining structured filters inside **Advanced filters**, **Save** / **Load** presets in your browser, and a single **Export CSV ▾** dropdown.
- A never-submitted draft can be **discarded**.
- Recording work on a project you are not assigned to is allowed but flagged; your reviewer confirms it.
- One entry per date: opening *New entry* for a date that already has one opens the existing entry and shows a notice.
  The copy picker is not shown there; use *Copy to new draft* on the existing entry, or open *New entry* for a date
  without an entry.
- Leave and holidays are pre-filled: opening a new entry on a planned leave day fills the leave hours, and opening one
  on a shared holiday fills the holiday hours. Adjust or clear them if your day differs.
- **Missing-entry reminders** appear as a compact count badge on **My Daily Activity** in the sidebar and inside one unified attention panel on **Dashboard** (`/`) that separates unsubmitted drafts (linking directly to edit) from missing workdays once the end-of-day time (default 22:00, Admin-editable) has passed. Approved leave days and shared holidays are not counted as missing.
- **Consequential actions** (submit, discard draft, remove leave, return/unlock) use the styled in-app confirmation modal.

## Failed tests

On a saved entry, a metric group with failures shows **Follow-up**. Record a failure summary, number of affected tests
(it cannot exceed the failed count), failure category, root cause, review owner, action owner, target review date and
time, and priority. **Follow-ups** lists your follow-ups; overdue ones are highlighted. Leads, Managers and the Admin
can resolve or close them.

## Reviews (Leads and Managers)

Submitted entries appear in **Pending validation-lead reviews** on the dashboard. On an entry you can **Mark
reviewed**, **Return** (comment of 10+ characters required), **Lock** a reviewed entry, or **Add comment**. Entries
with unassigned project work need the checkbox confirmation before review. You cannot review your own entry.
Returned entries come back to the engineer with your comment; locked entries can only be returned by the Admin.

## Finding information

- **Activity Search** — filter by date, date range, engineer, team, role, project, phase, activity type, entry and
  work status, testing category, execution type, follow-up review status, risk/blocker presence and overdue
  follow-ups. Sort by column, choose page size, expand **Details** for the full day, or export CSV.
- **Projects** — onboarding details, team, plan (phases, milestones, deliverables), progress history, health with the
  rules that produced it, risks and actions, recent activity.
- **Project Dashboard** — view tagged projects, choose a project and optional date range for progress, effort,
  automation savings trend, test development & execution trend, test execution velocity, defect density, defects, RAID
  and health charts (including **Estimated vs. actual effort & daily burn** combo chart with **Actual (within budget)**
  legend and **Effort variance** tooltip pills — **Within estimate**, **Over +10%**, **Over +15%** — separate from overall
  project health). The header health badge links to the project's **Health** tab, and a summary line below explains why
  the project is Red, Amber, or Green (with a status-colored `(i) Why <Status>:` / `<Status>:` label and **View health
  details** link). Each chart has a text summary; empty charts hide their data-table toggle.
- **Leave Tracker** — record planned leaves (no approval workflow) alongside organization holidays; Admin and Automation
  Managers also get a consolidated **Week** / **Month** team leave calendar.
- **Risks and Actions** — risks (with the probability × impact matrix), blockers, dependencies and action items;
  *Assigned to me* and *Overdue only* filters.
- **Reports** — ten CSV exports using the selected filters ([column definitions](./csv-data-dictionary.md)).

## Dashboards

Your dashboard shows today's entry, recorded hours, available capacity, utilization, projects worked on, pending
follow-ups, overdue actions, recent entries and missing-entry warnings for recent working days. Leads and managers
also see team submission status, missing entries, utilization, capacity exceptions, project allocation, project
health, at-risk projects, active blockers, pending reviews, overdue actions, test volume and rates, planned versus
actual progress and recent health changes, filterable by date, range, team, engineer, project and health. Summary
sentences are generated from fixed templates using recorded values only.

## Status colors

Status is always shown with an icon and text as well as color: green = healthy/completed, amber = warning/at risk,
red = critical/off track, blue = in progress, gray = inactive/not assessed.

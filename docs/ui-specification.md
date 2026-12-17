# UI Specification

Covers: UI sitemap, page-by-page specification, daily-entry form, project-onboarding form, search design and
dashboard design as implemented. Visual language: Bootstrap 5 and Bootstrap Icons, locally vendored; WCAG 2.1 AA
practices (see [test-strategy.md §3](./test-strategy.md#3-accessibility-strategy)).

## 1. Sitemap

```mermaid
flowchart TB
  LG["/login — Sign in · /register · /forgot-password · /account/password · /account/profile"] --> D["/ Dashboard"]
  D --> ME["My Daily Activity /entries · Week /entries?week=today"]
  D --> NE["New Daily Entry /entries/new"]
  D --> LV["Leave Tracker /leaves · Team Calendar /leaves/team"]
  ME --> ED["Entry detail /entries/{id} · edit /entries/{id}/edit"]
  D --> AS["Activity Search /search/activity"]
  D --> PL["Projects /projects"]
  PL --> PR["Project Requests /project-requests · /admin/project-requests"]
  PL --> PO["Project Onboarding /projects/onboard 🛡"]
  PL --> PD["Project detail (tabs) /projects/{id}"]
  D --> PP["Project Dashboard /projects/progress"]
  D --> RA["Risks and Actions /raid"]
  D --> FU["Follow-ups /followups"]
  D --> RP["Reports /reports"]
  D --> CP["Team capacity /capacity · Forecast /capacity/forecast"]
  D --> RR["Request Role /roles/request"]
  D --> AD["Administration /admin 🛡"]
  AD --> U[Users] & T[Teams] & R[Roles] & L[Lookups] & S[Settings] & C[Work Calendar] & B[Backups]
  D --> AU["Audit History /audit"]
```

## 2. Application shell

- Header: app name, environment badge, **Light / Dark** theme toggle, and **Notification bell** (HTMX badge polling + dropdown linking to `/notifications`).
- Sidebar (≥ lg) with four collapsible/grouped sections (**Daily work**, **Projects**, **Risks and actions**, **Reports and administration**), each filtered by permission ([permissions.md §3](./permissions.md#3-navigation-visibility)), plus bottom user menu (**My Profile** `/account/profile`, **Change password** `/account/password`, **Sign out**). Below lg: off-canvas drawer opened by a labeled button.
- Global missing-entry reminder banner (shown when non-Admin users have missing recent workdays or today past `end_of_day_time`).
- Breadcrumbs and an `<h1>` on every page; skip link; 3 px focus outline.
- Flash messages in an `aria-live` region; error summary (`role="alert"`, focused on load) for failures.
- HTMX loading indicator with text; submit buttons disabled after the first click.
- Status badges: color + icon + text (green ✓ healthy/completed, amber ! warning, red ✕ critical, blue ↻ in progress,
  gray – inactive/not assessed).

## 3. Sign-in pages

- **Sign in** (`/login`): email (or the username `admin`) and password, links to **Register** and **Request a reset** (`/forgot-password`). Notices explain why the page appeared (`?reason=expired` for expired session, signed out, session ended by an account change, or registration received). Each failure has its own message linked to the field (`aria-invalid`, `aria-describedby`): email domain, unknown email, wrong password with attempts left, account locked until a time, pending, rejected or deactivated account, expired page.
- **Forgot password** (`/forgot-password`): lets users submit a password-reset request into the Admin queue on `/admin/users`.
- **Register** (`/register`): full name, `@pfizer.com` email, role (Automation Engineer, Lead or Manager; Admin shown as reserved and disabled), password and confirmation, with one message per problem. Success returns to Sign in with "Registration received. The Admin must activate your account before you can sign in."
- **Change password** (`/account/password`) & **My Profile** (`/account/profile`): password updates and editable mobile number / profile summary. Users with a temporary password are sent to `/account/password` before any other page.
- **Temporary password** (Admin): shows a newly issued password once with instructions.

## 4. Daily-entry form (`/entries/new`, `/entries/{id}/edit`)

Two columns on ≥ xl (form 8/12, sticky **Calculated totals** card 4/12); single column below.

- **Copy previous entry** (new entries only): choose a recent entry and a target date, or click **Repeat same weekday last week** → new Draft with hours, counts and statuses reset. Planned leave and shared holidays prefill leave/holiday hours automatically.
- **Day details**: work date, role/job function, standard capacity, overall day status, general notes, overtime
  explanation.
- **Time not linked to a project**: leave, holiday, meetings, training, administrative, support, other (0.25 h steps).
- **Project work** (repeatable, *Add project work* / *Remove project work*): project, phase (filtered by project),
  activity type, title, hours, status, work-item progress %, workstream, module, feature/component, description,
  work completed, work pending, next planned activity, progress made today, blocker/risk/dependency checkboxes
  (blocker reveals title and severity), comments.
- **Test metrics** (inside each work section, `<details>` opened automatically for testing activity types): repeatable
  groups (*Add test-metric group* / *Remove group*) with testing category, execution type, suite, module, feature,
  component, the 17 counts, variance explanation and notes; inline cross-field message.
- **Calculated totals** (`hx-post /entries/partials/totals`, debounced): project, non-project, recorded, available,
  productive hours, capacity and allocation utilization, overtime, unaccounted, tests executed, per-group rates,
  "must be fixed before submission" list and warnings.
- **Actions**: Save draft · Submit entry (confirmation) · Cancel. Unsaved-change warning on leaving. One-time form token.
- Server errors re-render the form with all values and messages attached to the matching fields.

**Entry detail** (`/entries/{id}`): status and day-status badges, deterministic summary sentence, every work section
with metric table (pass/failure rates, expandable full counts and rates), *Follow-up* button for failed groups,
follow-ups list, review history, hours and utilization panel, timestamps; owner actions (edit, discard never-submitted
draft, copy to new draft); reviewer panel (assignment confirmations, comment, Mark reviewed, Return, Lock, Unlock).

## 5. Project onboarding (`/projects/onboard`, `/projects/{id}/edit`)

Single page in three sections: **1. Project details** (code, name, description, business unit, customer, priority,
status, current phase, reporting frequency, and **Project template** picker on onboarding—Standard automation, Computer
system validation, or Migration / platform cutover), **2. People and dates** (project manager, validation lead,
engineering lead, start, planned end, actual end), **3. Plan and targets** (planned effort and capacity hours, team
size, baseline completion %, planned test cases total/UI/API/integration, automation candidates, initial scope, success
criteria, *create standard phases*). After saving, the project opens on the Team tab to add assignments, then Plan for
phases and deliverables. Leads and Managers request new projects at `/project-requests` for Admin approval at
`/admin/project-requests`.

## 6. Activity search (`/search/activity`)

GET form (shareable URLs; HTMX updates the results and pushes the URL): exact date, start/end date, engineer, team,
role/job function, project, phase, activity type, entry status (`entry_status` or `status` alias), project-work status,
testing category, execution type, follow-up review status, risk present, blocker present, overdue follow-up, page size,
and **Keyword (`q`)**. *Search*, *Clear filters*, and browser-saved *Save filter* / *Load saved* presets. Results: one
row per daily entry (date, engineer with role and team, status, project badges, project hours, recorded hours,
utilization) with sortable headers (`aria-sort`) and pagination; each row expands to all project-work sections with
metric rates, hours and utilization, tests executed/passed/failed, follow-ups and an *Open complete entry* link. CSV
export buttons for daily activity, project work, test metrics and follow-ups with the same filters. Empty state and
reverse-range error. Results are limited to the viewer's scope.

## 7. Project search and progress (`/projects/progress`)

Filters: project (required), optional start/end date, phase (narrows effort and metrics), health and status (narrow
the project list). Shows KPI cards (planned, actual, variance, effort consumed, automation progress, forecast),
onboarding and team, effort by engineer and activity type, test metrics by category with totals and rates, current
risks and blockers, dependencies, pending actions, overdue milestones, historical progress table, recent activity,
**Export progress CSV** / **Export project work CSV** buttons, and 13 charts: planned vs actual progress, weekly
effort, capacity allocation by engineer, automation savings trend, test development and execution trend, test execution
velocity, defect density trend, test execution by status, pass/failure trend, defect trend, health history, risk
distribution, and action-item status. Every chart has a title, axis labels, legend, tooltips, an empty state, a text
summary and a keyboard-accessible data table.

## 8. Dashboards (`/`)

**Personal**: *Getting started* onboarding checklist (until profile mobile, first entry, first submission, and leave
plan are complete), today's entry status, recorded hours, available capacity, capacity utilization, summary sentence,
projects worked on today, pending follow-ups, overdue actions, recent entries and a missing-entry attention panel
(*Log missing entry*). The analytics section defaults to the last 30 days and supports 7-day, 30-day, 90-day and custom
ranges. It shows reportable effort, productive hours, utilization, entry completeness, overtime, unaccounted capacity,
test outcomes where available, effort and utilization trends, project allocation and visible project health/progress.
Every chart has a text summary and a keyboard-accessible data table; project rows link to project detail and Project
Progress.

**Lead and manager** (`dashboard.team`): filters (7-day, 30-day, 90-day or custom range; exact date, team, engineer,
project and project health; HTMX refresh), summary sentence, KPI cards (team utilization, submission rate, missing
entry days, over capacity, tests executed, pass and failure rate), team submission status, capacity exceptions (over /
under recorded capacity), period effort and utilization charts, project allocation, test execution by category,
projects by health, planned versus actual progress, at-risk projects, active blockers, **Pending reviews** (entries
and follow-ups with SLA age badges and bulk-review checkboxes via `POST /dashboard/team/bulk-review`), overdue actions,
recent health changes and *Manage team capacity* link. All results use the viewer's existing team and project scopes.

## 9. Other pages

| Page | Key content |
|---|---|
| My Daily Activity | Own entries with status filter and pagination, plus **Week view** (`/entries?week=today`) with **Submit week** (`POST /entries/week/submit`). |
| Leave Tracker | Self-service leave plans (`/leaves`) and Manager/Admin **Team Leave Calendar** (`/leaves/team`, week & month views). |
| Notifications | Header bell dropdown and `/notifications` inbox with read/unread filters and mark-read actions. |
| Projects list | Code/name search, status and health filters, include archived, sortable headers, pagination. |
| Project detail | Tabs: Overview (details, current position, on-hold/archive, status history), Team (assignments), Plan (editable inline phases, deliverables), Progress (calculated now, method and weights, snapshot form, override 🛡, history), Health (current result with triggering rules, recalculate, override 🛡, history), Risks and actions, Follow-ups, Activity, History. |
| Project Requests | Submit creation requests (`/project-requests` with Pending/Resolved tabs) and Admin approval queue (`/admin/project-requests` 🛡). |
| Follow-ups | Filters: review status, project, mine only, overdue only; overdue rows highlighted with icon and text. |
| Risks and Actions | Tabs per kind; filters project, status, assigned to me, overdue, include closed, archived; 5×5 risk matrix with counts. |
| Reports | Date range, project, team and engineer filters; ten CSV datasets. |
| Administration | Users (status tabs, pending password resets, activate/reject, role change, deactivate/reactivate, unlock, temporary password), Teams (`/admin/teams`), Roles (`/admin/roles` + role request queue), Lookups (`activity-types`, `testing-categories`, `job-functions`), Settings, shared Work calendar (`/admin/calendar`), Backups (all 🛡). |
| Team capacity & Forecast | Standard daily hours per person (`/capacity`) and Portfolio Roadmap & Capacity Forecast (`/capacity/forecast`). |
| Request Role | Custom role request builder with Pending/Resolved tabs (`/roles/request`). |
| Audit History | Changes and Activity log tabs with filters (entity, id, action, path, status, actor, date range), pagination, expandable previous/new values. |
| Errors | 401 (sign-in), 403 (names the role needed and how to get access), 404, 409, 422, 503 (change not saved, with retry), 500 — each with a reference id. |

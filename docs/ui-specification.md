# UI Specification

Covers: UI sitemap, page-by-page specification, daily-entry form, project-onboarding form, search design and
dashboard design as implemented. Visual language: Bootstrap 5 and Bootstrap Icons, locally vendored; WCAG 2.2 AA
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
  D --> PP["Project progress /projects/progress"]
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
- Sidebar (≥ lg) with four grouped sections (**Daily work**, **Projects**, **Risks and Actions**, and role-aware **Planning & Reports** / **Reports & Admin**), each filtered by permission ([permissions.md §3](./permissions.md#3-navigation-visibility)), plus bottom account card (**Profile** `/account/profile`, **Sign out**). The navigation uses **Daily entries** for `/entries` and **Project progress** for `/projects/progress`; the admin approval queue is **Requests to approve**. Below lg: opaque off-canvas drawer capped at `min(300px, 85vw)` opened by a labeled button.
- Entry reminders surface as a compact count badge on **Daily entries** in the sidebar and inside one unified attention panel on **Dashboard** (`/`) that separates unsubmitted drafts (linking to `/entries/{id}/edit`) from missing workdays. Secondary pages do not repeat a global top reminder banner.
- Consequential actions (`data-confirm`) open the in-app Bootstrap confirmation modal (`#dt-confirm-modal`) instead of native `window.confirm`.
- Main content area is capped at `max-width: 1440px` for comfortable reading on wide monitors.
- Breadcrumbs and an `<h1>` on every page; skip link; 3 px focus outline.
- Flash messages in an `aria-live` region; error summary (`role="alert"`, focused on load) for failures.
- HTMX loading indicator with text; submit buttons disabled after the first click.
- Status badges: color + icon + text (green ✓ healthy/completed, amber ! warning, red ✕ critical, blue ↻ in progress,
  gray – inactive/not assessed).

## 3. Sign-in pages

- **Sign in, Register & Forgot password** (`/login`, `/register`, `/forgot-password`): all three share the **Focused Access** layout — a single centered credential panel (`max-width: 460px`, `.auth-shell.auth-shell-login`) beneath the standard header, with no hero or animated backdrop. On `/login`, content order is the **Workspace access** eyebrow, **Sign in** title, one-line helper, notice/error summary, email/username field, password field with **Request a reset** beside its label, **Sign in**, and a bordered footer with **Register**. Email accepts a username such as `admin`; email input disables autocapitalize/spellcheck. Notices explain why the page appeared (`?reason=expired` for expired session, signed out, session ended by an account change, or registration received). Each failure has its own message linked to the field (`aria-invalid`, `aria-describedby`): email domain, unknown email, wrong password with attempts left, account locked until a time, pending, rejected or deactivated account, expired page.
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
- **Actions**: Save draft · Submit entry (in-app confirmation modal) · Cancel, pinned inside the fixed footer of the sticky right-hand **Calculated totals** card (`max-height: calc(100vh - 5rem)`). Non-project time uses a balanced 4-column grid on desktop. Unsaved-change warning on leaving. One-time form token.
- Server errors re-render the form with all values and messages attached to the matching fields.

**Entry detail** (`/entries/{id}`): status and day-status badges, immutable `DE-000001` / `WT-000001` codes, deterministic summary sentence, project-grouped work sections with metric tables (pass/failure rates, expandable full counts and rates), **All-projects totals** KPI tile strip, *Follow-up* button for failed groups, follow-ups list, review history, sticky hours and utilization panel (semantic warning color for overtime / over-capacity), timestamps; owner actions (edit, discard never-submitted draft, copy to new draft); reviewer panel (assignment confirmations, comment, Mark reviewed, Return, Lock, Unlock).

## 5. Project onboarding (`/projects/onboard`, `/projects/{id}/edit`)

Two-column editorial studio layout on `≥ xl` (unified numbered sheet on the left, sticky **Live preview** and blueprint sidebar on the right; single column below):

- **01 · Project identity**: project code (`#f-code`), name (`#f-name`), and description (`#f-description`).
- **02 · Schedule & ownership**: status, priority, and Automation Lead aligned on one row; start date, planned end date, and conditional actual end date (shown for completed/cancelled) beneath.
- **03 · Blueprint template** (onboarding only): interactive 3-card picker (`Standard automation`, `Computer system validation`, `Migration / platform cutover`) displaying phase/milestone counts and descriptions, kept in two-way sync with the `#f-template` dropdown.
- **04 · Baselines & test targets** (collapsible optional disclosure, open by default): planned effort, planned capacity, planned test cases, and automation candidates.
- **Sticky live preview** (`app/static/js/project-form.js`): live monospace code badge, status dot pill, priority tag, title, schedule duration (`days` and `~weeks`), lead initials avatar, numbered phase timeline, and auto-dated milestones calculated from start and planned end dates.

After saving, the project opens on the Team tab to add assignments, then Plan for phases and deliverables. Leads and Managers request new projects at `/project-requests` for Admin approval at `/admin/project-requests`.

## 6. Activity search (`/search/activity`)

GET form (shareable URLs; HTMX updates the results and pushes the URL): top single-row bar with **Keyword or ID (`q`)** (matches `DE-000001`, `WT-000001`, numeric ID, title, or notes), **Start/End date**, *Search*, *Clear*, *Save* / *Load* presets; remaining structured filters (exact date, engineer, role/job function, project, phase, activity type, entry status, project-work status, testing category, execution type, follow-up review status, risk present, blocker present, overdue follow-up, page size) inside a collapsible **Advanced filters** panel (auto-opened when any advanced filter is active). Query ribbons show removable filter chips. Results: one row per daily entry with sortable headers (`aria-sort`), pagination, and a single **Export CSV ▾** dropdown for daily activity, project work, test metrics, and follow-ups. An **Inspect** link opens the master/detail evidence workspace (`selected_entry`): the selected row is highlighted, a sticky inspector shows summary metrics, project work, test-metric tables (each in a keyboard-focusable scroll region), follow-ups, and an **Open complete entry** link; **Close** clears `selected_entry` without losing the other filters. Empty state and reverse-range error. Results are limited to the viewer's scope.

## 7. Project search and progress (`/projects/progress`)

The search ribbon has a **Search projects** field (`q`, code or name) shown when no project is selected, an optional
project picker (the form submits without a selected project and shows the picker table), optional start/end date, phase
(narrows effort and metrics), health and status (narrow the project list). With no project selected, a summary line
counts projects by health and a searchable picker table lists Project, Health, Status, Phase, Progress, Lead and Planned
end with a link to open each report. The project header links the health badge to `/projects/{id}?tab=health`; directly
below, a summary line lists active `red`/`amber` triggered rules (`Why Red:` / `Why Amber:`) or a fallback `Green:`
note (omitted when `not_assessed`), linking to **View health details**, with the info icon and label styled in the
matching status color (`.health-reason-red`, `.health-reason-amber`, `.health-reason-green`). Shows KPI cards (planned,
actual, variance, effort consumed, automation progress, forecast), chart-section jump chips (`#effort-delivery`,
`#test-quality`, `#automation-governance`; destination headings take keyboard focus), onboarding and team, effort by
engineer and activity type, test metrics by category with totals and rates, current risks and blockers, dependencies,
pending actions, overdue milestones, historical progress table, recent activity, **Export progress CSV** / **Export
project work CSV** buttons, and 13 charts: planned vs actual progress, weekly effort / **Estimated vs. actual effort &
daily burn** (legend uses **Actual (within budget)** and tooltip labels **Effort variance** with **Within estimate** /
**Over +10%** / **Over +15%**, distinct from overall health), capacity allocation by engineer, automation savings trend,
test development and execution trend, test execution velocity, defect density trend, test execution by status,
pass/failure trend, defect trend, health history, risk distribution, and action-item status. Primary charts stay visible;
secondary quality and governance chart groups sit in collapsed disclosures that render lazily on open. Every chart has
a title, axis labels, legend, tooltips, an empty state, a text summary and a keyboard-accessible data table (hidden when
empty); wide detail tables are focusable scroll regions.

## 8. Dashboards (`/`)

**Personal**: missing/draft-entry attention panel (*Log missing entry* / *Continue draft*), then a single **Shift
Docket** day sheet: a date stub (day number, month, weekday, 3px accent top inset), the main day area (period range,
status, recorded/available hours, utilization, allocation meter and legend, summary, projects worked on today), and the
permission-aware **Needs attention** column (count, numbered queue rows, follow-ups/risks footer). The sheet uses the
existing data hooks and one primary page action. When
the first-run checklist is incomplete, a compact **Getting started** card appears directly under the briefing with one
purpose sentence, done/undone steps and links (profile mobile, first entry, first submission, leave plan); it disappears
once complete. The analytics section defaults to the last 7 days and supports 7-day, 30-day, 90-day and custom ranges;
date fields appear and enable only for Custom range (server preserves invalid submitted values, hidden dates are
disabled so presets omit them). It shows reportable effort, productive hours, utilization, entry completeness, overtime,
unaccounted capacity, test outcomes where available, effort and utilization trends, project allocation and visible
project health/progress. Zero-data analytics shows a compact note with a **Start today's entry** action; secondary
metrics and charts sit behind **More period metrics** / **More analytics** disclosures with lazy chart render; the
collapsed **Details** section holds visible project health and recent entries. Primary charts are asymmetrical at xl
(effort 7/12, utilization 5/12), and the period metric rail has no colored top rules. Every chart has a text summary and a
keyboard-accessible data table; project rows link to project detail and Project progress.

**Lead and manager** (`dashboard.team`): filters (7-day, 30-day, 90-day, exact date or custom range; exact date option
is always available; team, engineer, project and project health; HTMX refresh), summary sentence, KPI cards (team
utilization, submission rate, missing entry days, over capacity, tests executed, pass and failure rate), an always-
rendered **Needs attention** queue (with an explicit empty message), operational queues before analytics —
**Pending reviews** (entries and follow-ups with SLA age badges and bulk-review checkboxes via
`POST /dashboard/team/bulk-review`), at-risk projects, active blockers, and capacity exceptions — then **Trends and
diagnostics** (period effort/utilization charts plus **More analytics** disclosure covering allocation, tests, project
health, progress, progress trend, and automation velocity), then **Details** (team daily entries, overdue actions,
recent health changes) and a *Manage team capacity* link. All results use the viewer's existing team and project
scopes.

## 9. Other pages

| Page | Key content |
|---|---|
| My Daily Activity | Own entries with status filter and pagination, plus **Week view** (`/entries?week=today`) with **Submit week** (`POST /entries/week/submit`). |
| Leave Tracker | Self-service leave plans (`/leaves`) with 3-column metric rail, interactive 6-week timeline (single-row leave track, AM/PM split bars, click-to-pick ranges), quick presets with live working-days counter, and Manager/Admin **Team Leave Calendar** (`/leaves/team`, segmented `Week | Month` views, 3-card KPI strip, initials avatars, Blue/Violet/Amber/Emerald palette). |
| Notifications | Header bell dropdown (fixed full-width positioning on mobile) and `/notifications` inbox with read/unread filters and mark-read actions. |
| Projects list | 4-column hairline metric rail (`Projects`, clickable `Health distribution` bar, `Avg. progress`, `Watchlist`) above a unified card merging search/status/health/archived filters, active filter chips, sortable table (monospace code badges, bold name links, borderless health pills, health-matched progress bars, lead initials avatars, hover chevrons), and pagination. |
| Project detail | Tabs: Overview (details, current position, on-hold/archive, status history), Team (assignments), Plan (editable inline phases, deliverables), Progress (calculated now, method and weights, snapshot form, override 🛡, history), Health (current result with triggering rules, recalculate, override 🛡, history), Risks and actions, Follow-ups, Activity, History. |
| Project Requests | Submit creation requests (`/project-requests` with Pending/Resolved tabs) and Admin approval queue (`/admin/project-requests` 🛡). |
| Follow-ups | Filters: review status, project, mine only, overdue only; overdue rows highlighted with icon and text. |
| Risks and Actions | Tabs per kind; filters project, status, assigned to me, overdue, include closed, archived, with query-ribbon chips; Cartesian 5×5 risk exposure matrix (`↑ Probability` / `Impact →`, `Critical` top-right, `P × I` corner scores, 4-band KPI strip) whose occupied cells filter the item table (atomic, removable chip) while counts and the unpaginated highest-scoring list share every non-cell filter; `/raid/new?kind=risks` uses a unified editorial sheet with sticky severity-tinted exposure instrument and clickable 5×5 mini matrix. |
| Reports | Date range, project, team and engineer filters; ten CSV datasets. |
| Administration | Users (status tabs, pending password resets, activate/reject, role change, deactivate/reactivate, unlock, temporary password), Teams (`/admin/teams`), Roles (`/admin/roles` + role request queue), Lookups (`activity-types`, `testing-categories`, `job-functions`), Settings, shared Work calendar (`/admin/calendar`), Backups (all 🛡). |
| Team capacity & Forecast | Standard daily hours per person (`/capacity`) and Portfolio Roadmap & Capacity Forecast (`/capacity/forecast`). |
| Request Role | Custom role request builder with Pending/Resolved tabs (`/roles/request`). |
| Audit History | Changes and Activity log tabs with filters (entity, id, action, path, status, actor, date range), pagination, expandable previous/new values. |
| Errors | 401 (sign-in), 403 (names the role needed and how to get access), 404, 409, 422, 503 (change not saved, with retry), 500 — each with a reference id. |

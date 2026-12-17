# End-to-End Workflows

## 1. Daily-entry workflow

```mermaid
flowchart TD
  A[Open app] --> B{Signed in?}
  B -- no --> C[Sign in or register on /login] --> D
  B -- yes --> D[Dashboard: today's entry card]
  D --> E{Entry for date exists?}
  E -- yes --> F[Open existing entry]
  E -- no --> G[New entry, copy previous, or prefill planned leave/holiday]
  G --> H[Day details + non-project time]
  F --> H
  H --> I[Add project-work sections]
  I --> J{Testing activity?}
  J -- yes --> K[Add metric groups: UI / API / ...]
  K --> L{failed > 0?}
  L -- yes --> M[Create failed-test follow-up]
  L -- no --> N
  M --> N[Live day summary + warnings]
  J -- no --> N
  N --> O{Save, discard or submit?}
  O -- discard --> Z([Draft discarded, audit])
  O -- draft --> P[(Draft saved, audit)]
  O -- submit --> Q{Errors?}
  Q -- yes --> R[Inline errors, values preserved] --> N
  Q -- no --> S[Confirm warnings or bulk Submit week] --> T[(Submitted, audit + notify)]
  T --> U[Lead reviews: confirm flags, review / return / bulk review]
  U -- return --> V[Engineer corrects] --> Q
  U -- reviewed --> W[(Reviewed)] --> X[(Locked)]
  W -- Admin unlock --> V
  X -- Admin unlock --> V
```

Review-state transitions: see [business-rules.md §2](./business-rules.md#2-daily-entry-lifecycle).

## 2. Project onboarding → reporting

```mermaid
flowchart LR
  A1[Lead/Manager: Project request /project-requests] --> A2{Admin approves?}
  A2 -- approve --> B[(Project: active)]
  A2 -- reject --> A3([Request rejected, audit + notify])
  A4[Admin: Direct onboarding /projects/onboard] --> B
  B --> C[Apply template phases/milestones, assign team, deliverables]
  C --> D[Engineers log daily work]
  D --> E[Lead/Manager: progress snapshot]
  E --> F[Health rules evaluated + history]
  F --> G[Dashboards, project progress page, CSV]
  F -- needed --> H[Admin override: value + reason >= 10 chars]
```

## 3. Failed-test follow-up

```mermaid
stateDiagram-v2
  [*] --> open: created from failed metric or standalone
  open --> review: phase transition / edit
  review --> in_progress: phase transition / edit
  in_progress --> closed: resolution required
  open --> closed: resolution required
  review --> closed: resolution required
```
Any follow-up with `review_status` ≠ `closed` past `due_at` is shown as **Overdue** (icon + text). Follow-ups can be
created from a metric group with `failed > 0` or standalone against a project (`daily_entry_id` and `work_entry_id`
are optional), updated at `/followups/{id}` or `POST /followups/{id}/phase`, and linked to Action items.

## 4. Risk / blocker / dependency / action flow

Risk, blocker, or dependency is raised (from `/raid`, the project page, or a daily project-work toggle for blockers) →
owner + target date (mandatory for High/Critical risks) → linked action items (to a risk, blocker, follow-up,
milestone, or dependency) with due dates → overdue derived → health rules consume active critical/high items → closure
with evidence/resolution, audited.

## 5. Accounts, leaves, notifications, administration and overrides

A new user registers with an `@pfizer.com` email → the account is pending → the Admin activates it and confirms the
role (or rejects it) → the user signs in and updates phone details under **My Profile** (`/account/profile`). Forgotten
password → the user submits `/forgot-password` → the Admin approves or rejects from the pending-resets queue on
`/admin/users` and issues a one-time temporary password → the user must change it at the next sign-in. Ten failed
sign-ins lock the account for 30 minutes; the Admin can unlock it sooner.

Engineers log self-service time off under **Leave Tracker** (`/leaves`, visible on the Manager/Admin `/leaves/team`
calendar), and Automation Managers can submit custom role requests (`/roles/request`) for Admin approval on
`/admin/roles`. In-app notifications (header bell + `/notifications`) alert recipients on entry review/return,
follow-up assignment, and request decisions. The Admin manages users, teams, roles, lookups (`activity-types`,
`testing-categories`, `job-functions`), shared holidays (`/admin/calendar`), settings, backups, and progress/health
overrides; every change is audited. An in-app daily scheduler (~02:00 local time) creates a backup, prunes read
notifications older than 90 days, and reassesses health for active projects; Windows Task Scheduler or
`python -m app.cli backup` / `restore` can also be used (restore requires the app to be stopped).

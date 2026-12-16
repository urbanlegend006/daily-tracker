# End-to-End Workflows

## 1. Daily-entry workflow

```mermaid
flowchart TD
  A[Open app] --> B{Signed in?}
  B -- no --> C[Sign in or register on /login] --> D
  B -- yes --> D[Dashboard: today's entry card]
  D --> E{Entry for date exists?}
  E -- yes --> F[Open existing entry]
  E -- no --> G[New entry or copy previous]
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
  N --> O{Save draft or submit?}
  O -- draft --> P[(Draft saved, audit)]
  O -- submit --> Q{Errors?}
  Q -- yes --> R[Inline errors, values preserved] --> N
  Q -- no --> S[Confirm warnings] --> T[(Submitted, audit)]
  T --> U[Lead reviews: confirm flags, review / return]
  U -- return --> V[Engineer corrects] --> Q
  U -- reviewed --> W[(Reviewed)] --> X[(Locked)]
```

Review-state transitions: see [business-rules.md §2](./business-rules.md#2-daily-entry-lifecycle).

## 2. Project onboarding → reporting

```mermaid
flowchart LR
  A[Lead/Manager: Project request or Admin: Onboarding] --> B[(Project: active)]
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
  [*] --> pending_validation_lead_review: created from metric with failures
  pending_validation_lead_review --> under_investigation
  pending_engineer_review --> under_investigation
  pending_project_team_review --> under_investigation
  under_investigation --> action_identified
  action_identified --> resolved: resolution required
  under_investigation --> resolved
  resolved --> closed
  [*] --> not_required
```
Any non-terminal state past `due_at` is shown as **Overdue** (icon + text). Action items may be linked to a follow-up.

## 4. Risk / blocker / action flow

Risk or blocker is raised (from project page or from a project-work toggle) → owner + target date (mandatory for
High/Critical) → linked action items with due dates → overdue derived → health rules consume active critical/high
items → closure with evidence/resolution, audited.

## 5. Accounts, administration and overrides (single Admin)

A new user registers with an `@pfizer.com` email → the account is pending → the Admin activates it and confirms the
role (or rejects it) → the user signs in. Forgotten password → the user submits `/forgot-password` → the Admin approves
or rejects from the pending-resets queue on `/admin/users` and issues a one-time temporary password → the user must
change it at the next sign-in. Ten failed sign-ins lock the account for 30 minutes; the Admin can unlock it sooner.
The Admin manages users/teams/roles/lookups/settings and performs progress/health overrides; every change is audited.
An in-app daily scheduler (~02:00 local time) creates a backup, prunes read notifications older than 90 days, and
reassesses health for active projects; Windows Task Scheduler or `python -m app.cli backup` / `restore` can also be
used (restore requires the app to be stopped).

# Permissions

## 1. Model

- The *actor* is the signed-in user (email and password; see [security.md](./security.md)). Each account has one role:
  **Automation Engineer**, **Automation Lead**, **Automation Manager** or **Admin**. Registrations start as
  Automation Engineer; the Admin activates them and assigns the role. The Admin role belongs to the single `admin`
  account and can't be requested or assigned in the application.
- Effective permissions = union over the actor's roles of `role_permissions` (permission + scope); the widest
  scope wins.
- Central check: `app/permissions/policy.py` builds one `Access` object per request
  (`build_access(request, session, actor)`). Routes and templates call `access.require(code)`,
  `access.can(code)`, `access.can_on_entry(...)`, `access.can_on_project(...)` and the SQL scope helpers
  (`entry_condition`, `project_condition`, `user_condition`, `audit_condition`). No route or template compares role
  names; the only role-aware code is the policy module itself.
- **Admin-only** permissions (🛡) are effective only through the Admin role, even if a grant were added to another
  role. A denied request receives `403 admin_required` ("Only the Admin can do this") or `403 role_required`, which
  names the user's role and the roles that have the permission, and says to ask the Admin to change the role.
- Invariant checks that are not role-based always apply: no self-review, edit only in Draft/Returned by the owner,
  the Admin role can't be assigned in the UI, admin-only permissions can't be granted to other roles, and the Admin
  can't change their own status or role.

Scopes (narrow → wide):

| Scope | Meaning |
|---|---|
| `own` | Records the actor owns: their own daily entries; follow-ups and RAID items they created or own. |
| `project` | Projects the actor manages/leads (project manager, validation lead, engineering lead) or is actively assigned to. |
| `team` | Members of teams the actor belongs to, leads or manages (entries); for project-level permissions, as `project`. |
| `all` | Everything. |

## 2. Permission catalog and default matrix

Generated from `app/permissions/catalog.py`; `tests/unit/test_permissions.py` fails if this table and the catalog
diverge. The Admin can change non-🛡 grants for the three Automation roles on **Administration → Roles**.

| Permission | Description | Automation Engineer | Automation Lead | Automation Manager | Admin |
|---|---|---|---|---|---|
| `entry.create` | Create or copy own daily entries | own | own | own | all |
| `entry.edit` | Edit own Draft or Returned entries | own | team | team | all |
| `entry.submit` | Submit own entries | own | own | own | all |
| `entry.discard` | Discard never-submitted own drafts | own | own | own | all |
| `entry.view` | View daily entries in scope | own | team | team | all |
| `entry.review` | Review, return and comment on entries | — | team | team | all |
| `entry.lock` | Lock reviewed entries | — | team | team | all |
| `entry.unlock` | Return Reviewed or Locked entries | — | — | — | all 🛡 |
| `leave.manage_own` | Create, edit, and remove own leave plans | own | own | own | all |
| `leave.view_team` | View consolidated team leave calendar | — | — | all | all |
| `followup.create` | Create failed-test follow-ups | all | all | all | all |
| `followup.update` | Update failed-test follow-ups | own | team | team | all |
| `followup.review` | Resolve or close follow-ups | — | team | team | all |
| `project.view` | View projects | all | all | all | all |
| `project.onboard` | Onboard and edit projects | — | project | all | all |
| `project.create` | Create projects directly | — | — | — | all 🛡 |
| `project.request_create` | Submit project creation requests | — | all | all | all |
| `project.approve_request` | Approve or reject project requests | — | — | — | all 🛡 |
| `project.archive` | Archive or restore projects | — | — | — | all 🛡 |
| `assignment.manage` | Manage project assignments | — | project | all | all |
| `plan.manage` | Manage phases, milestones and deliverables | — | project | all | all |
| `progress.update` | Record progress snapshots | — | project | all | all |
| `progress.override` | Override project progress | — | — | — | all 🛡 |
| `health.update` | Recalculate project health | — | project | all | all |
| `health.override` | Override project health | — | — | — | all 🛡 |
| `raid.create` | Create risks, blockers, dependencies and actions | all | all | all | all |
| `raid.manage` | Edit and close risks, blockers, dependencies and actions | own | project | all | all |
| `capacity.manage` | Manage per-user standard hours | — | — | team | all |
| `dashboard.personal` | Personal dashboard | own | own | own | all |
| `dashboard.team` | Lead and manager dashboard | — | team | team | all |
| `report.view` | View reports and project progress | own | team | team | all |
| `report.export` | Export filtered data to CSV | own | team | team | all |
| `audit.view` | View audit history | — | — | team | all |
| `comment.create` | Comment on entries, tasks, projects, follow-ups, and RAID items | all | all | all | all |
| `role.request` | Request new roles for Admin approval | — | — | all | all |
| `admin.users` | Manage users and role membership | — | — | — | all 🛡 |
| `admin.roles` | Manage role permission grants | — | — | — | all 🛡 |
| `admin.lookups` | Manage lookup values | — | — | — | all 🛡 |
| `admin.settings` | Manage application settings | — | — | — | all 🛡 |
| `admin.backup` | Create database backups | — | — | — | all 🛡 |

🛡 = admin-only. Project progress and health overrides, entry unlock and project archive are intentionally restricted
to the Admin.

## 3. Navigation visibility

| Navigation | Required permission |
|---|---|
| Dashboard | `dashboard.personal` (team section if `dashboard.team`) |
| My Daily Activity, New Daily Entry | `entry.create` (hidden for Admin) |
| Leave Tracker (`/leaves`) | `leave.manage_own` (hidden for Admin) |
| Team Leave Calendar (`/leaves/team`) | `dashboard.team` |
| Activity Search, Follow-ups | `entry.view` |
| Projects | `project.view` |
| Project Requests (`/project-requests`) | `project.request_create` (hidden for Admin) |
| Project Requests (`/admin/project-requests`) | `project.approve_request` (Admin) |
| Project Onboarding (`/projects/onboard`) | `project.create` (Admin) |
| Project Dashboard, Reports | `report.view` |
| Risks and Actions | `raid.create` (or `raid.manage`) |
| Team Capacity (`/capacity`) | `capacity.manage` |
| Capacity Forecast (`/capacity/forecast`) | `dashboard.team` |
| Request Role (`/roles/request`) | `role.request` (hidden for Admin) |
| Administration (`/admin`, `/admin/teams`, etc.) | `admin.users` (hub) and per-section `admin.*` |
| Audit History | `audit.view` |

Controls inside pages follow the same rule: buttons for actions the actor cannot perform are not rendered.

## 4. The Admin account

There is one Admin account, `admin`. In production (`python -m app.cli create-admin`), it has no default
password: the command prints a random one-time password that must be changed at the first sign-in, and production mode
refuses to start until it has been changed. In development (`APP_ENV=development`), `seed-dev-admin` creates
`admin` / `admin` and requires a password change at first sign-in (`seed-demo` keeps `admin` / `admin` and seeds the four `demo.*@pfizer.com` accounts with `Demo-Pass-123` without requiring a change). `reset-admin-password` and `unlock-user admin` recover
the account on the host. Azure AD may replace local sign-in in a future release.

## 5. Tests

`tests/unit/test_permissions.py` checks catalog consistency, that admin-only permissions are reserved for the Admin
role, the role names, the expected role capabilities, and that this document lists every permission.
Integration tests (`tests/integration/test_pages.py`, `test_auth.py`, `test_projects_raid.py`, `test_platform.py`)
verify role-based visibility, scoped search/export results, account management and admin-only actions.

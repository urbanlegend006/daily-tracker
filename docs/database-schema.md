# Database Schema (MySQL operational + audit DB / SQLite fallback)

Operational, audit, and request-history data use the SQLAlchemy URL in `DATABASE_URL` (MySQL Community 8.4/InnoDB
for the migration target; SQLite at `DATABASE_PATH` remains a development fallback). In SQLite fallback mode, audit
events and request activity can also live in `AUDIT_DATABASE_PATH`. Alembic manages the database schema (including
revision `c4e92b17a65d`, which creates the audit and retention tables in MySQL).

## 0. Implemented schema — differences from the original design

The ORM models in `app/models` and Alembic migration chain are authoritative; SQLite migrations are upgraded in place,
while a clean MySQL database is initialized from current metadata at the baseline migration. The importer preserves
existing IDs and checks row counts and relationships.
Where the design below is broader, the implementation is:

| Design item | Implemented as |
|---|---|
| `HoursMinutes` / `BasisPoints` TypeDecorators | Plain `INTEGER` columns suffixed `_min` / `_bp`; conversion happens in services and `app/utils/formatting.py`. |
| Lookup tables | `activity_types` (with `is_testing`) and `testing_categories` are configurable tables. Execution types, failure categories, risk categories, dependency types, phase templates and business units are fixed code lists with labels in `app/domain/choices.py`; `projects.business_unit` is free text. |
| `project_progress_weights`, `progress_dimensions` | Weights stored as JSON on `project_progress_configurations.weights` (dimension code → basis points); the row with `project_id IS NULL` is the default. Dimensions are defined in `app/services/progress.py::DIMENSIONS`. |
| `projects.current_phase_id` | `projects.current_phase` text; phases live in `project_phases`. |
| Audit metadata **M** | `created_at`/`updated_at` on all business tables; `created_by_id` on projects, follow-ups, RAID items, snapshots and health history; `updated_by_id` on projects. |
| Soft delete **S** | `archived_at` only (actor and reason are in the audit log). |
| `version_id_col` | `version` integer incremented by services; forms send it back and `check_version` raises 409 on mismatch. |
| Constraint naming convention | Explicit names on CHECK constraints; indexes use SQLAlchemy defaults. |
| `review_comments.action` | `comment`, `return`, `review`, `lock`, `unlock`. |
| `blockers` | Adds `daily_entry_id`, `work_entry_id` (SET NULL) and `created_by_id`; created automatically from blocked project work. |
| `action_items` | CHECK allows at most one related item and requires `completion_date` when done. |

## 1. Conventions

| Convention | Rule |
|---|---|
| Primary keys | `id INTEGER PRIMARY KEY` (SQLAlchemy `Integer`, autoincrement; MySQL uses `AUTO_INCREMENT`). |
| Codes | Logic-bearing statuses stored as `VARCHAR(32)` codes with `CHECK (col IN (...))`. |
| Dates | `Date` → native SQL `DATE` (`YYYY-MM-DD`). |
| Timestamps | `DateTime(timezone=True)` → UTC timestamps; MySQL `DATETIME` does not retain a timezone marker. |
| Hours | Integer minutes, Python `Decimal` hours. Columns suffixed `_min`. |
| Percent inputs | Integer 0–10000 (= 0–100.00 %), Python `Decimal`. Columns suffixed `_bp`. |
| Booleans | SQL `BOOLEAN` (SQLite stores `INTEGER` 0/1). |
| JSON | SQLAlchemy `JSON` for operational settings and domain metadata; audit details are JSON in SQLite. |
| **M** (metadata) | `created_at` (NOT NULL, default now UTC), `created_by_id` (FK users, NULL for system/seed), `updated_at` (NOT NULL), `updated_by_id` (FK users NULL). |
| **V** (versioned) | `version INTEGER NOT NULL DEFAULT 1` — SQLAlchemy `version_id_col` (optimistic concurrency). |
| **S** (soft delete) | `archived_at` (NULL), `archived_by_id` (FK users NULL), `archive_reason VARCHAR(500)` NULL. Normal queries filter `archived_at IS NULL`. |
| FK `ON DELETE` | Default `RESTRICT` (no hard deletes of referenced business data). `CASCADE` only for pure child/junction rows noted below. |
| Naming | Constraint naming convention set on `MetaData` (`pk_%(table_name)s`, `fk_…`, `ck_…`, `uq_…`, `ix_…`) for stable Alembic diffs. |

Priorities everywhere: `low`, `medium`, `high`, `critical` (CHECK). Severity everywhere: same four codes.

## 2. Entity-relationship diagram

```mermaid
erDiagram
  users ||--o{ user_roles : has
  roles ||--o{ user_roles : grants
  roles ||--o{ role_permissions : includes
  permissions ||--o{ role_permissions : in
  teams ||--o{ user_team_assignments : has
  users ||--o{ user_team_assignments : member
  projects ||--o{ project_assignments : staffs
  users ||--o{ project_assignments : assigned
  projects ||--o{ project_phases : has
  projects ||--o{ project_milestones : has
  project_milestones ||--o{ milestone_dependencies : depends
  projects ||--o{ project_deliverables : has
  projects ||--o| project_progress_configurations : configures
  project_progress_configurations ||--o{ project_progress_weights : weights
  projects ||--o{ project_progress_snapshots : snapshots
  projects ||--o{ project_health_history : health
  projects ||--o{ project_status_history : status
  users ||--o{ daily_entries : records
  teams ||--o{ daily_entries : for
  daily_entries ||--o{ project_work_entries : contains
  projects ||--o{ project_work_entries : on
  activity_types ||--o{ project_work_entries : typed
  project_work_entries ||--o{ test_metric_entries : measures
  testing_categories ||--o{ test_metric_entries : category
  execution_types ||--o{ test_metric_entries : exec
  test_metric_entries ||--o{ failure_follow_ups : raises
  daily_entries ||--o{ review_comments : reviewed
  projects ||--o{ risks : has
  projects ||--o{ blockers : has
  projects ||--o{ dependencies : has
  projects ||--o{ action_items : has
  risks ||--o{ action_items : mitigates
  blockers ||--o{ action_items : resolves
  failure_follow_ups ||--o{ action_items : follows
  users ||--o{ audit_logs : acts
```

## 3. Identity and organisation

### roles
Purpose: role catalogue. Seeded: `engineer` (Automation Engineer), `lead` (Automation Lead), `manager`
(Automation Manager), `admin` (Admin).
| Column | Type | Null | Notes |
|---|---|---|---|
| id | Integer PK | N | |
| code | String(32) | N | UQ |
| name | String(80) | N | |
| description | String(500) | Y | |
| is_system | Boolean | N | default 1; system roles cannot be deleted/renamed (code) |
| M, V | | | |

### permissions
| Column | Type | Null | Notes |
|---|---|---|---|
| id | Integer PK | N | |
| code | String(64) | N | UQ, e.g. `entry.review` |
| description | String(300) | N | |
| requires_admin | Boolean | N | default per permission catalogue; effective only through the Admin role |
| supports_scope | Boolean | N | whether role grant carries a scope |

### role_permissions (junction)
`role_id` FK roles CASCADE, `permission_id` FK permissions CASCADE, `scope` String(16) CHECK in (`own`,`team`,`project`,`all`), PK(role_id, permission_id).

### users
Profile only; passwords live in `user_credentials`.
| Column | Type | Null | Notes |
|---|---|---|---|
| id | Integer PK | N | |
| username | String(64) | N | UQ, lowercase slug |
| display_name | String(120) | N | IX |
| email | String(254) | Y | lowercase sign-in email (`@pfizer.com`); UQ; NULL only for the `admin` account |
| job_title | String(100) | Y | default "role for the day" |
| standard_daily_hours_min | HoursMinutes | Y | per-user override of workday; CHECK 0–1440 |
| is_active | Boolean | N | IX; true only when `account_status = 'active'`; inactive users can't sign in or be assigned |
| is_system | Boolean | N | reserved for non-interactive system users (can't sign in) |
| account_status | String(16) | N | CHECK in (`pending`,`active`,`rejected`,`deactivated`) |
| requested_role | String(32) | Y | role code requested at registration; cleared on activation |
| M, V | | | |

### user_roles
`user_id` FK CASCADE, `role_id` FK RESTRICT, PK(user_id, role_id), `granted_at`, `granted_by_id`.
Cross-row invariant enforced by the user/role service: exactly two users can have the `admin` role; each must have a
distinct non-null `windows_principal`. The Admin grant and principal mapping are provisioned by a host-side setup
command and cannot be granted or changed through ordinary in-app role management.

### teams
`id`, `code` UQ String(32), `name` String(120) N, `description`, `lead_user_id` FK users NULL, `manager_user_id` FK users NULL, `is_active` Boolean IX, M, V, S.

### user_team_assignments
| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| user_id | FK users | N | IX |
| team_id | FK teams | N | IX |
| start_date | Date | N | |
| end_date | Date | Y | CHECK end_date IS NULL OR end_date >= start_date |
| is_primary | Boolean | N | at most one active primary per user (service rule) |
| M, V | | | |

## 4. Lookups (configurable, never hard-coded in templates)

All lookup tables share: `id`, `code` String(48) UQ, `label` String(120) N, `description` NULL, `sort_order` Integer N default 0, `is_active` Boolean N, M, V.

| Table | Extra columns | Seeded values |
|---|---|---|
| activity_types | `is_testing` Boolean (enables metric section by default), `counts_as_project` Boolean | 24 values from spec §12 |
| testing_categories | — | UI, API, Integration, Database, Mobile, Performance, Security, Accessibility, Other |
| execution_types | — | Manual, Automated, Mixed |
| phase_templates | `default_order` | Initiation, Requirements & Planning, Test Design, Environment & Data, Test Execution, Automation, Defect Resolution, Validation & Sign-off, Closure |
| failure_categories | — | Product defect suspected, Script failure, Data, Environment, Requirement gap, Configuration, Unknown |
| risk_categories | — | Schedule, Resource, Technical, Environment, Requirement, Quality, Vendor/External, Other |
| dependency_types | — | Environment, Data, Team, Vendor, Approval, Build/Release, Other |
| business_units | — | seeded with "Engineering" (editable) |
| progress_dimensions | `default_weight_bp`, `source` CHECK in (`metric`,`manual`) | see business-rules §5 |

## 5. Projects

### projects
| Column | Type | Null | Constraints / notes |
|---|---|---|---|
| id | PK | | |
| code | String(32) | N | UQ |
| name | String(200) | N | IX |
| description | Text | Y | |
| business_unit_id | FK business_units | Y | |
| customer | String(200) | Y | |
| project_manager_id, validation_lead_id, engineering_lead_id | FK users | Y | IX each |
| start_date | Date | N | |
| planned_end_date | Date | N | CHECK planned_end_date >= start_date |
| actual_end_date | Date | Y | CHECK actual_end_date IS NULL OR >= start_date |
| current_phase_id | FK project_phases | Y | `use_alter=True` (circular) |
| status | String(32) | N | CHECK in (`proposed`,`onboarding`,`active`,`on_hold`,`completed`,`cancelled`,`archived`); IX |
| current_health | String(32) | N | CHECK in (`not_assessed`,`green`,`amber`,`red`,`on_hold`,`completed`); IX; **denormalised** = latest effective health (written only by health service) |
| priority | String(16) | N | priority CHECK |
| total_planned_effort_min | HoursMinutes | N | default 0, CHECK ≥ 0 |
| total_planned_capacity_min | HoursMinutes | N | CHECK ≥ 0 |
| planned_team_size | Integer | N | CHECK ≥ 0 |
| planned_test_cases, planned_ui_test_cases, planned_api_test_cases, planned_integration_test_cases, planned_automation_candidates | Integer | N | default 0, CHECK ≥ 0 each |
| initial_scope, success_criteria | Text | Y | |
| reporting_frequency | String(16) | N | CHECK in (`daily`,`weekly`,`biweekly`,`monthly`) |
| baseline_completion_bp | BasisPoints | N | default 0, CHECK 0–10000 |
| M, V, S | | | |

### project_status_history
`id`, `project_id` FK CASCADE IX, `from_status`, `to_status`, `reason` String(500), `changed_at`, `changed_by_id`.

### project_assignments
| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| project_id | FK projects | N | IX |
| user_id | FK users | N | IX |
| project_role | String(32) | N | CHECK in (`engineer`,`automation_engineer`,`validation_lead`,`project_lead`,`manager`,`reviewer`,`other`) |
| allocation_bp | BasisPoints | N | CHECK 0–10000 |
| planned_allocation_min | HoursMinutes | Y | CHECK ≥ 0 |
| start_date | Date | N | |
| end_date | Date | Y | CHECK end ≥ start |
| is_active | Boolean | N | IX |
| notes | String(1000) | Y | |
| M, V | | | |
Index `ix_assign_user_dates (user_id, start_date, end_date)`. Overlap (same user+project, overlapping dates) and total allocation > 100 % across projects on any date are **service** validations (error / warning respectively).

### project_phases
`id`, `project_id` FK CASCADE IX, `phase_template_id` FK NULL, `name` String(120) N, `sequence` Integer N, `planned_start_date`, `planned_end_date`, `actual_start_date`, `actual_end_date` (Date NULL; CHECK end ≥ start for each pair), `progress_bp` BasisPoints default 0 CHECK 0–10000, `status` CHECK in (`not_started`,`in_progress`,`completed`,`on_hold`,`cancelled`), M, V. UQ(project_id, sequence).

### project_milestones
| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| project_id | FK | N | IX |
| phase_id | FK project_phases | Y | |
| name | String(200) | N | |
| description | Text | Y | |
| planned_start_date, planned_completion_date | Date | Y / N | CHECK completion ≥ start |
| actual_completion_date | Date | Y | |
| weight_bp | BasisPoints | N | default 0, CHECK 0–10000 |
| progress_bp | BasisPoints | N | CHECK 0–10000 |
| status | String(32) | N | CHECK in (`not_started`,`in_progress`,`completed`,`delayed`,`blocked`,`on_hold`,`cancelled`); IX |
| owner_id | FK users | Y | |
| priority | String(16) | N | priority CHECK |
| comments | Text | Y | |
| M, V, S | | | |
Index `(project_id, planned_completion_date, status)` for overdue queries.

### milestone_dependencies
`milestone_id` FK CASCADE, `depends_on_milestone_id` FK CASCADE, PK(both), CHECK milestone_id <> depends_on_milestone_id; service rejects cycles and cross-project links.

### project_deliverables
`id`, `project_id` FK IX, `milestone_id` FK NULL, `name` String(200) N, `description`, `owner_id` FK NULL, `planned_date` Date N, `actual_date` Date NULL, `status` CHECK in (`not_started`,`in_progress`,`delivered`,`accepted`,`rejected`,`cancelled`), `completion_bp` CHECK 0–10000, `acceptance_criteria` Text, `acceptance_status` CHECK in (`pending`,`accepted`,`rejected`,`not_applicable`), `comments`, M, V, S.

## 6. Progress and health

### project_progress_configurations
`id`, `project_id` FK projects **NULL** (NULL row = global default; UQ on project_id where not null + single global row enforced by partial unique index), `method` CHECK in (`weighted_dimensions`,`milestone_weighted`), `rule_version` String(32) N, `effective_from` Date N, M, V.

### project_progress_weights
`id`, `configuration_id` FK CASCADE, `dimension_id` FK progress_dimensions, `weight_bp` CHECK 0–10000, `is_active` Boolean. UQ(configuration_id, dimension_id). Service rule: active weights sum = 10000.

### project_progress_snapshots
| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| project_id | FK | N | |
| snapshot_date | Date | N | UQ(project_id, snapshot_date) — re-snapshot same day updates via new version, prior values in audit |
| planned_overall_bp, calculated_overall_bp, approved_overall_bp | BasisPoints | Y | null = not applicable |
| phase_progress_bp, milestone_progress_bp, test_planning_bp, test_design_bp, test_execution_bp, automation_bp, defect_resolution_bp | BasisPoints | Y | dimension values |
| manual_dimension_values | JSON | Y | lead-entered values for `manual` dimensions |
| planned_effort_to_date_min, actual_effort_to_date_min, effort_remaining_min | HoursMinutes | Y | |
| schedule_variance_bp | Integer (signed bp) | Y | actual − planned |
| effort_variance_min | Integer (signed minutes) | Y | actual − planned |
| forecast_completion_date | Date | Y | |
| accomplishments, work_pending, next_steps | Text | Y | |
| rule_version | String(32) | N | e.g. `progress-v1` |
| is_override | Boolean | N | |
| override_value_bp | BasisPoints | Y | |
| override_reason | String(1000) | Y | CHECK (is_override = 0) OR (override_reason IS NOT NULL AND length(trim(override_reason)) >= 10) |
| overridden_by_id | FK users | Y | |
| overridden_at | DateTime | Y | |
| override_review_date | Date | Y | required when override (CHECK) |
| M, V | | | |
Index `(project_id, snapshot_date DESC)`.

### project_health_history
| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| project_id | FK | N | IX(project_id, assessed_at) |
| assessed_at | DateTime | N | |
| as_of_date | Date | N | |
| calculated_health | String(32) | N | health CHECK |
| triggered_rules | JSON | N | list of `{code, level, message, observed, threshold}` |
| thresholds_used | JSON | N | snapshot of thresholds |
| rule_version | String(32) | N | `health-v1` |
| is_override | Boolean | N | |
| override_health | String(32) | Y | health CHECK |
| override_reason | String(1000) | Y | CHECK as above |
| override_by_id | FK | Y | |
| override_expires_on | Date | Y | required when override |
| effective_health | String(32) | N | override if active else calculated; IX |
| trigger_source | String(16) | N | CHECK in (`snapshot`,`manual`,`scheduled`,`override`) |
| created_by_id | FK | Y | |

## 7. Daily activity

### daily_entries
| Column | Type | Null | Constraints / notes |
|---|---|---|---|
| id | PK | | |
| user_id | FK users | N | IX |
| team_id | FK teams | N | IX |
| work_date | Date | N | IX |
| job_function | String(100) | N | "role for the day" |
| standard_capacity_min | HoursMinutes | N | CHECK 0–1440 |
| leave_min, holiday_min, training_min, meeting_min, admin_min, support_min, other_non_project_min | HoursMinutes | N | default 0; CHECK ≥ 0 each |
| overtime_explanation | String(1000) | Y | |
| day_status | String(32) | N | CHECK in (`completed_as_planned`,`partially_completed`,`blocked`,`on_leave`) |
| general_notes | Text | Y | |
| status | String(16) | N | CHECK in (`draft`,`submitted`,`reviewed`,`returned`,`locked`); IX |
| submitted_at, reviewed_at, locked_at | DateTime | Y | |
| reviewed_by_id, locked_by_id | FK users | Y | CHECK reviewed_by_id IS NULL OR reviewed_by_id <> user_id (no self-review) |
| review_comments | Text | Y | latest summary; full thread in review_comments |
| copied_from_entry_id | FK daily_entries | Y | |
| **Derived (written only by capacity calculation service):** calc_project_min, calc_non_project_min, calc_total_recorded_min, calc_available_min, calc_productive_min, calc_overtime_min, calc_unaccounted_min | Integer | N | CHECK ≥ 0; CHECK calc_total_recorded_min + leave_min + holiday_min <= max_daily_minutes (1440 by default, enforced in service; DB CHECK at 1440) |
| has_assignment_warning | Boolean | N | any child work entry flagged |
| M, V, S | | | |
Unique: `uq_daily_entry_user_date` = UNIQUE(user_id, work_date) **WHERE archived_at IS NULL** (partial index).
Indexes: `(work_date, user_id)`, `(team_id, work_date)`, `(status, work_date)`, `created_at`.
Percentages (capacity utilization, project allocation utilization) are **not stored**; computed from calc_* columns.

### project_work_entries
| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| daily_entry_id | FK daily_entries **CASCADE** (only while Draft; service prevents deletion otherwise) | N | IX |
| project_id | FK projects | N | IX |
| phase_id | FK project_phases | Y | IX |
| workstream, module, feature_component | String(120) | Y | |
| activity_type_id | FK activity_types | N | IX |
| title | String(200) | N | |
| description | Text | Y | |
| hours_min | HoursMinutes | N | CHECK 0–1440 |
| work_completed, work_pending, next_planned_activity, progress_made | Text | Y | |
| work_item_progress_bp | BasisPoints | Y | CHECK 0–10000 |
| status | String(16) | N | CHECK in (`not_started`,`in_progress`,`completed`,`blocked`,`on_hold`,`cancelled`); IX |
| has_blocker, has_risk, has_dependency | Boolean | N | IX(has_blocker), IX(has_risk) |
| comments | Text | Y | |
| assignment_warning | Boolean | N | user not assigned on work_date |
| assignment_confirmed_by_id | FK users | Y | |
| assignment_confirmed_at | DateTime | Y | |
| sort_order | Integer | N | |
| M, V | | | |

### test_metric_entries
| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| project_work_entry_id | FK CASCADE (Draft only, as above) | N | IX |
| testing_category_id | FK testing_categories | N | IX |
| execution_type_id | FK execution_types | N | IX |
| test_suite, module, feature, component | String(120) | Y | |
| planned, designed, reviewed, automation_candidates, automated, executed, passed, failed, blocked, skipped, not_run, defects_raised, defects_retested, defects_closed, scripts_created, scripts_updated, scripts_executed | Integer | N | default 0, CHECK ≥ 0 each |
| | | | CHECK passed + failed + blocked + skipped <= executed |
| variance_explanation | String(1000) | Y | required by service when executed > planned (planned>0) or automated > automation_candidates |
| notes | Text | Y | |
| M, V | | | |
Rates are never stored.

### failure_follow_ups
| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| project_id | FK | N | IX |
| daily_entry_id | FK | N | IX |
| project_work_entry_id | FK | N | |
| test_metric_entry_id | FK | Y | |
| failure_summary | String(1000) | N | |
| affected_tests | Integer | N | CHECK ≥ 1 |
| failure_category_id | FK failure_categories | N | |
| root_cause_status | String(32) | N | CHECK in (`not_started`,`under_investigation`,`product_defect`,`test_script_defect`,`test_data_issue`,`environment_issue`,`requirement_issue`,`configuration_issue`,`expected_behavior`,`other`,`confirmed`,`resolved`) |
| review_status | String(40) | N | CHECK in (`not_required`,`pending_engineer_review`,`pending_validation_lead_review`,`pending_project_team_review`,`under_investigation`,`action_identified`,`resolved`,`closed`); IX |
| review_owner_id | FK users | N | IX |
| action_owner_id | FK users | Y | |
| target_review_date | Date | N | |
| target_review_time | Time | Y | default 22:00 Asia/Kolkata (`end_of_day_time` setting) |
| due_at | DateTime (UTC) | N | IX; derived from date+time in display TZ by service |
| completed_at | DateTime | Y | |
| priority | String(16) | N | |
| resolution | Text | Y | required when review_status in (resolved, closed) |
| reference_link | String(500) | Y | validated `http(s)://` or UNC/file path text; rendered as text link with `rel=noopener` |
| comments | Text | Y | |
| M, V, S | | | |
CHECK affected_tests ≤ linked metric's failed is a **service** rule (cross-table).

### review_comments
`id`, `daily_entry_id` FK CASCADE IX, `author_id` FK N, `action` CHECK in (`comment`,`return`,`review`,`lock`,`unlock`), `body` Text N, `created_at`.

## 8. Risks, blockers, dependencies, actions

### risks
`id`, `project_id` FK IX, `title` String(200) N, `description`, `category_id` FK risk_categories, `probability` Integer CHECK 1–5, `impact` Integer CHECK 1–5, `risk_score` Integer N (= probability × impact, CHECK risk_score = probability * impact), `severity` String(16) (derived from configurable bands by service; IX), `mitigation_plan`, `contingency_plan`, `owner_id` FK, `target_date` Date, `status` CHECK in (`open`,`monitoring`,`mitigated`,`occurred`,`closed`) IX, `identified_date` Date N, `closed_date` Date NULL, M, V, S.
Service: High/Critical risks require owner and target date.

### blockers
`id`, `project_id` FK IX, `daily_entry_id` FK NULL, `project_work_entry_id` FK NULL, `title`, `description`, `severity` IX, `owner_id` FK, `identified_date` N, `target_resolution_date`, `actual_resolution_date`, `status` CHECK in (`open`,`in_progress`,`resolved`,`closed`) IX, `resolution`, M, V, S.

### dependencies
`id`, `project_id` FK IX, `dependency_type_id` FK, `is_external` Boolean, `owner_id` FK NULL, `owner_text` String(200) NULL (external party), `description` N, `required_by_date` Date, `status` CHECK in (`open`,`in_progress`,`met`,`late`,`cancelled`) IX, `impact_if_delayed` Text, `comments`, M, V, S.

### action_items
| Column | Type | Null | Notes |
|---|---|---|---|
| id, project_id (IX) | | N | |
| risk_id, blocker_id, follow_up_id, milestone_id, dependency_id | FK each | Y | CHECK at most one non-null |
| description | String(1000) | N | |
| owner_id | FK | N | IX |
| assigned_date | Date | N | |
| due_date | Date | N | IX |
| priority | String(16) | N | |
| status | String(16) | N | CHECK in (`open`,`in_progress`,`done`,`cancelled`) IX |
| completion_date | Date | Y | required when done |
| closure_evidence | String(1000) | Y | |
| comments | Text | Y | |
| M, V, S | | | |
Overdue is never stored (computed: `due_date < today AND status IN ('open','in_progress')`).

## 9. System

### app_settings
`key` String(64) PK, `value` JSON N, `value_type` CHECK in (`int`,`decimal`,`bool`,`string`,`list`,`time`,`json`), `description`, `updated_at`, `updated_by_id`, `version`. Every change audited with previous/new values.

### audit_logs (legacy, append-only, read-only)
No longer written. Existing rows are copied once to `audit_events` by `app.cli init-db` and kept here unchanged.

| Column | Type | Null | Notes |
|---|---|---|---|
| id | PK | | |
| occurred_at | DateTime | N | IX |
| actor_user_id | Integer | Y | IX; no foreign key, so profiles can be removed without touching history |
| entity_type | String(64) | N | IX(entity_type, entity_id) |
| entity_id | Integer | Y | |
| action | String(32) | N | CHECK in (`create`,`update`,`submit`,`review`,`return`,`lock`,`unlock`,`override`,`archive`,`restore`,`controlled_delete`,`status_transition`,`assignment_change`,`settings_change`,`identity_select`,`backup`,`restore_db`) (historical values) |
| changed_fields | JSON | Y | |
| previous_values | JSON | Y | |
| new_values | JSON | Y | |
| reason | String(1000) | Y | |
| correlation_id | String(36) | N | |
| client_ip | String(45) | Y | |
| user_agent | String(200) | Y | truncated |
| authenticated_windows_principal | String(200) | Y | historical: set by the former IIS setup |

### Audit tables (`audit_events`, `request_logs`)
- In MySQL mode, `audit_events`, `request_logs`, `audit_logs`, and `activity_retention` reside in the operational MySQL
  database (created by Alembic revision `c4e92b17a65d`). In SQLite fallback mode, they live in `AUDIT_DATABASE_PATH`
  (or the SQLite operational file when configured identically).
- `audit_events`: the `audit_logs` columns without a foreign key to `users`, plus `actor_name` and `actor_role`
  snapshots, a unique `event_uid` and `legacy_id`. In MySQL mode, written in the same InnoDB transaction as the
  operational change.
- `request_logs`: one row per request (except `/static/*` and `/health`): `occurred_at`, `request_id`, actor id, name
  and role, `method`, `path`, `query_string`, `status_code`, `duration_ms`, `client_ip`, `user_agent`,
  `windows_principal` (historical). Request bodies and cookies are never stored.
- In SQLite mode, triggers `audit_events_no_update/no_delete` and `request_logs_no_update` make both tables append-only,
  and `request_logs_no_delete` only allows deleting rows older than `activity_retention.cutoff` (retention export).

### activity_retention
Single row (`id` = 1), `cutoff` DateTime N. Triggers reject a cutoff later than one day ago, any move backwards and
deletion.

### user_credentials
`id` PK, `user_id` FK users CASCADE UQ, `password_hash` String(255) N (Argon2id), `must_change_password` Boolean N,
`failed_attempts` Integer N, `locked_until` DateTime Y, `password_changed_at` DateTime N, `last_sign_in_at` DateTime Y,
`session_version` Integer N (bumped to end other sessions). Kept apart from `users` so Azure AD can replace it.

### id_floors
`table_name` String(64) PK, `last_id` Integer N: the highest primary key ever issued per table. New rows get IDs above
it; restore raises it to the pre-restore maximum. Audit tables are not tracked.

### idempotency_keys
PK(`user_id`, `key` String(128)), `method`, `path`, `created_at`: optional API `Idempotency-Key` values, stored in the
same transaction as the change.

### form_submission_tokens (duplicate-submission guard)
`token` String(64) PK, `user_id` FK, `purpose` String(64), `created_at`, `consumed_at` NULL. Pruned after 2 days.

## 10. Index summary (common searches)

| Search | Index |
|---|---|
| Work date / engineer | `ix_daily_work_date_user (work_date, user_id)` |
| Team | `ix_daily_team_date (team_id, work_date)` |
| Entry status | `ix_daily_status_date (status, work_date)` |
| Project | `ix_pwe_project (project_id, daily_entry_id)` |
| Activity type | `ix_pwe_activity_type` |
| Due date | `ix_followup_due_at`, `ix_action_due_date`, `ix_milestone_project_due` |
| Review status | `ix_followup_review_status` |
| Project health / status | `ix_projects_current_health`, `ix_projects_status` |
| Archived state | `archived_at` indexed on daily_entries, projects, risks, blockers, action_items |
| Created timestamp | `created_at` on daily_entries, audit_logs (`occurred_at`) |

## 11. Archive / delete behaviour

| Entity | Behaviour |
|---|---|
| Daily entry (never submitted, Draft) | Owner may discard → controlled delete (hard delete with CASCADE to children) + audit snapshot of full content. |
| Daily entry (ever submitted) | No delete; Admin archive only, audited. |
| Project-work / metric rows | Removable only while parent entry is Draft/Returned (audited as update of parent). |
| Projects, milestones, deliverables, RAID, follow-ups | Archive / restore (audited). |
| Users, teams, lookups | Deactivate (`is_active=0`); never deleted when referenced. |
| Audit logs | Immutable. |

# Acceptance-Criteria Matrix

Maps spec §41 (Definition of Done), the §21/§34 acceptance scenario and §34 edge cases to automated verification.
All tests run with `.\.venv\Scripts\python.exe -m pytest`.

## 1. Definition of Done (spec §41)

| # | Criterion | Verification |
|---|---|---|
| D1 | App starts with documented commands | README commands (`app.cli init-db`, `seed`, `create-admin`, Uvicorn); `/health`; browser tests start Uvicorn (`tests/e2e/test_browser_*.py`) |
| D2 | `data.db` created via migrations | `test_platform.py::test_migrations_create_complete_schema_on_clean_database` (also asserts no model drift); all tests use a migrated template DB |
| D3 | FK enforcement active | same test (`foreign_keys_enabled`), `test_database_constraints_are_enforced` |
| D4 | Dependencies free/OSS | [open-source-dependencies.md](./open-source-dependencies.md), [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) |
| D5 | Static assets local | Templates reference only `/static/...`; CSP `default-src 'self'`; browser tests assert no console errors |
| D6 | Runs offline after installation | No runtime network calls; CDN-based Swagger UI disabled; vendored assets |
| D7 | No AI/LLM/ML | `tools/check_no_ai.py`; `test_exports_settings_ai.py::test_repository_passes_ai_prohibition_check` |
| D8 | Project can be onboarded | `test_projects_raid.py::test_onboarding_creates_project_phases_and_history`, acceptance test |
| D9 | Users assigned to projects | `test_projects_raid.py::test_assignments_validate_overlap_and_allocation`, acceptance test |
| D10–D13 | Daily entry with multiple projects and multiple metric groups; UI and API separate | `test_entry_workflow.py::test_draft_with_multiple_projects_and_separate_metric_groups`, acceptance test |
| D14 | Hours and utilization correct | `test_calculations.py`, `test_entry_workflow.py::test_totals_partial_uses_server_calculations` |
| D15 | Failed tests → structured follow-ups | `test_projects_raid.py::test_followups_from_failed_metrics`, acceptance test |
| D16 | Draft, Submitted, Reviewed, Returned, Locked | `test_entry_review_workflow.py`, `test_entry_workflow.py::test_submit_then_resubmit_after_return`, `test_entry_transitions.py` |
| D17–D18 | Search by date and engineer; by project | `test_search_exports.py::test_search_by_date_and_engineer_returns_full_detail`, `test_search_filters_sorting_pagination_and_empty_state` |
| D19–D21 | Progress onboarding → today; progress and health history retained | `test_projects_raid.py::test_snapshot_health_history_and_overrides`, `test_search_exports.py::test_project_search_and_progress_view` |
| D22 | RAID structured | `test_projects_raid.py::test_risks_actions_and_overdue`, `test_engineer_raid_ownership_rules` |
| D23 | CSV exports | `test_search_exports.py::test_csv_exports_match_recorded_values` (all ten datasets) |
| D24 | Audit history | `test_platform.py::test_audit_history_is_read_only_and_records_details`, audit assertions in workflow tests |
| D25 | John scenario produces expected results | `tests/e2e/test_acceptance.py::test_john_acceptance_scenario` |
| D26 | Critical unit, integration and browser tests pass | `.\.venv\Scripts\python.exe -m pytest` |
| D27 | Setup, usage, testing, backup, restore, troubleshooting documented | [README.md](../README.md), [user-guide.md](./user-guide.md), [admin-guide.md](./admin-guide.md), [operations.md](./operations.md) |
| D28–D29 | No known critical defects; setup from docs only | Release review |

## 2. John acceptance scenario (spec §21, §34) — expected values

| Check | Expected |
|---|---|
| Daily entries for John on 2026-11-16 | 1, status Submitted |
| Project-work entries | 2 (Project 1: 4 h, Project 2: 4 h) |
| Metric records | 3 (P1 UI; P2 UI and API as separate rows) |
| P1 pass / failure rate | 75 % / 25 % |
| P2 UI pass / failure rate | 25 % / 75 % |
| P2 API pass / failure rate | 100 % / 0 % |
| Day totals | executed 29, passed 13, failed 16 |
| Hours | project 8, available 8, allocation utilization 100 %, capacity utilization 100 % |
| Follow-up | 1, Pending validation-lead review, review owner validation lead, due 2026-11-16 22:00 IST (16:30 UTC) |
| Summary sentence | "John recorded 8 project hours across 2 projects on 16 November 2026. A total of 29 tests were executed: 13 passed and 16 failed. One failed-test follow-up is pending validation-lead review." |
| Activity search (date + John) | Both projects, three metric rows with the rates above, utilization 100 %, pending follow-up |
| Project views | P1 effort 4 h, P2 effort 4 h |
| CSV export | Same values; ISO date `2026-11-16`; hours `4`/`8`; rates `75`, `25`, `100`, `0` |

## 3. Edge cases (spec §34)

| Edge case | Expected behavior | Test |
|---|---|---|
| Zero executed / zero planned tests | Rates "Not applicable" | `test_calculations.py::test_all_metric_rates_and_zero_denominators` |
| Failed > executed | Error in browser, form (422), API and DB CHECK | `test_entry_schemas.py`, `test_entry_workflow.py::test_validation_errors_are_shown_and_values_preserved`, `test_platform.py::test_database_constraints_are_enforced`, browser test |
| Negative count / negative hours | Rejected | `test_entry_schemas.py::test_negative_counts_and_hours_are_rejected`, `test_entry_workflow.py::test_hour_limits_and_negative_values` |
| More than 24 recorded hours | Rejected | `test_entry_workflow.py::test_hour_limits_and_negative_values` |
| Duplicate daily entry | Redirect to the existing entry; unique index | `test_entry_workflow.py::test_duplicate_entry_redirects_and_double_submit_is_rejected`, constraint test |
| Archived project | Rejected | `test_entry_workflow.py::test_archived_project_is_rejected_and_unassigned_project_is_flagged` |
| Inactive user | Can't sign in, not selectable or assignable | `test_auth.py::test_sign_in_reports_each_failure_specifically`, `admin` service checks |
| Missing project assignment | Warning + flag; review requires confirmation | same test, `test_entry_review_workflow.py::test_review_requires_confirmation_of_unassigned_work` |
| Reverse date range | Error message | `test_search_exports.py::test_search_filters_sorting_pagination_and_empty_state` |
| Empty search results | Empty state | same; browser test |
| Project with no snapshots / no planned tests | Health Not assessed; metric dimensions N/A | `test_progress_health.py::test_health_precedence_for_status_and_missing_snapshot`, `test_weighted_progress_renormalises_non_applicable_dimensions` |
| Concurrent edits | 409 "changed by someone else" | `test_entry_workflow.py::test_edits_keep_followup_links`, API stale-version check |
| Database write failure | Whole transaction rolled back | `test_platform.py::test_failed_write_rolls_back_whole_transaction` |
| Browser double submission | One record | `test_entry_workflow.py::test_duplicate_entry_redirects_and_double_submit_is_rejected` |
| Zero available capacity / full-day leave | Utilization N/A; leave day submittable | `test_calculations.py::test_full_day_leave_has_no_utilization`, `test_entry_workflow.py::test_overtime_requires_explanation_and_full_leave_can_be_submitted` |
| Health override without reason | Rejected (service + DB CHECK) | `test_projects_raid.py::test_snapshot_health_history_and_overrides` |
| Invalid progress weights | Rejected | `test_projects_raid.py::test_milestones_deliverables_and_weight_validation` |
| Admin-only action by another role | 403 naming the Admin | `test_pages.py::test_admin_pages_are_for_the_admin_role_only`, `test_platform.py::test_admin_user_role_and_settings_management` |
| Granting the Admin role | Rejected | `test_auth.py::test_admin_activates_and_manages_accounts_with_self_protection` |
| Sign-in failures | Specific message per failure; lockout after 10 | `test_auth.py::test_sign_in_reports_each_failure_specifically`, `test_auth.py::test_accounts_lock_after_ten_failures_until_unlocked` |
| Temporary password | Must be changed before anything else | `test_auth.py::test_temporary_password_must_be_changed_at_next_sign_in`, browser test |
| Database rejects a save | Nothing saved; retry offered | `test_platform.py::test_audit_insert_failure_rolls_back_and_retry_saves_once`, `test_auth.py::test_database_failure_on_save_reports_nothing_was_saved` |
| Self-review | 403 + DB CHECK | `test_entry_transitions.py`, `test_entry_review_workflow.py::test_owner_cannot_review_own_entry` |

# Test Strategy (including accessibility strategy)

## 1. Tooling

| Tool | Use |
|---|---|
| Pytest + pytest-cov | All automated tests; `scripts/test.ps1` enforces a 100 % coverage gate (`--cov-fail-under=100`) on `app` across the backend suites (initial target was ≥ 80 %) |
| FastAPI TestClient (HTTPX) | Route and API integration tests, signed in through `/login` with sample accounts (cheap Argon2 parameters in tests only) |
| Temporary SQLite databases | `tests/conftest.py` builds one template database **through the real Alembic migrations** and the seed, then copies it per test |
| Playwright (pytest-playwright, Chromium headless) | Browser tests against a Uvicorn server started on a free port with a temporary database; skipped automatically when Playwright is not installed |
| Ruff | `ruff format --check`, `ruff check` |
| mypy | `--strict` on `app` |
| `tools/check_no_ai.py` | AI-prohibition scan; also executed by `tests/unit/test_exports_settings_ai.py` |

Run the format, lint, mypy, AI-scan and pytest commands in the [README](../README.md).

### Local demo database during the full gate

`scripts/test.ps1` intentionally runs `scripts/seed.ps1 -Reset` before the suites: it recreates the local `data.db` and seeds randomized demo users, projects and activity so dashboards and charts have realistic data on every run. The automated suites continue to use their own temporary migrated databases. Pass `-SkipSeed` to preserve the current `data.db`.

## 2. Test layers

| Layer | Files | Covers |
|---|---|---|
| Unit | `tests/unit/test_calculations.py`, `test_calculations_properties.py` | Capacity, utilization, overtime, unaccounted time, full-day leave, all metric rates, zero denominators, percentage formatting, Hypothesis property checks |
| Unit | `tests/unit/test_progress_health.py` | Weighted progress, planned progress, forecast, every health rule and precedence (incl. ahead-of-plan/under-effort amber with risk and overdue action), effort combo tooltip wording |
| Unit | `tests/unit/test_ui_visual_theme.py` | Light/dark CSS tokens, `.health-reason-{red,amber,green}` semantic token bindings and `project_progress.html` markup, Focused Access login, reduced-motion/forced-colors rules, offline asset checks |
| Unit | `tests/unit/test_risk_overdue_summaries.py` | Risk matrix and bands, overdue rules, deterministic summaries (exact spec sentence, plurals, zero values) |
| Unit | `tests/unit/test_entry_schemas.py` | Test-count validation, negative values, increments, leave limit, field paths |
| Unit | `tests/unit/test_permissions.py`, `test_entry_transitions.py` | Permission catalog vs docs, admin-only permissions, role names, self-review, transition table |
| Unit | `tests/unit/test_exports_settings_ai.py` | CSV escaping and dictionary, settings validation, AI scanner rules and repository scan |
| Integration | `tests/integration/test_pages.py` | Every page renders for each role with no `None/NaN/undefined` leaks; role-based access; navigation |
| Integration | `tests/integration/test_entry_workflow.py` | Nested entry creation, separate UI/API metrics, submit/return/resubmit, preserved values on errors, 24 h limit, negative and odd hours, duplicate entry, double submission, archived project, unassigned project, follow-up links kept across edits, concurrent edit (409), copy previous, discard, server totals, overtime explanation, full-day leave |
| Integration | `tests/integration/test_entry_review_workflow.py` | Review, lock, assignment confirmation, self-review, return comment |
| Integration | `tests/integration/test_search_exports.py` | Search filters, sorting, pagination, empty state, reverse date range, leave days, scoping, HTMX partial, FTS5 keyword sync/update/delete triggers, all CSV exports and values |
| Integration | `tests/integration/test_projects_raid.py` | Onboarding, assignments (overlap, allocation), milestones, weights, deliverables, snapshots, health history, Admin-only overrides, archive, risks, actions, overdue, ownership, follow-ups, milestone cycles |
| Integration | `tests/integration/test_platform.py` | Clean-database migration and no model drift, FK/UNIQUE/CHECK enforcement, rollback, backup/restore round trip via CLI, JSON API, administration, audit |
| Integration | `tests/integration/test_demo_seed.py` | 5 demo users, 12 projects, 2 months of weekday-only entries, Admin 0-entry rule, leaves, non-project work, snapshots, RAID, `health-v2` reassessment via `assess_health`, and idempotency |
| Integration | `tests/integration/test_project_dashboard_and_leaves.py` | Project progress KPIs (automation savings, defect density, velocity), Leave Tracker self-service CRUD, overlap 409, and Admin/Manager-only team week/month calendar |
| Integration | `tests/integration/test_phase_de_features.py` | Editable phases, point-in-time snapshots, settings, scheduler, leave/holiday prefill, job functions, My Requests tabs, entry reminder logic |
| Integration | `tests/integration/test_feature_updates.py`, `test_open_access_coverage.py` | Open project access, effort health thresholds & combo chart, health trigger summary and `/projects/{id}?tab=health` link, status-colored health reason labels (`red`/`amber`/`green`/`not_assessed`), entry/work codes (`DE-`/`WT-`), `mixed` removal |
| Integration | `tests/integration/test_ui_account.py`, `test_ui_remediation.py`, `test_ui_responsive_markup.py`, `test_ui_visual_theme.py`, `test_ui_ux_polish.py`, `test_ui_workflows.py` | Account card, flat solid surfaces, font preload parity, confirm modal, responsive overflow guards, search/forecast/admin polish, dashboard/project/RAID/search workflows |
| Integration | `tests/integration/test_auth.py`, `test_bugfixes.py`, `test_week_view.py`, `test_project_requests.py`, `test_project_request_routes.py`, `test_project_visibility.py`, `test_project_capacity.py`, `test_project_on_hold.py`, `test_notifications.py`, `test_linkages_and_ux.py`, `test_migrations.py`, `test_entry_edit_guard.py`, `test_jira_workflow_and_requests.py`, `test_section10_regressions.py`, `test_change_requests.py`, `test_plan_batch_fixes.py`, `test_coverage_*.py` | Auth/lockout, week-view submit, project requests & capacity visibility, notifications, migrations, regression suites, 100 % branch/line coverage |
| Integration (perf) | `tests/integration/test_performance_fixes.py` | SQLite `busy_timeout`, session caches/invalidation, static cache headers, `/health` & `/static/*` fast-paths, `GZipMiddleware`, background request logging, picker pagination, session activity throttling, SQL query-count bounds |
| End-to-end | `tests/e2e/test_acceptance.py` | The 20-step John scenario through the application routes, including CSV values |
| Browser | `tests/e2e/test_browser_*.py` (shared helpers incl. `confirm_modal` in `browser_support.py`) | `entries`, `projects`, `ui_shell`, `admin`, `account`, `responsive_layouts`, `feature_updates` (incl. health trigger summary, effort tooltip wording, and Light/Dark computed `.health-reason-*` color checks), `ui_workflows`, `ui_remediation`, `visual_theme`, `axe` (light + dark); zero console/CSP errors |
| Gates & Visual | `tests/e2e/test_ui_coverage_gate.py`, `tests/e2e/test_visual_regression.py` | Route/form-field/template/actor manifest coverage gates and light/dark visual regression baselines |

## 3. Accessibility strategy

| Practice | Implementation |
|---|---|
| Semantic structure | Landmarks (`header`, `nav`, `main`), skip link, one `h1`, breadcrumbs with `aria-current` |
| Labels | Every input has a `<label for>`; grouped fields use `<fieldset>`/`<legend>` |
| Errors | Inline messages, `aria-invalid`, error summary with `role="alert"` that receives focus |
| Keyboard | Native controls only; visible 3 px focus outline; offcanvas navigation on small screens |
| Color | Status = color + icon + text; status tones meet 4.5:1 contrast; charts use a color-blind-safe palette with decal patterns |
| Dynamic updates | HTMX regions and flash messages use `aria-live="polite"`; loading indicator with text |
| Charts | Title, axes, legend, tooltips, `role="img"` label and a `<figcaption>` text summary; empty-state text |
| Tables | `<th scope>`, `aria-sort` on sortable headers, captions where useful |

## 4. Exit criteria

Ruff, mypy and the AI check are clean; all tests pass; `alembic upgrade head` succeeds on a clean database;
the application starts and `/health` returns `ok`.

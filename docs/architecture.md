# Architecture

## 1. High-level architecture

```mermaid
flowchart TB
  subgraph Browser["Browser (teammate PC or host)"]
    UI["Jinja2-rendered HTML<br/>Bootstrap 5 · HTMX · ECharts · app.js<br/>(all served from /static, no CDN)"]
  end
  subgraph Host["Host machine — one Uvicorn worker"]
    AUTH["Sign-in<br/>app/auth (email + Argon2id password;<br/>replaceable by Azure AD)"]
    MW["Middleware<br/>gzip · request id · body-size limit · client allowlist · security headers ·<br/>signed session cookie · error handlers"]
    PR["Page & HTMX routes<br/>app/routes"]
    API["JSON API /api/v1<br/>app/api"]
    PERM["Access policy<br/>app/permissions"]
    SVC["Domain services<br/>app/services"]
    CALC["Pure calculations<br/>app/calculations"]
    ORM["SQLAlchemy 2 models<br/>app/models"]
    AUD["Audit service"]
  end
  DB[("SQLite 3 (WAL)<br/>data.db")]
  BK[("backups/*.db<br/>online snapshots")]
  CLI["python -m app.cli<br/>init-db · seed · create-admin · seed-demo · backup · restore · prune-activity · reset-dev"]

  UI -- "HTTP (corporate network)" --> MW --> PR & API
  PR --> AUTH --> ORM
  PR & API --> PERM
  PR & API --> SVC
  SVC --> CALC
  SVC --> ORM --> DB
  SVC --> AUD --> ORM
  CLI --> DB
  CLI --> BK
```

The application uses SQLite 3 (with WAL mode and foreign keys enabled) for operational data, audit events and request history, all in `DATABASE_PATH`.

## 2. Layer responsibilities

| Layer | Folder | Responsibility | Must not |
|---|---|---|---|
| Templates / partials | `app/templates`, `app/templates/partials` | Accessible markup, HTMX attributes, chart data blocks | Calculate KPIs or decide permissions |
| Page routes | `app/routes` | Parse form/query, call `Access` + services, choose template, Post/Redirect/Get | Contain business rules |
| JSON API | `app/api/v1.py` | Same services and checks with Pydantic responses | Same |
| Schemas | `app/schemas` | Pydantic input/output models, field-level and cross-field validation | Access the DB |
| Sign-in | `app/auth` | Email/password authentication, Argon2id hashing, lockout, registration, temporary passwords | Be used outside sign-in and account management (replaceable by Azure AD) |
| Access policy | `app/permissions` | Permission catalog, scopes, admin-only permissions, SQL scope filters | Be bypassed by role-name checks elsewhere |
| Domain | `app/domain` | Constrained value catalog and labels, `DomainError`, `Validation`, optimistic concurrency check | I/O |
| Services | `app/services` | Use cases, parameterized queries, transactions, cross-entity validation, review state machine, audit, CSV streaming, search | Render HTML |
| Calculations | `app/calculations` | Pure deterministic functions: capacity, rates, progress, health, risk, overdue, summaries | Import SQLAlchemy |
| Models | `app/models` | ORM mappings, CHECK/UNIQUE/FK constraints, indexes | Business logic |
| Utils | `app/utils` | Time-zone conversion and display formatting (never outputs None/NaN) | Domain rules |

Validation order for a write: **schema validation → permission check → service/domain validation → database
constraints**. Query helpers live in the service that owns the use case (`search.py`, `dashboard.py`,
`project_report.py`, `exports.py`) rather than in a separate repository layer.

## 3. Request lifecycle

1. Uvicorn serves HTTP directly, bound to `127.0.0.1` or the host's corporate address, with `--no-proxy-headers` so
   the recorded client address is the real one.
2. `GZipMiddleware(minimum_size=1024)` compresses larger responses, and `request_controls` middleware fast-paths
   `/static/*` requests (adding `Cache-Control: public, max-age=86400` on versioned `?v=` assets); for all other
   requests it assigns `X-Request-ID`, marks unsafe methods as write requests (`BEGIN IMMEDIATE` in SQLite), runs daily
   activity-log retention, logs writes/errors (`>= 400`)/slow requests (`>= 1000 ms`) to `request_logs` (with a
   3-attempt retry on transient SQLite locks), enforces `MAX_REQUEST_BYTES` (413) and the optional client network
   allowlist, and adds security headers (`CSP` `default-src 'self'`, `script-src 'self'`,
   `style-src 'self' 'unsafe-inline'` for chart tooltips).
3. `SessionMiddleware` (signed, HTTP-only, SameSite=Lax cookie, 12 h) carries `user_id`, `session_version` and
   `csrf_token`.
4. `page_context` loads the signed-in user, ends the session if the account is no longer active or its
   `session_version` changed (password reset, lockout, deactivation), sends users with a temporary password to
   **Change password**, and builds the request's `Access` object. Without a session, pages redirect to `/login`
   and `/api` returns `401 sign_in_required`. `form_context` additionally validates the CSRF token (form field or
   `X-CSRF-Token`) and records an optional API `Idempotency-Key` in the same transaction.
5. Admin-only permissions are effective only through the Admin role.
6. Route → `access.require(...)` → service (single transaction; the route commits or rolls back) → audit → commit.
   The change and its audit record commit together; if the database rejects the write, nothing is saved and the user
   is offered a retry with the submitted values (never passwords).
7. `DomainError`, `HTTPException`, validation errors, integrity errors and unexpected exceptions are mapped by central
   handlers to an HTML error page or the [JSON error structure](./api-overview.md#error-structure). Form pages catch
   recoverable `DomainError`s and re-render with the user's values and inline errors (HTTP 422/409).

## 4. Data access and transactions

- `app/database.py`: SQLite enables foreign keys, WAL, and a 20-second busy timeout (`PRAGMA busy_timeout=20000`). `/health` caches the Alembic head revision (`@lru_cache`) and verifies connectivity, foreign-key enforcement, and migration currency, returning `{"status": "ok"}`.
- `id_floors` allocator: primary keys are never reused after a row is deleted or a backup is restored.
- One `Session` per request; multi-table writes (entry + work + metrics + blockers) commit together.
- Optimistic concurrency: business tables have `version`; edit forms submit it; a mismatch raises
  `ConflictError` (409, "changed by someone else") — see `app/domain/errors.py::check_version`.
- Hours are stored as integer minutes and percentage inputs as integer basis points.
  Statuses are short text codes with CHECK constraints; configurable lists (activity types, testing
  categories) are lookup tables.
- Alembic owns operational schema changes; the application does not migrate at web startup.
  SQLite table rebuilds use foreign keys disabled and `PRAGMA foreign_key_check`.
- `audit_events`, `request_logs`, and `activity_retention` live in the operational SQLite file (`DATABASE_PATH`) with append-only SQLite triggers.
- Activity Search keyword matching (`q`) uses SQLite FTS5 trigram virtual tables (`daily_entry_fts`, `project_work_fts`) kept in sync by insert/update/delete triggers; queries shorter than three characters fall back to `ILIKE` because the trigram tokenizer requires at least three characters.
- Daily entry saves update project-work and metric rows **in place** (matched by id) so follow-ups and blockers keep
  their links; removing a row that a follow-up references is refused.

## 5. Repository structure

```
daily-tracker/
├─ app/
│  ├─ main.py           # FastAPI app, middleware, exception handlers, routers, /health
│  ├─ config.py         # pydantic-settings (environment / .env)
│  ├─ database.py       # SQLite engine, WAL/FK pragmas, and sessions
│  ├─ cli.py            # init-db, server-bind, seed, create-admin, create-user, unlock-user, backup,
│  │                    # import-legacy-audit, restore, prune-activity, remove-sample-data, seed-dev-admin,
│  │                    # seed-dev-data, seed-demo, reset-dev
│  ├─ auth/             # service.py (canonical sign-in), passwords.py, accounts.py (compatibility shim)
│  ├─ api/v1.py         # JSON API
│  ├─ routes/           # common.py, auth, comments, dashboard, entries, followups, leaves,
│  │                    # notifications, projects, raid, search, admin
│  ├─ schemas/          # entries, projects, raid, api, common
│  ├─ services/         # daily_entries, entry_transitions, followups, projects, progress, health, raid,
│  │                    # search, exports, dashboard, dashboard_charts, project_report, project_capacity, project_requests,
│  │                    # project_templates, project_visibility, comments_history, leaves, notifications,
│  │                    # admin, app_settings, lookups, audit, legacy_audit, retention, demo_seed, dev_data, seed
│  ├─ calculations/     # capacity, rates, progress (incl. health rules), risk, overdue, summaries
│  ├─ permissions/      # catalog.py, policy.py
│  ├─ domain/           # choices.py, errors.py
│  ├─ models/           # identity, id_allocation, leave, lookups, projects, daily, metrics, governance, system
│  ├─ utils/            # timeutil.py, formatting.py
│  ├─ templates/        # base, _macros, _project_forms, top-level page templates, partials/, admin/
│  └─ static/           # css/{app,account,responsive}.css, js/{app,activity-search,charts,dashboard,entry-form,
│                       # project-form,project-progress,reports,theme-init}.js, vendor/
├─ alembic/             # env.py, versions/
├─ tests/               # unit/, integration/, e2e/ (acceptance + Playwright)
├─ tools/check_no_ai.py
├─ scripts/             # PowerShell convenience helpers (optional; see README commands)
├─ docs/
├─ .env.example · alembic.ini · pyproject.toml · requirements*.txt · README.md · LICENSE · THIRD_PARTY_NOTICES.md
```

## 6. Configuration split

| Kind | Where | Examples |
|---|---|---|
| Infrastructure (restart required) | `.env` via `app/config.py` | `APP_ENV`, `DATABASE_PATH`, `SESSION_SECRET`, `ALLOWED_EMAIL_DOMAIN`, `LOCKOUT_THRESHOLD`, `LOCKOUT_MINUTES`, `ACTIVITY_RETENTION_DAYS`, `ARCHIVE_DIR`, `BACKUP_DIR`, `MAX_REQUEST_BYTES`, `DISPLAY_TIMEZONE` |
| Business (Administration → Settings, audited) | `app_settings` table via `app/services/app_settings.py` | Workday hours, increment, productive flags, overtime threshold, health thresholds, risk bands, working weekdays, report range |

## 7. Front-end approach

- Server-rendered pages. HTMX updates the Activity Search results, team dashboard and the entry form's
  server-calculated totals (`POST /entries/partials/totals`), so no KPI is computed in JavaScript.
- `entry-form.js` builds project-work sections and metric groups with DOM APIs from JSON blocks, performs
  client-side cross-field checks and maps server field errors back to inputs. `app.js` provides confirmations,
  unsaved-change warning, duplicate-submit guard and CSRF header for HTMX.
- `charts.js` renders ECharts (SVG, color-blind-safe palette with decal patterns) from aggregated JSON; every chart
  has a title, axis labels, legend, tooltips, empty state and a text summary (`<figcaption>`).
- Strict CSP: `script-src 'self'; style-src 'self' 'unsafe-inline'` — no inline scripts or inline event handlers (inline styles are allowed for bundled chart tooltips). Browser tests assert there are no console errors.

## 8. Validation and error-handling strategy

| Layer | Mechanism | Example |
|---|---|---|
| HTML | `required`, `min`, `max`, `step`, `maxlength`, `type=date` | hours `min=0 step=0.25` |
| Client JS | `entry-form.js` cross-field checks with inline messages and error summary | passed + failed + … ≤ executed |
| Pydantic | Field constraints, model validators, field paths such as `works[1].metrics[0].passed` | non-negative counts, date order |
| Domain service | `Validation` collects errors (block) and warnings (shown after save) | overtime explanation, unassigned project, variance explanation |
| Database | NOT NULL, CHECK, UNIQUE, FK | `metric_outcomes_le_executed`, `uq_daily_user_date_active` |

Draft saves enforce type/range rules; submission enforces every rule. Production errors show a request reference;
stack traces are logged only.

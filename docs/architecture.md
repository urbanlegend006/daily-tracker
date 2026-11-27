# Architecture

## 1. High-level architecture

```mermaid
flowchart TB
  subgraph Browser["Browser (teammate PC or host)"]
    UI["Jinja2-rendered HTML<br/>Bootstrap 5 · HTMX · ECharts · app.js<br/>(all served from /static, no CDN)"]
  end
  subgraph Host["Host machine — one Uvicorn worker"]
    AUTH["Sign-in<br/>app/auth (email + Argon2id password;<br/>replaceable by Azure AD)"]
    MW["Middleware<br/>request id · body-size limit · client allowlist · security headers ·<br/>signed session cookie · error handlers"]
    PR["Page & HTMX routes<br/>app/routes"]
    API["JSON API /api/v1<br/>app/api"]
    PERM["Access policy<br/>app/permissions"]
    SVC["Domain services<br/>app/services"]
    CALC["Pure calculations<br/>app/calculations"]
    ORM["SQLAlchemy 2 models<br/>app/models"]
    AUD["Audit service"]
  end
  DB[("MySQL Community<br/>InnoDB · operational + audit data")]
  BK[("backups/*.sql (MySQL)<br/>or *.db (SQLite fallback)")]
  CLI["python -m app.cli<br/>init-db · seed · create-admin · backup · restore · prune-activity · reset-dev"]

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

The recommended Windows setup uses MySQL Community 8.4 for operational, audit, and request-history records. Set
`DATABASE_URL` blank to use SQLite (with an optional separate `AUDIT_DATABASE_PATH`) as a development fallback. The
app's PowerShell launcher checks or starts the configured local MySQL service before Uvicorn.

## 2. Layer responsibilities

| Layer | Folder | Responsibility | Must not |
|---|---|---|---|
| Templates / partials | `app/templates`, `app/templates/partials` | Accessible markup, HTMX attributes, chart data blocks | Calculate KPIs or decide permissions |
| Page routes | `app/routes` | Parse form/query, call `Access` + services, choose template, Post/Redirect/Get | Contain business rules |
| JSON API | `app/api/v1.py` | Same services and checks with Pydantic responses | Same |
| Schemas | `app/schemas` | Pydantic input/output models, field-level and cross-field validation | Access the DB |
| Sign-in | `app/auth` | Email/password authentication, Argon2id hashing, lockout, registration, temporary passwords | Be used outside sign-in and account management (replaceable by Azure AD) |
| Access policy | `app/permissions` | Permission catalogue, scopes, admin-only permissions, SQL scope filters | Be bypassed by role-name checks elsewhere |
| Domain | `app/domain` | Constrained value catalogue and labels, `DomainError`, `Validation`, optimistic concurrency check | I/O |
| Services | `app/services` | Use cases, parameterised queries, transactions, cross-entity validation, review state machine, audit, CSV streaming, search | Render HTML |
| Calculations | `app/calculations` | Pure deterministic functions: capacity, rates, progress, health, risk, overdue, summaries | Import SQLAlchemy |
| Models | `app/models` | ORM mappings, CHECK/UNIQUE/FK constraints, indexes | Business logic |
| Utils | `app/utils` | Time-zone conversion and display formatting (never outputs None/NaN) | Domain rules |

Validation order for a write: **schema validation → permission check → service/domain validation → database
constraints**. Query helpers live in the service that owns the use case (`search.py`, `dashboard.py`,
`project_report.py`, `exports.py`) rather than in a separate repository layer.

## 3. Request lifecycle

1. Uvicorn serves HTTP directly, bound to `127.0.0.1` or the host's corporate address, with `--no-proxy-headers` so
   the recorded client address is the real one.
2. `request_controls` middleware assigns `X-Request-ID`, marks unsafe methods as write requests (SQLite uses
   `BEGIN IMMEDIATE`; MySQL uses InnoDB transactions), runs daily activity-log retention, enforces `MAX_REQUEST_BYTES` (413) and the
   optional client network allowlist, and adds security headers (CSP `default-src 'self'`, no inline script or style).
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

- `app/database.py`: SQLAlchemy selects the configured dialect. SQLite enables foreign keys, WAL, and a busy timeout;
  MySQL uses connection pre-ping and InnoDB transactions. `/health` verifies connectivity, foreign-key enforcement,
  and the Alembic revision.
- SQLite retains its `id_floors` allocator. MySQL uses `AUTO_INCREMENT`; the importer advances each sequence above both
  the imported maximum and the SQLite historical ID floor.
- One `Session` per request; multi-table writes (entry + work + metrics + blockers + audit) commit together.
- Optimistic concurrency: business tables have `version`; edit forms submit it; a mismatch raises
  `ConflictError` (409, "changed by someone else") — see `app/domain/errors.py::check_version`.
- Hours are stored as integer minutes and percentage inputs as integer basis points (exact across SQLite and MySQL).
  Statuses are short text codes with CHECK constraints; configurable lists (activity types, testing
  categories) are lookup tables.
- Alembic owns operational schema changes; the application does not migrate at web startup. Existing SQLite migrations
  remain in place. A MySQL baseline builds the current operational metadata; future schema changes use Alembic revisions.
  SQLite table rebuilds use foreign keys disabled and `PRAGMA foreign_key_check`.
- In MySQL mode, `audit_events`, `request_logs`, `audit_logs`, and `activity_retention` live in the same MySQL
  database (added in revision `c4e92b17a65d`), so operational writes and audit events share one atomic InnoDB
  transaction. In SQLite fallback mode, `AUDIT_DATABASE_PATH` can still keep a separate SQLite audit file.
- Daily entry saves update project-work and metric rows **in place** (matched by id) so follow-ups and blockers keep
  their links; removing a row that a follow-up references is refused.

## 5. Repository structure

```
daily-tracker/
├─ app/
│  ├─ main.py           # FastAPI app, middleware, exception handlers, routers, /health
│  ├─ config.py         # pydantic-settings (environment / .env)
│  ├─ database.py       # dialect-aware engine and sessions
│  ├─ cli.py            # init-db, seed, create-admin, create-user, unlock-user, backup, restore,
│  │                    # prune-activity, remove-sample-data, seed-dev-admin, seed-dev-data, reset-dev
│  ├─ auth/             # service.py (canonical sign-in), passwords.py, accounts.py (compatibility shim)
│  ├─ api/v1.py         # JSON API
│  ├─ routes/           # common.py, auth, dashboard, entries, followups, search, projects, raid, admin
│  ├─ schemas/          # entries, projects, raid, api, common
│  ├─ services/         # daily_entries, entry_transitions, followups, projects, progress, health, raid,
│  │                    # search, exports, dashboard, project_report, admin, app_settings, lookups, audit,
│  │                    # retention, dev_data, seed
│  ├─ calculations/     # capacity, rates, progress (incl. health rules), risk, overdue, summaries
│  ├─ permissions/      # catalog.py, policy.py
│  ├─ domain/           # choices.py, errors.py
│  ├─ models/           # identity, lookups, projects, daily, metrics, governance, system
│  ├─ utils/            # timeutil.py, formatting.py
│  ├─ templates/        # base, _macros, pages, partials/, admin/
│  └─ static/           # css/app.css, js/{app,entry-form,charts}.js, vendor/
├─ alembic/             # env.py, versions/
├─ tests/               # unit/, integration/, e2e/ (acceptance + Playwright)
├─ tools/check_no_ai.py
├─ scripts/             # legacy PowerShell helpers (not required; see README commands)
├─ docs/
├─ .env.example · alembic.ini · pyproject.toml · requirements*.txt · README.md · LICENSE · THIRD_PARTY_NOTICES.md
```

## 6. Configuration split

| Kind | Where | Examples |
|---|---|---|
| Infrastructure (restart required) | `.env` via `app/config.py` | `APP_ENV`, `DATABASE_URL`, `DATABASE_MIGRATION_URL`, `DATABASE_PATH`, `AUDIT_DATABASE_PATH`, `SESSION_SECRET`, `ALLOWED_EMAIL_DOMAIN`, `LOCKOUT_THRESHOLD`, `LOCKOUT_MINUTES`, `ACTIVITY_RETENTION_DAYS`, `ARCHIVE_DIR`, `BACKUP_DIR`, `MAX_REQUEST_BYTES`, `DISPLAY_TIMEZONE` |
| Business (Administration → Settings, audited) | `app_settings` table via `app/services/app_settings.py` | Workday hours, increment, productive flags, overtime threshold, health thresholds, risk bands, working weekdays, report range |

## 7. Front-end approach

- Server-rendered pages. HTMX updates the Activity Search results, team dashboard and the entry form's
  server-calculated totals (`POST /entries/partials/totals`), so no KPI is computed in JavaScript.
- `entry-form.js` builds project-work sections and metric groups with DOM APIs from JSON blocks, performs
  client-side cross-field checks and maps server field errors back to inputs. `app.js` provides confirmations,
  unsaved-change warning, duplicate-submit guard and CSRF header for HTMX.
- `charts.js` renders ECharts (SVG, colour-blind-safe palette with decal patterns) from aggregated JSON; every chart
  has a title, axis labels, legend, tooltips, empty state and a text summary (`<figcaption>`).
- Strict CSP: `script-src 'self'; style-src 'self'` — no inline scripts, styles or event handlers. Browser tests assert
  there are no console errors.

## 8. MySQL Community database path

MySQL Community 8.4 is the operational database target for this release. The Windows MSI/Configurator installs a
local Windows service (normally `MySQL84`). `scripts/run.ps1` checks or starts it and verifies a connection before
starting Uvicorn. `DATABASE_URL` uses a least-privilege application account; `DATABASE_MIGRATION_URL` can provide a
separate schema-migration account.

- InnoDB replaces SQLite's serialized write behavior. Integer primary keys use `AUTO_INCREMENT`; the migration
  importer preserves existing IDs and advances sequences above SQLite's recorded ID floors.
- MySQL keeps the one-active-entry-per-user/date rule with a generated active date and unique key. SQLite retains its
  partial unique index.
- A one-time CLI import reads the SQLite operational source in foreign-key order, preserves user credential hashes,
  validates row counts and source relationships, and leaves audit/request history in SQLite. InnoDB foreign keys
  enforce the imported relationships on the target.
- MySQL sign-in failures use atomic per-IP counter upserts and row locks so concurrent attempts cannot bypass the
  configured failure limit. Account credential rows are locked while applying account lockout rules.
- MySQL backups use `mysqldump` to write a single `.sql` dump covering operational, audit, and request tables;
  SQLite fallback mode pairs a `.db` snapshot with a SQLite audit snapshot and merges audit records by event UID on
  restore.
- App password sign-in and public APIs are unchanged. SSO and MFA are outside this database migration.

## 9. Validation and error-handling strategy

| Layer | Mechanism | Example |
|---|---|---|
| HTML | `required`, `min`, `max`, `step`, `maxlength`, `type=date` | hours `min=0 step=0.25` |
| Client JS | `entry-form.js` cross-field checks with inline messages and error summary | passed + failed + … ≤ executed |
| Pydantic | Field constraints, model validators, field paths such as `works[1].metrics[0].passed` | non-negative counts, date order |
| Domain service | `Validation` collects errors (block) and warnings (shown after save) | overtime explanation, unassigned project, variance explanation |
| Database | NOT NULL, CHECK, UNIQUE, FK | `metric_outcomes_le_executed`, `uq_daily_user_date_active` |

Draft saves enforce type/range rules; submission enforces every rule. Production errors show a request reference;
stack traces are logged only.

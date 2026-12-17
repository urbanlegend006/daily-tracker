# Phase 0 — Requirement Analysis

Source: Derived from the original 44-section project specification prompt.
Status: **Implemented design baseline — updated to match the current codebase.**

Related design documents: see [index.md](./index.md).

---

## 1. Executive solution summary

The **Daily Tracker** is a locally hosted, browser-based internal application for a small engineering/validation team
(design target: 12 people today, capacity for 100–500 users) to record and report:

- Daily activities, hours per project, non-project time, capacity and utilization.
- Structured test metrics (planned → designed → reviewed → automated → executed → passed/failed/blocked/skipped/not run, defects, scripts), with UI/API/other categories stored as separate records.
- Failed-test review follow-ups with owners, due timestamps, and overdue detection.
- Project onboarding, assignments, phases, milestones, deliverables.
- Project progress (weighted, deterministic, snapshot history) and project health (explicit configurable rules with recorded rule triggers, overrides with reasons).
- Risks (probability × impact), blockers, dependencies, action items.
- Role-appropriate dashboards (Apache ECharts), activity and project search, CSV exports, and a read-only audit trail.

It is a single Python process (FastAPI + Uvicorn) serving server-rendered Jinja2 pages enhanced with HTMX, backed by a
single SQLite file `data.db` managed with Alembic migrations. All assets are vendored locally; the application runs
fully offline after installation and contains **no AI, LLM, ML, embedding, vector or semantic-search functionality**.

**Sign-in is email and password (interim)**: IIS isn't available, so users sign in with an `@pfizer.com` email and a
password stored as an Argon2id hash. Users self-register; the single Admin activates them and assigns one of four
roles (Automation Engineer, Lead, Manager, Admin). Every write and request is audited in the application database with
acting user, role, client IP and correlation ID (static assets and `/health` are excluded from request activity).
Azure AD will replace local passwords in a later release. See [security.md](./security.md) for the residual-risk
statement.

## 2. Technology decision and justification

| Layer | Choice | Justification |
|---|---|---|
| Runtime | Python 3.12+ (3.13 used in development) | Mandated; available locally. |
| Web framework | FastAPI + Uvicorn | Mandated; typed request handling, OpenAPI for `/api/v1`. |
| Validation | Pydantic v2 (+ pydantic-settings) | Mandated; shared schemas for forms and JSON. |
| ORM / migrations | SQLAlchemy 2.x + Alembic | Mandated; portable to PostgreSQL later. |
| Database | SQLite (`data.db`, WAL mode, FK enforcement) | Mandated; zero-install; adequate for team scale (see §9 risks). |
| Sign-in | Application-managed passwords, Argon2id (`argon2-cffi`) | IIS unavailable; isolated in `app/auth` so Azure AD can replace it. Uvicorn serves HTTP directly. |
| UI | Jinja2 + HTMX + Bootstrap 5 + Bootstrap Icons (no separate JS framework) | Mandated; no JS build pipeline, no Node.js required (Node is **not installed** on host — confirmed compatible). |
| Charts | Apache ECharts (vendored) | Mandated; Apache-2.0. |
| Tests / quality | Pytest, pytest-cov, HTTPX/TestClient, Playwright, Ruff, mypy | Mandated. Playwright may use the installed Microsoft Edge channel if Chromium download is blocked by proxy. |
| Time zones | `zoneinfo` + `tzdata` package | Windows has no IANA tz database; `tzdata` (Apache-2.0) supplies it offline. |
| Session signing | Starlette `SessionMiddleware` (uses `itsdangerous`, BSD) | Signed session (user id, session version, CSRF token); no custom cryptography. |

Rejected: Streamlit, desktop GUI toolkits, SPA frameworks, any CDN, any AI/ML library (spec §2, §4).

## 3. Assumptions

Maintained in [assumptions.md](./assumptions.md) (single source of truth).

## 4. Scope

### In scope (MVP)
All of spec §§8–41: roles/permissions, daily entry workflow, project-work, test metrics, follow-ups, onboarding,
assignments, phases, milestones, deliverables, progress, health, RAID items, search, dashboards, deterministic
summaries, CSV exports, audit, settings, seed data, backups, documentation, automated tests, AI-prohibition check.

### Out of scope (spec §42 + stakeholder decisions)
- Any AI/LLM/ML, semantic or natural-language search, predictive indicators.
- **SSO / Microsoft Entra ID** (planned for production; local email/password sign-in in the meantime).
- **Git-dependent runtime tooling** (Git is used only for source control; no Git commands are required to run or
  distribute the app).
- Cloud deployment, PostgreSQL deployment (migration path documented only).
- Jira, Azure DevOps, Teams, email, Power BI integrations; attachment storage; native mobile apps.
- HTTPS termination (LAN HTTP only; documented risk).

## 5. Actors

| Actor | Description |
|---|---|
| Automation Engineer | Records own daily entries, metrics, follow-ups, RAID items. |
| Automation Lead | Reviews entries, owns follow-up reviews, maintains progress/health/RAID for assigned projects. |
| Automation Manager | Team-wide visibility, dashboards, capacity management, project health review; can update progress and health but cannot override them. |
| Admin | One account (`admin`); activates registrations, assigns roles, issues temporary passwords, unlocks accounts; system configuration, teams, lookups, settings, unlock, archive and progress/health overrides. |
| System (scheduled jobs) | Built-in daily scheduler (~02:00 local time: SQLite backup, read-notification pruning > 90 days, active project health reassessment); optional Windows Task Scheduler (`app.cli backup`) (SD-8). Deterministic, no AI. |

## 6. Functional requirements (traceable IDs)

| ID | Requirement | Spec |
|---|---|---|
| FR-01 | Register with an `@pfizer.com` email (pending until Admin activation); sign in with email and password; lockout; temporary passwords; sign out. | §8, decision |
| FR-02 | Centralized permission checks by role and scope (own/team/project/all); admin-only permissions. | §8 |
| FR-03 | Manage users, teams, roles, permissions, team memberships. | §8, §27 |
| FR-04 | Project onboarding (all §15 fields), status history, archive. | §15 |
| FR-05 | Project assignments with date/allocation/overlap validation. | §16 |
| FR-06 | Phases, milestones (weights, dependencies), deliverables. | §17 |
| FR-07 | Daily entry (one active per engineer per date) with non-project hours and calculated totals. | §11, §20 |
| FR-08 | Multiple project-work entries per daily entry; add/remove sections via HTMX. | §12 |
| FR-09 | Multiple test-metric groups per project-work entry; UI/API separate. | §13 |
| FR-10 | Client + server metric validation; null-safe rates. | §13 |
| FR-11 | Daily entry state machine Draft/Submitted/Reviewed/Returned/Locked with audit. | §11 |
| FR-12 | Copy previous entry into a new Draft. | §11 |
| FR-13 | Failed-test follow-ups with structured ownership, due timestamp, overdue highlight. | §14 |
| FR-14 | Unassigned-project warning; save allowed; flag confirmed by lead/admin at review. | §16, decision |
| FR-15 | Progress configuration (weighted dimensions or milestone-weighted), snapshots, overrides. | §18 |
| FR-16 | Rule-based health with recorded triggering rules, history, overrides. | §19 |
| FR-17 | Risks (P×I), blockers, dependencies, action items; overdue derived. | §26 |
| FR-18 | Activity search with all §22 filters, sort, paginate, expand, export. | §22 |
| FR-19 | Project search and progress page with charts and history. | §23 |
| FR-20 | Personal, lead/manager and project dashboards with filters. | §24 |
| FR-21 | Deterministic template summaries. | §25 |
| FR-22 | Ten CSV exports respecting filters and permissions. | §31 |
| FR-23 | Read-only audit trail with acting user, client IP, correlation ID. | §28 |
| FR-24 | Application settings (thresholds, capacity, productive-hour flags, risk bands, timezone). | §7, §19, §20 |
| FR-25 | Idempotent seed incl. John acceptance scenario. | §21, §35 |
| FR-26 | Backup (manual + automatic daily), restore, safe dev reset. | §6, decision |
| FR-27 | AI-prohibition repository check in the standard quality command. | §39 |
| FR-28 | One Admin account performs administration and project progress/health overrides; the Admin role can't be granted in-app. | Stakeholder decision |

## 7. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-01 | Offline operation after install; no CDN, telemetry, cloud, or AI service. |
| NFR-02 | Deterministic: same records + settings ⇒ same results (no randomness, no wall-clock dependence other than explicit "today" in display TZ). |
| NFR-03 | Free/open-source pinned dependencies with recorded licenses. |
| NFR-04 | WCAG 2.1 AA practices; status never by color alone. |
| NFR-05 | p95 page response < 1 s for typical team queries on 3 years of data (12 users); designed for 500 users with indexes + pagination. |
| NFR-06 | Integrity via DB constraints + application validation; FK enforcement on every connection. |
| NFR-07 | UTC storage of timestamps; display in configurable TZ (default Asia/Kolkata). |
| NFR-08 | ≥ 80 % initial target; current `scripts/test.ps1` gate enforces 100 % coverage across `app`. |
| NFR-09 | Ruff clean and mypy (strict where practical) clean. |
| NFR-10 | No stack traces to users in production mode; structured logs without sensitive data. |
| NFR-11 | Portable data-access layer (PostgreSQL migration path). |
| NFR-12 | Direct `python -m app.cli` commands (Command Prompt or interactive PowerShell); the PowerShell helper scripts are optional. |

## 8. Ambiguities and resolutions

| # | Ambiguity | Resolution |
|---|---|---|
| A1 | Spec requires users/roles/permissions; IIS is unavailable. | Email/password sign-in with Admin-activated self-registration, until Azure AD. |
| A2 | Spec §16: may leads/admins override unassigned-project warning? | Warn, allow save, flag; lead/admin must confirm flag when reviewing. |
| A3 | Which hours count as productive? | Configurable flags; defaults: meetings **yes**, support **yes**, training no, admin no, other no. |
| A4 | Which entry statuses feed KPIs/reports? | "Reportable" = Submitted, Reviewed, Locked (configurable). Drafts/Returned shown in search but excluded from KPIs. |
| A5 | Rates when denominators are zero. | `null` → "Not applicable" (detail) / "—" with tooltip (tables). Never NaN/∞/None. |
| A6 | Execution progress with re-runs can exceed 100 %. | Rate shown uncapped at metric level; **progress dimensions are capped at 100 %**. |
| A7 | "End of day" for follow-ups. | Configurable `end_of_day_time`, default 22:00 Asia/Kolkata. |
| A8 | Hours precision on SQLite. | Stored as integer minutes; displayed as decimal hours; default increment 0.25 h. |
| A9 | Overall day status values. | Completed as planned / Partially completed / Blocked / On leave. |
| A10 | Health "serious end-date risk". | Red if forecast completion > planned end + 14 days (configurable) or planned end passed with progress < 100 %. |
| A11 | Planned progress curve. | Linear from start (at baseline %) to planned end for weighted method; milestone-schedule curve for milestone method. |
| A12 | Who may override project progress/health? | Only the Admin. Leads and managers may update ordinary progress/health but not override. |
| A13 | Daily health recalculation frequency. | On snapshot, on demand, and once per day (first app start / hourly check). History row only when result changes or on snapshot. |
| A14 | What does "overwrite" mean? | Interpreted as the specification's manual progress and health overrides. Daily-entry correction continues through the existing return/unlock workflow; database data is not directly overwritten. |

## 9. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Registration with someone else's email | Wrong attribution | Admin activation of every registration; audit with client IP + correlation ID; self-review blocked. |
| Network access to data | Data disclosure on network | Sign-in required; store only non-confidential operational data (no PII beyond names, no GxP/patient data); client network allowlist; IT approval recommended. |
| Plain HTTP on the network | Password and cookie sniffing | Accepted for development: development-only passwords, never the Pfizer network password; HTTPS and Azure AD in production. |
| SQLite write concurrency | `database is locked` under bursts | WAL mode, `busy_timeout` 20 s, audit-log retry backoff, short transactions; scale target 12 users is far below limits; PostgreSQL path documented. |
| OneDrive sync corrupting SQLite | Data loss | Code and DB in the installation folder (not synced); backups folder configurable. |
| Host machine off/asleep | App unavailable | Documented; run script; future: dedicated host. |
| Corporate proxy blocks Playwright browser download | Browser tests cannot run | Use installed Edge (`channel="msedge"`). |
| Lost-update on concurrent edits | Overwritten data | Optimistic concurrency `version` column → HTTP 409 with reload prompt. |
| Scope size | Long delivery | Strict phase gating; each phase ends green. |

## 10. Implementation phases and dependency order

```mermaid
flowchart LR
  P0[Phase 0 Analysis] --> P1[Phase 1 Design]
  P1 --> R{{Stakeholder review}}
  R --> P2[2 Foundation]
  P2 --> P3[3 Admin & onboarding]
  P3 --> P4[4 Daily activity]
  P4 --> P5[5 Metrics & follow-ups]
  P5 --> P6[6 Search & exports]
  P5 --> P7[7 Progress & health]
  P3 --> P8[8 RAID]
  P6 --> P9[9 Dashboards]
  P7 --> P9
  P8 --> P9
  P9 --> P10[10 Quality & release]
```

Every implementation phase exit gate: `ruff format` → `ruff check` → `mypy` → relevant `pytest` → `alembic upgrade head`
on a clean DB → app start + `/health` check → summary of files, decisions, risks.

## 11. Blocking questions

None remain. All non-blocking ambiguities are resolved above and in [assumptions.md](./assumptions.md).
Items the stakeholder may still wish to revisit are listed in the executive review summary.

## 12. Design consistency review (performed)

Cross-checked documents for contradictions; resolutions applied:

1. **Overrides and administrator identity** — permissions.md, security.md and business-rules.md all state that
   `progress.override` / `health.override` are granted only to the Admin role, which belongs to one account with no
   default password.
2. **Stored vs. calculated values** — daily-entry hour totals are *derived columns* written only by the
   capacity calculation module on each save (documented in database-schema.md and business-rules.md);
   percentages are never stored, always computed from stored numerators/denominators by one helper
   (`ratio_pct`) — no duplicated formulas across layers.
3. **Reportable statuses** — KPI definitions, dashboards, CSV "KPI" exports and progress calculations all use
   the same `reportable_entry_statuses` setting.
4. **Health priority mapping** — "important" = High, "critical" = Critical for milestones and actions in both
   business-rules.md and kpi-definitions.md.
5. **Hours storage** — integer minutes everywhere (schema, CSV export emits decimal hours with 2 dp).
6. **Overdue** — never stored; computed from due date/timestamp + non-terminal status in all docs.
7. **Git** — used for source control only; no document requires Git commands to run or distribute the app.

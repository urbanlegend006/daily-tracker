# API and Route Overview

Two route families share the same services and permission checks:

| Family | Prefix | Output | Notes |
|---|---|---|---|
| Pages and HTMX partials | `/…` | HTML (Jinja2) | Post/Redirect/Get after writes; partial HTML when `HX-Request: true` |
| JSON API | `/api/v1/…` | JSON (Pydantic) | Authenticated OpenAPI document at `/api/openapi.json` (the CDN-based Swagger UI is disabled) |

## Conventions (JSON API)

- Authentication: the same signed session cookie as the pages (sign in at `/login` first). No session →
  `401 sign_in_required`; a session ended by a password reset, lockout or deactivation → `401 session_ended`; a
  temporary password that must be changed → `403 password_change_required`.
- Writes (`POST`, `PUT`) require the `X-CSRF-Token` header (value from the page's `csrf-token` meta tag). They may
  send an `Idempotency-Key` header (up to 128 characters); repeating a key whose first request completed returns
  `409 already_processed` instead of applying the change again.
- Pagination: `?page=1&page_size=25` (max 200) → `{"items": [...], "page": 1, "page_size": 25, "total": 0}`.
- Sorting: `?sort=code` / `?sort=-code` on whitelisted fields; Activity Search sorts `date`, `engineer`, `status`,
  `recorded`, `project_hours`.
- Filtering: typed query parameters per resource; daily entries accept every Activity Search filter.
- Concurrency: send `version`; a stale value returns `409 conflict`.
- Status codes: 200, 201 (+ `Location`), 401 `sign_in_required` / `session_ended`, 403 `role_required` /
  `admin_required` / `project_out_of_scope` / `csrf_missing` / `self_review_forbidden` / `password_change_required`,
  404, 409 `conflict` / `duplicate_daily_entry` / `integrity_error` / `already_processed`, 413, 422
  `validation_error` and rule codes, 500 `internal_error`, 503 `not_saved` (the database rejected the write; nothing
  was saved, so it is safe to retry).

### Error structure

```json
{
  "error": {
    "code": "validation_error",
    "message": "Please correct the highlighted problems.",
    "field": "works[0].metrics[1].passed",
    "details": [{"code": "validation_error", "field": "works[0].metrics[1].passed", "message": "…"}],
    "request_id": "6c1f…"
  }
}
```
HTML forms re-render with the submitted values, inline messages and an error summary (`role="alert"`).

## Pages and partials

| Area | Routes |
|---|---|
| Sign-in | `GET/POST /login`, `GET/POST /register`, `GET/POST /forgot-password`, `GET/POST /account/password`, `GET/POST /account/profile`, `POST /logout` |
| Dashboard | `GET /` (filters `work_date`, `start_date`, `end_date`, `team_id`, `user_id`, `project_id`, `health`; HTMX partial for the team section), `POST /dashboard/team/bulk-review`, `GET /capacity/forecast` |
| Daily entries | `GET /entries` (`?week=today`), `POST /entries/week/submit`, `GET /entries/new?work_date=`, `POST /entries`, `GET /entries/{id}`, `GET /entries/{id}/edit`, `POST /entries/{id}`, `POST /entries/{id}/transition` (`review`, `return`, `lock`, `unlock`, `comment`), `POST /entries/{id}/discard`, `POST /entries/copy`, `POST /entries/partials/totals` |
| Leaves & Notifications | `GET/POST /leaves`, `POST /leaves/{id}/delete`, `GET /leaves/team`, `GET /notifications`, `GET /notifications/badge`, `GET /notifications/dropdown`, `POST /notifications/{id}/open`, `POST /notifications/{id}/read`, `POST /notifications/read-all` |
| Follow-ups | `GET /followups`, `GET /followups/new?metric_id=`, `POST /followups`, `GET/POST /followups/{id}`, `POST /followups/{id}/phase`, `POST /followups/{id}/archive` |
| Activity search and reports | `GET /search/activity` (HTMX results partial, keyword `q`), `GET /reports`, `GET /reports/export/{dataset}.csv` |
| Projects | `GET /projects`, `GET/POST /projects/onboard` (with project templates), `GET /projects/{id}?tab=overview|team|plan|progress|health|raid|activity|history`, `GET/POST /projects/{id}/edit`, `POST /projects/{id}/on-hold`, `POST /projects/{id}/archive`, `GET/POST /project-requests` |
| Project children | `POST /projects/{id}/assignments[/{item}]`, `/phases/{phase_id}`, `/deliverables[/{item}]`, `/snapshots`, `/progress-override`, `/health/recalculate`, `/health-override` |
| Project search and progress | `GET /projects/progress?project_id=&start_date=&end_date=&phase_id=&health=&status=` |
| RAID | `GET /raid?tab=risks|blockers|dependencies|actions`, `GET /raid/new?kind=`, `POST /raid/{kind}`, `GET/POST /raid/{kind}/{id}`, `POST /raid/{kind}/{id}/archive` |
| Administration | `/admin`, `/admin/users[?status=][/new\|/{id}]`, `POST /admin/users/{id}/status` (`activate`, `reject`, `deactivate`, `reactivate`), `/role`, `/unlock`, `/temporary-password`, `POST /admin/password-resets/{id}/approve\|reject`, `/admin/teams[/{id}/edit]`, `/admin/roles[/{id}]`, `POST /admin/role-requests/{id}/approve\|reject`, `/admin/project-requests`, `POST /admin/project-requests/{id}/approve\|reject`, `/admin/lookups/{activity-types\|testing-categories\|job-functions}[/{id}]`, `/admin/settings`, `/admin/calendar`, `/admin/backups` |
| Capacity, roles and audit | `GET /capacity`, `POST /capacity/{user_id}`, `GET/POST /roles/request`, `GET /audit` |
| Operations | `GET /health` → `{"status":"ok"}` |

## JSON API resources (`/api/v1`)

| Resource | Endpoints |
|---|---|
| Users, teams, roles | `GET /users`, `GET /users/{id}`, `GET /teams`, `GET /roles` (with grants) |
| Projects | `GET /projects` (`status`, `health`, `sort`), `POST /projects`, `GET/PUT /projects/{id}` |
| Assignments, phases, milestones, deliverables | `GET/POST /projects/{id}/{assignments|phases|milestones|deliverables}`, `PUT /projects/{id}/{kind}/{item_id}` |
| Progress and health | `GET /projects/{id}/snapshots`, `POST /projects/{id}/snapshot`, `POST /projects/{id}/progress-override` 🛡, `GET /projects/{id}/health-history`, `POST /projects/{id}/health/recalculate`, `POST /projects/{id}/health-override` 🛡 |
| Daily entries | `GET /daily-entries` (search filters), `POST /daily-entries[?submit=true]` (nested work entries and metrics), `GET/PUT /daily-entries/{id}`, `POST /daily-entries/{id}/transitions` `{action, comment, version, confirmed_work_ids}` |
| Work entries and metrics | `GET /daily-entries/{id}/work-entries`, `GET /work-entries/{id}/metrics` (with calculated rates) |
| Follow-ups | `GET /follow-ups` (`review_status`, `overdue`), `POST /follow-ups`, `PUT /follow-ups/{id}` |
| RAID | `GET/POST /raid/{risks|blockers|dependencies|actions}`, `PUT /raid/{kind}/{id}` |
| Dashboards | `GET /dashboards/personal`, `GET /dashboards/team` |
| Search and exports | `GET /search/activity`, `GET /exports/{dataset}` (`text/csv`) |
| Settings and audit | `GET /settings` 🛡, `PUT /settings/{key}` 🛡, `GET /audit-logs` |

🛡 = Admin role only.

# Business Rules

All rules are deterministic. Thresholds marked ⚙ live in `app_settings` (Admin-editable, audited).
Implementation homes: `app/calculations/*` (pure functions) and `app/services/*` (validation, state machine).

## 1. Identity and scope

- BR-ID-1: Only active accounts (`account_status = 'active'`) can sign in or be selected and assigned. Registrations
  are pending until the Admin activates them; rejected and deactivated accounts can't sign in.
- BR-ID-2: Sign-in, failed sign-in, lockout, sign-out, registration, activation, role and password changes are
  audited with client IP. Passwords are never recorded.
- BR-ID-3: Admin-only permissions are effective only through the Admin role. They can't be granted to other roles.
- BR-ID-4: There is one Admin account (`admin`). The Admin role can't be requested at registration or assigned in the
  application, and the Admin can't change their own status or role.
- BR-ID-5: "Override" refers to the project's progress or health value. Daily-entry correction uses the normal
  audited return/unlock workflow, not direct overwrite.
- BR-ID-6 (scope): `own` = records where user_id is the actor; `team` = members of teams the actor leads or manages
  (or belongs to with a lead/manager role); `project` = projects where actor is PM/validation lead/engineering lead
  or has an active lead-type assignment; `all` = everything.
- BR-ID-7: Emails must be in the `@pfizer.com` domain and are unique (case-insensitive). Passwords are 12–128
  characters and not the email. Ten consecutive failures lock the account for 30 minutes (configurable in `.env`).

## 2. Daily-entry lifecycle

```mermaid
stateDiagram-v2
  [*] --> Draft: create / copy previous
  Draft --> Submitted: submit (owner, validations pass)
  Draft --> [*]: discard (owner, never submitted)
  Submitted --> Reviewed: review (lead/manager in scope, not owner, flags confirmed)
  Submitted --> Returned: return (lead/manager, comment required)
  Returned --> Submitted: resubmit (owner)
  Reviewed --> Locked: lock (lead/manager/admin)
  Reviewed --> Returned: unlock-return (Admin, reason)
  Locked --> Returned: unlock-return (Admin, reason)
```

| Rule | Description |
|---|---|
| BR-DE-1 | One non-archived entry per (engineer, work_date). Creating a duplicate redirects to the existing entry. |
| BR-DE-2 | Editable only in Draft or Returned, only by the owner (or the Admin, audited). |
| BR-DE-3 | Work date may not be more than 1 day in the future ⚙ (`max_future_days`=1) and not earlier than 90 days before the user's account creation ⚙ (back-entry window). |
| BR-DE-4 | Draft save accepts incomplete data (only type/range checks). Submit runs full validation (§3, §4). |
| BR-DE-5 | Engineers cannot review/return/lock their own entry (service + DB CHECK). |
| BR-DE-6 | Review requires all `assignment_warning` flags confirmed (SD-6). |
| BR-DE-7 | Return and unlock require a comment ≥ 10 chars, stored in review_comments and audit. Unlock is Admin-only. |
| BR-DE-8 | Copy previous: creates a Draft for a chosen date copying job function, project-work rows (project, phase, workstream, module, feature, activity type, title, next planned activity → description) and metric group *shells* (category, execution type, suite) with **all hours and counts reset to 0**, statuses reset to `in_progress`, follow-ups not copied. User must review before submitting. |
| BR-DE-9 | Every transition is audited (`status_transition` + specific action). |
| BR-DE-10 | Progress, health, utilization and effort reports use reportable statuses only (Submitted, Reviewed, Locked); search and entry-level exports show every status the viewer may see. |

## 3. Capacity and hours (spec §20)

Inputs (hours, stored as minutes): standard S, leave L, holiday H, meeting M, training T, admin A, support U,
other O; project hours P = Σ project_work.hours.

| Quantity | Formula |
|---|---|
| Available capacity | `AV = S − L − H` (validation guarantees L + H ≤ S, so AV ≥ 0) |
| Non-project hours | `NP = M + T + A + U + O` |
| Total recorded | `TR = P + NP` (leave and holiday are *not* recorded work) |
| Productive hours | `PH = P + Σ(x ∈ {M,T,A,U,O} where productive_flag[x] ⚙)` defaults: M ✔, U ✔, T ✘, A ✘, O ✘ |
| Capacity utilization | `PH / AV × 100`; AV = 0 → Not applicable |
| Project allocation utilization | `P / AV × 100`; AV = 0 → Not applicable |
| Overtime | `max(0, TR − AV)` |
| Unaccounted time | `max(0, AV − TR)` |

Validation:

| Code | Level | Rule |
|---|---|---|
| CAP-E1 | error (draft+submit) | Each hour value ≥ 0 and a multiple of the increment ⚙ (0.25 h). |
| CAP-E2 | error | `L + H ≤ S`. |
| CAP-E3 | error | `TR + L + H ≤ max_daily_hours` ⚙ (24). |
| CAP-E4 | error (submit) | If overtime > `overtime_explanation_threshold` ⚙ (2.0 h) then overtime_explanation required. |
| CAP-E5 | error (submit) | If `day_status ≠ on_leave` and AV > 0 then TR > 0. |
| CAP-W1 | warning | TR > AV ("over capacity"). |
| CAP-W2 | warning | TR < AV ("under recorded capacity", shows unaccounted hours). |
| CAP-W3 | warning | Full-day leave (AV = 0) but project/non-project hours recorded. |

Derived `calc_*` columns are recomputed by `app/calculations/capacity.py::calculate_capacity()` on every save, inside the same transaction. Errors marked *(submit)* are warnings on draft save.

## 4. Project-work and test-metric validation (spec §12–13)

| Code | Level | Rule |
|---|---|---|
| PW-E1 | error (submit) | Project, activity type and title are required; hours must be > 0 (0 is allowed only when status is `blocked`/`on_hold`). |
| PW-E2 | error | Project must not be archived/cancelled/completed; must be `onboarding`/`active`/`on_hold` (on_hold → warning). |
| PW-E3 | error | Phase, if given, belongs to the project. |
| PW-W1 | warning + flag | Engineer not actively assigned to the project on work_date → `assignment_warning=1` (SD-6). |
| PW-E4 | error (submit) | Status `blocked` requires has_blocker = 1 and a blocker title (blocker row created/linked). |
| TM-E1 | error | All counts non-negative integers (form, Pydantic, DB CHECK). |
| TM-E2 | error | passed, failed, blocked, skipped each ≤ executed. |
| TM-E3 | error | passed + failed + blocked + skipped ≤ executed (DB CHECK too). |
| TM-E4 | error (submit) | planned > 0 and executed > planned ⇒ variance_explanation required. |
| TM-E5 | error (submit) | automated > automation_candidates ⇒ variance_explanation required. |
| TM-W1 | warning | reviewed > designed; designed > planned (planned > 0). |
| TM-W2 | warning | executed > 0 but passed+failed+blocked+skipped < executed ("results not fully classified"). |
| TM-W3 | warning | failed > 0 and no follow-up linked. Becomes a submit error if `require_followup_for_failures` ⚙ is true (default **false**, because the acceptance scenario records Project 2 UI failures without a follow-up). |
| TM-I1 | rule | Not-run is reported separately and never added to executed. |
| TM-I2 | rule | Metric groups are optional; no metric group required for non-testing activity types. |

Same rules run in the browser (HTML `min`, `step`, plus `static/js/entry-form.js` for cross-field checks)
and on the server (Pydantic validators + service). Server is authoritative.

## 5. Project progress method (spec §18)

### 5.1 Configuration
Each project uses its own configuration or the global default (`project_id IS NULL`). Methods:

**A. `weighted_dimensions` (default, rule `progress-v1`)**

| Dimension | Default weight | Source | Formula (cumulative from project start to snapshot date, reportable entries only) |
|---|---|---|---|
| Requirements & planning | 10 % | manual | Lead-entered % (defaults to previous snapshot value, else 0) |
| Test design | 20 % | metric | `min(100, Σdesigned / project.planned_test_cases × 100)` |
| Environment & data readiness | 10 % | manual | Lead-entered % |
| Test execution | 30 % | metric | `min(100, Σexecuted / project.planned_test_cases × 100)` |
| Automation | 15 % | metric | `min(100, Σautomated / project.planned_automation_candidates × 100)` |
| Defect closure | 10 % | metric | `min(100, Σdefects_closed / Σdefects_raised × 100)` |
| Final validation & sign-off | 5 % | manual | Lead-entered % |

Active weights must sum to exactly 100.00 % (error otherwise). A dimension whose denominator is 0 is *not applicable*
and excluded; remaining weights are re-normalized:

`calculated_overall = Σ(wᵢ × pᵢ) / Σ wᵢ` over applicable dimensions. If none applicable → null.

**B. `milestone_weighted`** — `calculated_overall = Σ(weightᵢ × progressᵢ) / Σ weightᵢ` over non-cancelled,
non-archived milestones; active milestone weights must sum to 100 %.

### 5.2 Planned progress
- Weighted method: linear — `planned = baseline + (100 − baseline) × clamp(elapsed_days / total_days, 0, 1)`,
  where `elapsed_days = snapshot_date − start_date`, `total_days = planned_end − start_date` (≥ 1).
- Milestone method: `Σ weight of milestones whose planned_completion ≤ date` + for milestones in progress
  (planned_start ≤ date < planned_completion) the linear fraction of their weight.

### 5.3 Other snapshot values
| Value | Formula |
|---|---|
| Phase progress | Σ(phase.progress × phase planned days) / Σ planned days (equal weights if dates missing) |
| Milestone progress | as method B (computed for information even when method A is primary) |
| Approved overall | override value if active override else calculated |
| Schedule variance (pp) | `approved_overall − planned_overall` (negative = behind) |
| Planned effort to date | `total_planned_effort × clamp(elapsed/total, 0, 1)` |
| Actual effort to date | Σ project_work.hours for project, work_date ≤ snapshot date, reportable entries |
| Effort remaining | `max(0, total_planned_effort − actual_effort_to_date)` |
| Effort variance (h) | `actual_effort_to_date − planned_effort_to_date` |
| Effort variance (%) | `effort_variance / planned_effort_to_date × 100`; planned = 0 → N/A |
| Forecast completion | If approved_overall = 100 → the snapshot date. If approved_overall > 0 and elapsed ≥ 1: `snapshot_date + ceil((100 − actual) × elapsed / actual)` days. Else null ("Insufficient data"). |

### 5.4 Overrides
Allowed only for permission `progress.override` (Admin only).
Requires: override value, reason
(≥ 10 chars), review date (≤ 90 days ahead ⚙). Calculated value is always stored alongside. Expired overrides
(review date passed) are flagged "Override review due" and stop applying at the next snapshot. Audited.

## 6. Project health rules (spec §19, rule `health-v2`)

Precedence: project `on_hold` → **On hold**; `pending`/no planned end or no
snapshot → **Not assessed**. Otherwise evaluate every rule; result = worst level triggered (Red > Amber > Green).
All triggered rules are stored with observed value and threshold.

| Code | Level | Condition | Default ⚙ |
|---|---|---|---|
| H-R1 | Red | behind plan > red threshold pp (`planned − actual`) | 15 |
| H-R2 | Red | active blocker with severity `critical` | — |
| H-R3 | Red | overdue milestone with priority `critical` | — |
| H-R4 | Red | overdue action item with priority `critical` | — |
| H-R5 | Red | forecast completion > planned end + N days, or today > planned end and approved < 100 % | 14 |
| H-R6 | Red | actual effort exceeds estimated effort to date by > red overrun threshold | 15 % |
| H-A1 | Amber | behind plan > amber threshold and ≤ red threshold | 5 |
| H-A2 | Amber | active risk with severity `high` or `critical` | — |
| H-A3 | Amber | overdue milestone with priority `high` | — |
| H-A4 | Amber | overdue action item with priority `high` | — |
| H-A5 | Amber | test failure rate over last N days > threshold, with ≥ min executed | 20 %, 14 d, 20 tests |
| H-A6 | Amber | actual effort exceeds estimated effort to date by > amber threshold and ≤ red threshold | 10 % |
| H-E0 | Info | effort health not evaluated because no effort estimate was given for this project (`planned_effort_min = 0`) | — |
| H-A7 | Amber | forecast completion > planned end (≤ N days) | — |
| H-A8 | Amber | active blocker with severity `high` | — |
| H-G | Green | no rule triggered | — |

"Active" = status not terminal (risk: open/monitoring/occurred; blocker: open/in_progress).
Health overrides: permission `health.override` (Admin only),
reason ≥ 10 chars, expiry date required; effective health =
override until expiry, then calculated. Every calculation or override writes `project_health_history` only when
effective health or the triggered-rule set changes, or on every snapshot/override. `projects.current_health` is updated.

## 7. Risk scoring (spec §26)

`risk_score = probability (1–5) × impact (1–5)`. Severity bands ⚙: Low 1–4, Medium 5–9, High 10–14, Critical 15–25.

| P \ I | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| 5 | 5 M | 10 H | 15 C | 20 C | 25 C |
| 4 | 4 L | 8 M | 12 H | 16 C | 20 C |
| 3 | 3 L | 6 M | 9 M | 12 H | 15 C |
| 2 | 2 L | 4 L | 6 M | 8 M | 10 H |
| 1 | 1 L | 2 L | 3 L | 4 L | 5 M |

High/Critical risks require owner and target date. Changing bands triggers severity recomputation (audited).

## 8. Overdue rules

| Item | Overdue when | Terminal statuses |
|---|---|---|
| Failure follow-up | `now_utc > due_at` | closed (`app/domain/choices.py::TERMINAL["followup"]`) |
| Action item | `due_date < today(display TZ)` | done, cancelled |
| Milestone | `planned_completion_date < today` | completed, cancelled |
| Blocker | `target_resolution_date < today` | resolved, closed |
| Dependency | `required_by_date < today` | met, cancelled |
| Deliverable | `planned_date < today` | delivered, accepted, cancelled |
Overdue is computed, never stored: Python `app/calculations/overdue.py` and the SQL filters both use the
terminal-status sets in `app/domain/choices.py::TERMINAL` (the single definition shared by both).

## 9. Assignments (spec §16)

| Code | Level | Rule |
|---|---|---|
| AS-E1 | error | end ≥ start; allocation 0–100 %. |
| AS-E2 | error | Overlapping active assignment for same user + project. |
| AS-E3 | error | User inactive or project archived. |
| AS-W1 | warning | User's total allocation across projects > 100 % on any overlapping date. |
| AS-W2 | warning | Assignment outside project start/planned end dates. |

## 10. Milestones and deliverables

- MS-E1: completion ≥ start; actual completion required when status = completed (progress forced to 100 %).
- MS-E2: when project method = milestone_weighted, active weights sum = 100 % (validated on save of any milestone and
  on switching method; save allowed with warning while project status is `pending`).
- MS-E3: dependencies within same project, acyclic.
- DL-E1: acceptance status `accepted` requires status `delivered`/`accepted`.

## 11. Deterministic summaries (spec §25)

Templates in `app/calculations/summaries.py`, inputs are typed values only (never free text). Example output:
"John recorded 8 project hours across 2 projects on 16 November 2026. A total of 29 tests were executed: 13 passed
and 16 failed. One failed-test follow-up is pending validation-lead review."
Rules: number words for 0–10 at sentence start ("One", "No"), pluralization helper, omit clauses with no data
("No tests were executed."), format hours `8` / `7.5`, never output None/null/NaN/undefined/infinity.

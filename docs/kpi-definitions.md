# KPI Definitions

All KPIs share one implementation: `app/calculations/capacity.py::ratio_pct(numerator, denominator)` (used by
`app/calculations/rates.py::metric_rates`, which defines every metric KPI once in `RATE_DEFINITIONS`) returns `Decimal | None`
(`None` when denominator is 0 or either input is missing). Aggregate KPIs sum numerators and denominators in SQL,
then call the same helper — formulas are never re-implemented in SQL, JavaScript or templates.

Display (`app/calculations/rates.py::format_percent`, the `pct` template filter): 1 dp, round-half-up, trailing `.0` removed; `None`, NaN or infinity → "Not applicable"
in detail views, "—" with `title="Not applicable"` in tables/charts. NaN/∞/None/null/undefined never reach the UI.
CSV: empty cell for not applicable.

Population: unless stated, dashboard aggregations use the configured `reportable_entry_statuses` setting (default
Submitted, Reviewed, Locked), while project progress/health/report and ranged CSV exports use `submitted`, `reviewed`,
`locked` (`app/services/progress.py::REPORTABLE_STATUSES`), excluding archived rows. Dashboard history follows this same
population; the current-day entry status is shown separately. Expected-entry counts exclude configured shared
non-working days (`non_working_days`) as well as weekdays excluded by `working_weekdays`.

## 1. Test-metric KPIs (per metric group, or summed across any filter)

| KPI | Formula | Zero-denominator | Notes |
|---|---|---|---|
| Pass rate | passed / executed × 100 | N/A | |
| Failure rate | failed / executed × 100 | N/A | |
| Blocked rate | blocked / executed × 100 | N/A | |
| Skipped rate | skipped / executed × 100 | N/A | |
| Execution progress | executed / planned × 100 | N/A | May exceed 100 % (re-runs); explanation required. |
| Test-design progress | designed / planned × 100 | N/A | |
| Review progress | reviewed / designed × 100 | N/A | |
| Automation progress | automated / automation_candidates × 100 | N/A | |
| Automation savings (h) | automated_runs × max(0, manual_min − automated_min) / 60 | 0.0 h | `automated_runs` = executed count on `automated` metric groups (fallback `scripts_executed`), via `automation_savings_hours()` (`15` / `1` min Admin defaults, 1 dp). |
| Defect density (per 100 tests) | defects_raised / executed × 100 | N/A | Computed via `defect_density_per_100()` (1 dp, `ROUND_HALF_UP`). |
| Defect closure rate | defects_closed / defects_raised × 100 | N/A | May exceed 100 % (closing older defects). |
| Tests executed / passed / failed / blocked / skipped / not run | Σ counts | 0 is valid | Not-run never added to executed. |

## 2. Capacity KPIs

| KPI | Formula | Zero-denominator |
|---|---|---|
| Available capacity (h) | standard − leave − holiday | — |
| Total recorded (h) | project + meeting + training + admin + support + other | — |
| Productive (h) | project + productive-flagged non-project hours | — |
| Capacity utilization | productive / available × 100 | N/A (e.g. full-day leave) |
| Project allocation utilization | project / available × 100 | N/A |
| Overtime (h) | max(0, recorded − available) | — |
| Unaccounted (h) | max(0, available − recorded) | — |
| Team capacity utilization | Σ productive / Σ available × 100 over the filter | N/A |
| Over-capacity engineer (day) | recorded > available | — |
| Under-recorded engineer (day) | recorded < available and available > 0 | — |
| Missing entry | expected workday for an active team member with no non-archived entry in a reportable status | — |
| Submission rate | reportable entries / expected entries × 100; expected entries are active team members × expected workdays in range | N/A |

## 3. Project KPIs

| KPI | Formula | Zero-denominator |
|---|---|---|
| Calculated overall progress | see business-rules §5.1 | N/A if no applicable dimension |
| Planned progress | see business-rules §5.2 | — |
| Schedule variance (pp) | approved − planned | — |
| Effort consumed (h) | Σ project_work hours | — |
| Effort variance (h / %) | actual − planned to date; % = difference ÷ planned to date × 100 | % N/A |
| Effort remaining (h) | max(0, planned total − actual) | — |
| Forecast completion | business-rules §5.3 | "Insufficient data" |
| Project test failure rate (window) | Σfailed / Σexecuted over last N days × 100 | N/A |
| Overdue actions / follow-ups / blockers / dependencies / deliverables | count meeting overdue rule (business-rules §8) | — |

## 4. Risk KPIs

| KPI | Formula |
|---|---|
| Risk score | probability × impact (1–25) |
| Severity | configurable bands (Low 1–4, Medium 5–9, High 10–14, Critical 15–25) |
| Open risks by severity | count of active risks grouped by severity |

## 5. Acceptance-scenario reference values (John, 2026-11-16)

| Item | Executed | Passed | Failed | Pass rate | Failure rate |
|---|---|---|---|---|---|
| Project 1 | 4 | 3 | 1 | 75 % | 25 % |
| Project 2 UI | 20 | 5 | 15 | 25 % | 75 % |
| Project 2 API | 5 | 5 | 0 | 100 % | 0 % |
| **Day total** | **29** | **13** | **16** | 44.8 % | 55.2 % |

Hours: P1 4 h + P2 4 h = 8 h project; available 8 h; project allocation utilization 100 %; capacity utilization 100 %;
overtime 0; unaccounted 0.

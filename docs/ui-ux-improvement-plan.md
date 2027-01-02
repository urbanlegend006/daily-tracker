# Daily Tracker UI/UX, Accessibility & Workflow Improvement Plan

**Baseline:** `main` @ `cbe16d9` ("Improve UI/UX across auth, profile, dashboard, and administration screens"), working tree clean, `origin/main` in sync.
**Scope:** Desktop web UI/UX only. No mobile/responsive/touch-target work is planned or required.

## Inputs combined into this plan

1. **DeepSeek visual review** (light + dark screenshots of login, dashboard, My Daily Activity, new entry, Projects, Project Dashboard picker/detail, RAID, Team capacity, admin hub/settings/lookups/users/audit):
   - dead zero-data dashboard charts + competing notices/CTAs;
   - repetitive Project Dashboard picker cards;
   - triple-stacked page headers (pill breadcrumb + eyebrow + H1);
   - 13-chart equal-weight project dashboard wall;
   - pill/button noise in list views and nested-card/CTA noise in the entry form.
2. **Art Director — Direction 1 "Today, then trends"** (recommended):
   - daily work surfaces before analytics; one primary entry action; duplicate day action removed;
   - "Needs attention" queue beside `My day`; projects worked on today folded into day instrument;
   - 3 primary period metrics, "More period metrics" and "More analytics" disclosures;
   - custom date inputs shown only when Custom range is selected;
   - remove decorative hover lift/glow and body glow; quieter disclosure summaries;
   - queues before charts on Team & Portfolio.
3. **design-spark concepts**:
   - Today Briefing + Next Actions;
   - Daily Entry as a Time Ledger + capacity ruler ticks;
   - Query Ribbon + removable filter chips (Activity Search → Projects → RAID);
   - Interactive RAID Triage Matrix (cell click filters item table; matrix stays full scope);
   - Activity Search Evidence Workspace (master result list + detail inspector).
4. **design-reviewer should-fix + nits**:
   - bulk-review loses team context; HTMX-refreshed select-all state not re-synced;
   - default-open disclosure close state not persisted;
   - dark outline-primary / segmented selected contrast;
   - effort chart tooltip status pill contrast;
   - live OS theme changes don't refresh charts/toggle;
   - effort-combo accessible fallback table incomplete + scroll region not focusable;
   - unwrapped wide tables in project dashboard details;
   - native `window.confirm` for saved work removal;
   - missing visual/behavioural test coverage;
   - abbreviated metric table headers, chart-palette/WCAG docs drift.
   - *Verified stale nit:* `_macros.html:138` already uses `class="alert alert-info"` — no action needed.
5. **User direction**:
   - combine all feedback and earlier discussion; keep the app within its existing requirements; only small, well-contained backend changes are acceptable;
   - **do not make mobile-view changes**; skip touch-target/mobile-scroll/mobile-baseline items;
   - add unit, integration, and Playwright browser tests for every change;
   - finish by running the **entire** quality gate and fixing everything until **100% tests pass with 100% coverage**.

---

## Hard guardrails

- **No backend behaviour drift:** no DB schema/migration changes, no changes to permission rules, auth flows, entry transitions/calculations, dashboard/chart data definitions, CSV/API payload contracts, or AI-prohibition rules.
- **Allowed small backend changes (explicitly bounded below):**
  1. `dashboard.py` bulk-review redirects preserve allowlisted team filters via a local query string; no open redirect.
  2. Pure read-only view helpers (e.g., next-actions list, project picker summary rows) assembled from existing accessible data.
  3. Optional validation in existing GET routes: `selected_entry` on Activity Search, `probability`/`impact` on RAID, optional `q` search on Project Dashboard picker. Invalid/out-of-scope values are ignored or return the existing validation-error pattern — never leak data.
  4. Small Jinja URL helper for remove-filter chips (no route changes).
- **Frontend constraints:** Jinja2 + Bootstrap 5.3 + htmx + ECharts only; no build step or framework. Use existing `--dt-*` tokens; no raw hex in templates; no gradients/glassmorphism/neon.
- **Mobile:** do not add or restyle mobile layouts, responsive breakpoints, coarse-pointer target rules, mobile scroll hints, or 320/390 visual baselines. Preserve existing markup contracts only where existing tests depend on them; when restructures alter mobile DOM, only adjust test expectations necessary for correctness — no new mobile features.
- **Preserve contracts:** every existing form action/method, input name/id, CSRF/hidden field, `hx-*` attribute, data attribute, chart ID and JSON payload, route URL and permission check.
- **Tests:** every workstream lists unit, integration, and browser/E2E coverage; desktop light/dark checks for visual changes; final `scripts/test.ps1` must pass completely.

---

## Workstream 1 — Correctness & accessibility fixes first (design-reviewer)

**Why first:** small, independently verifiable fixes; removes bugs before structural template changes.

### 1.1 Bulk review keeps team context + HTMX select-all sync
- **Files:** `app/routes/dashboard.py`, `app/templates/partials/team_dashboard.html`, `app/static/js/app.js`.
- **Implementation:**
  - Add an allowlist redirect helper in `dashboard.py`: accept filter fields `team_period, work_date, start_date, end_date, user_id, project_id, health` plus `personal_period, personal_start_date, personal_end_date` from the submitted form; rebuild a local query string with `urlencode` and always append `team_tab=1#team-heading`. Apply to both the "no entry_ids" error redirect and the success redirect. Fallback remains `/?team_tab=1#team-heading`. Never accept an arbitrary URL.
  - Add hidden filter inputs to the bulk-review form (values from current `query`).
  - In `app.js`: extract `initSelectAll(root = document)` from DOMContentLoaded logic. It must bind master/row listeners once (dataset guard), initialize the submit button `disabled` when zero selected, and sync master checked/indeterminate state and the count text. Call on load and on `htmx:afterSwap` for both the swapped element and any containing `#team-dashboard`/scopes.
- **Tests:**
  - *Integration:* POST bulk review with filters → 303 `Location` preserves filters + `team_tab=1#team-heading`; no selection → same redirect; invalid/extraneous fields dropped; HTML form contains hidden filter inputs; existing permission/transition behaviour unchanged.
  - *Browser:* team tab → filter → HTMX swap → "Mark selected reviewed" starts disabled; Select all updates count/disabled/indeterminate; individual selections sync; bulk review returns to Team tab with filters.
  - *Unit:* allowlist query builder (if extracted as function) handles empty/unknown values/encoding.

### 1.2 Persist both disclosure states
- **Files:** `app/static/js/app.js`.
- **Implementation:** In `initDisclosures`, read stored value; if `"open"` or `"closed"`, set `details.open = saved === "open"` before binding. Keep HTMX re-init.
- **Tests (Browser):** default-open `team-at-risk`/`team-blockers`: close → reload stays closed; open → reload stays open; default-closed sections stay closed/open correctly after reload and after HTMX refresh.

### 1.3 Live system-theme changes update app state and charts
- **Files:** `app/static/js/app.js`, `theme-init.js` (color consistency only).
- **Implementation:** In `app.js`, register `matchMedia("(prefers-color-scheme: dark)")` change listener; when root preference is `system`, call `applyTheme(media.matches ? "dark" : "light", "system")`. This updates toggle icon/label/`aria-pressed`, meta theme-color and dispatches `dt:themechange` so `charts.js` re-renders. Align dark theme-color value between `theme-init.js` and `app.js` (both `#181B26`, matching `--dt-bg-card` dark).
- **Tests (Browser):** with `system` preference, `page.emulate_media(color_scheme="dark")` → toggle `aria-pressed=true`, label/icon update, computed ECharts text color matches dark palette; back to light updates all; explicit saved light/dark preference is unaffected.

### 1.4 Dark-theme outline-primary / segmented control contrast
- **Files:** `app/static/css/app.css` (dark `.btn-outline-primary`; shared selected control rule used by Manual | Automated in `entry-form.js`).
- **Implementation:** In dark rule explicitly set `--bs-btn-hover-color`, `--bs-btn-active-color` to inverse/white-on-primary tokens and use an AA-safe hover/active background (e.g., `--dt-primary-fill` / existing dark accent pairing), matching active border. Ensure checked segmented labels use the same token-derived color pair in both themes; no raw hex in templates.
- **Tests:**
  - *Browser:* computed contrast ≥ 4.5:1 for normal/hover/focus/checked/disabled states of dark outline-primary and entry-form Manual/Automated control, plus light regression; axe dark/light passes.
  - *Integration:* CSS assertions or markup check for the shared classes remain.

### 1.5 Effort chart tooltip status pill contrast
- **Files:** `app/static/js/charts.js` (~line 482), `app/static/css/app.css` (`.dt-chart-tip-pill` ~1895).
- **Implementation:** Render `<span class="dt-chart-tip-pill tone-${state}">…</span>` instead of inline solid background; remove unconditional `color:#fff`; let existing `.tone-green/amber/red` supply AA foreground/background pairs (add `not_evaluated` fallback tone if needed).
- **Tests (Browser/Unit-in-page):** evaluate tooltip formatter output / rendered tooltip pill for green, amber, red in light and dark; computed contrast ≥ 4.5:1; status text present.

### 1.6 Saved-work removal uses styled confirm modal
- **Files:** `app/static/js/entry-form.js` (~266, 604-608), existing `data-confirm` capture handler in `app.js`.
- **Implementation:** Give saved-row remove buttons `data-confirm="Remove this saved project work when you save the entry?"`; delete direct `window.confirm` branch so capture handler shows `#dt-confirm-modal`, and confirmed second click removes row once and triggers `renumber()`/`sync()`. Ensure unsaved-row removal stays immediate and unaffected.
- **Tests (Browser):** editing entry with saved work → clicking remove opens modal (no native dialog); Cancel keeps row; Confirm removes row once and recalculates totals; draft editing/regression tests updated.
- **Integration:** rendered/JS-created saved-row remove button carries `data-confirm`.

### 1.7 Effort-combo accessible fallback data table
- **Files:** `app/templates/_macros.html` (`chart` macro), `app/static/js/charts.js` (no payload change).
- **Implementation:** Special-case `spec.type == 'effort_combo'` in the chart macro. Render columns: Date, Daily hours, Engineer breakdown, Cumulative actual (h), Estimated (h), Amber threshold (h), Red threshold (h), Effort status — sourced from `spec.categories`, `daily_hours`, `daily_breakdown`, `actual_cumulative`, `estimated_cumulative`, `amber_line`, `red_line`, `rag` with `—` for `none` and human status labels (Within estimate / Over +amber% / Over +red% / Not evaluated; use threshold pct values). Keep existing generic path for all other chart types. Wrap the scroll container with `tabindex="0" role="region" aria-label="<chart title> data table"`.
- **Tests:**
  - *Integration:* project dashboard with estimate renders all nine columns, per-engineer breakdown, thresholds and RAG labels in `<details>` table; project without estimate shows “Not evaluated” and dashes; `role=region`/`tabindex`/`aria-label` present; chart JSON payload unchanged.
  - *Browser:* open "View data table", keyboard-focus region and scroll; table remains hidden from aria tree until opened (native details).

### 1.8 Wide project-detail tables wrapped as keyboard-accessible scroll regions
- **Files:** `app/templates/project_progress.html` (Effort by engineer, Effort by activity type, Historical progress, Recent daily activity, plus other detail tables as needed).
- **Implementation:** Wrap tables in `.table-responsive.responsive-table-scroll` with `tabindex="0" role="region" aria-label="<unique descriptive label>"`. No mobile-specific CSS/hints added; existing responsive wrappers kept.
- **Tests:** *Integration:* every wide table in project-progress detail has focusable region wrapper with unique aria-label; *Browser:* Tab reaches wrappers, arrow keys scroll when overflow; no clipped headers at 1440 desktop.

### 1.9 Small corrections & documentation alignment
- **Files:** `app/templates/entry_detail.html` (abbreviated headers ~83, 153-164), `docs/ui-design-language.md`, `docs/ui-specification.md`, `app/templates/_macros.html` (verify alert class).
- **Implementation:**
  - Use `<abbr title="…">` or visually hidden full labels for `Des`, `Rev`, `Auto`, `Block`, `Skip`, `P`/`F`; expose Passed/Failed in summary badge text.
  - Update `ui-design-language.md` chart palette to the actual 12 colors per theme from `charts.js:4-11`; note WCAG 2.2 and desktop target expectations in `ui-specification.md`.
  - Confirm `_macros.html:138` already has `alert alert-info` (no edit unless regression).
- **Tests:** Integration assertions for abbreviated headers/aria labels; docs are covered by doc/lint checks; UI coverage gate unaffected.

---

## Workstream 2 — Dashboard: "Today Briefing + Next Actions" (Direction 1 + design-spark #1)

**Files:** `app/templates/dashboard.html`, `app/templates/partials/team_dashboard.html`, optional pure helper in `app/services/dashboard.py`, `app/routes/dashboard.py`, `app/static/css/app.css`, `app/static/js/dashboard.js`, `app/templates/_macros.html`.

### 2.1 Header and one primary action
- Page header keeps one primary entry action (`New daily entry` / `Open today's entry`); remove duplicated text `Open entry`/`Add entry` from `.day-instrument-head` (status badge remains).
- Apply header chrome rule from Workstream 5 to dashboard (eyebrow stays since Dashboard has no breadcrumb; keep compact title/date).

### 2.2 Today briefing + Needs attention queue
- Below header, desktop 2-column grid: left existing `.day-instrument` (status, recorded/available, utilization, allocation meter, summary) plus a quiet tag row of **Projects worked on today** (remove the separate `personal-projects-today` detail card).
- Right: semantic `<ol>` "Needs attention" with at most 5 actions, each a single clear link plus mono index and metadata/state label (Overdue / Draft / Review / Follow-up / At risk). Priority:
  1. returned/overdue draft/missing entry (render compact amber attention copy with existing missing-date links/details inside the first action, or keep the existing amber attention panel above the grid as the single missing/draft callout and exclude it from the queue — pick one and remove duplicate CTA; preserve `missing-heading` semantics/links and reminder text);
  2. entry reviews awaiting current user (permission-aware);
  3. overdue assigned actions;
  4. pending failed-test follow-ups;
  5. critical blockers / at-risk projects.
- Empty state: “Nothing needs your attention. Your next scheduled work will appear here.”
- **Backend helper (optional but recommended for testability):** add pure `build_next_actions(...) -> list[NextAction]` in `app/services/dashboard.py` that maps existing `personal`/`team` payload collections to prioritised actions with permission checks (no new SQL/calculation changes). Pass to template from existing `dashboard_page`; personal tab uses personal actions, team tab includes team-scoped review/at-risk/blocker actions.
- Remove the standalone `personal-followups` and `personal-overdue` detail cards whose information moves into the queue (keep any remaining data reachable through destination pages).
- **Team tab:** show role-aware Needs attention / operational queues before charts. Reorder `partials/team_dashboard.html`: summary + compact queues (Pending reviews with existing Daily entries/Follow-ups sub-tabs and bulk controls, At-risk projects, Active blockers, Capacity exceptions) before "Trends and diagnostics"; keep Team daily entries and remaining details below charts. Preserve `#team-dashboard`, `#pending-reviews-tabs`, bulk form ids and HTMX refresh contract. Avoid moving the same cards twice.

### 2.3 Analytics hierarchy
- Period toolbar compact; retain hidden query params and `data-dashboard-filters`.
- Show `From`/`To` (personal) and `From`/`To`/`Exact date` (team) only when matching `custom` (or exact date) option is selected; preset selections disable/hide irrelevant inputs so preset submission is clean. On validation error, keep submitted invalid values visible exactly as today. Implement initial server markup + `dashboard.js` change listener; no URL/parameter renames.
- Getting started checklist: move out of the analytics midpoint into the details area, collapsed by default (preserve `#first-steps` links/done state; auto-open only if no entries? keep simple: default closed with "Getting started (N left)" summary).
- Personal KPI rail: promote 3 primary metrics (Recorded hours, Capacity utilization, Entry completeness); move Productive hours, Overtime, Unaccounted capacity into a native `<details>` "More period metrics" row; tests metrics row only when executed > 0.
- Empty period state: when `p.history.recorded_min == 0`, show one compact empty-state card/note with a single CTA instead of rendering zeroed metrics + empty chart shells; hide the analytics grid and link/offer “Preview analytics” disclosure or simply explain no data for period. Remove misleading empty charts with 0–1 axes/legends. Keep the note's text/CTA semantics and `data-testid` used by tests.
- Charts: show primary two (Effort, Utilization) side by side; place remaining charts (Allocation, Tests, Progress trend, Velocity) inside a native `<details>` "More analytics (N charts)" (content not initialized while hidden or resized on open via ECharts `resize()`; `charts.js` listens to details toggle). Move Project health + Recent entries immediately after visible charts inside Details/table region.
- Same chart de-emphasis pattern for team tab: visible Effort/Utilization; remaining under "More analytics"; operational tables/queues before charts.

### 2.4 Decorative cleanup (design language)
- `app.css`: remove `background-image: var(--dt-app-glow)` on body (and unused `--dt-app-glow` definitions); remove `translateY`/accent glow hover on non-interactive `.kpi-card` (retain focus-within ring if interactive); remove primary-button hover accent glow; keep quiet borders/shadows.
- `_macros.html` `collapsible_card`: simplify disclosure summary text — replace repeated “Show details”/“Hide details” wording with count + rotating chevron/inline state, preserving accessible summary name (include section title/count) and native open state. Update tests expecting old strings.

### Tests (Workstream 2)
- *Unit:* `build_next_actions` priority ordering, role/permission filtering, max 5 cap, empty list, returned/draft/missing edge cases, hrefs unchanged.
- *Integration:* dashboard HTML in populated, empty, admin, manager, engineer views: one primary header action; Needs attention queue order/links/labels; no duplicate follow-up/overdue cards; primary vs "More period metrics"/"More analytics" grouping; empty-period single state with no chart containers/JSON; custom date visibility server render; team queues before charts; all existing chart IDs/JSON payloads present; Getting started links preserved.
- *Browser (desktop light/dark):* Today/queue layout, keyboard link order, empty state; custom period toggles date fields and submits preset cleanly; "More analytics" opens and charts render/resize without console errors; team HTMX filter refresh retains context; disclosure persistence; decorative hover check (no transform/glow on KPI cards); update affected visual baselines (desktop only).
- Update Playwright tests currently asserting old layout strings (`Show details`, `day-instrument-action`, old KPI count/order) intentionally.

---

## Workstream 3 — Project Dashboard picker, chart navigation & Projects list signals

**Files:** `app/templates/project_progress.html`, `app/templates/projects.html`, `app/services/project_report.py` or `app/services/progress.py`, `app/routes/projects.py`, `app/static/js/project-progress.js`, `app/static/css/app.css`.

### 3.1 Project picker (no project selected)
- Replace 3-column repetitive card grid with a scannable desktop table/list:
  - columns: Project (code + name link), Health badge, Status (plain dot/label or quiet badge), Current phase (omit cell text when none — no repeated "No active phase"), Latest approved progress %, Lead/owner (if available), Planned end, single quiet chevron/Open affordance.
  - Make project name/row the primary link (whole row keyboard-accessible via link, no 12 repeated primary buttons).
- Small backend helper batches for visible projects: latest progress snapshot approved/planned %, active project lead/owner names (existing ProjectAssignment data). Add optional `q` query filter to `/projects/progress` picker search across code/name; preserve all existing filters (`project_id`, dates, phase, health, status). Summary counts (e.g., `N Green · N Amber`) computed from the filtered project list.
- Keep form and filter parameter names; add a search input only if the helper/param is implemented and tested.

### 3.2 Selected project chart navigation
- Group existing charts under explicit section anchors `#effort-delivery`, `#test-quality`, `#automation-governance`; add sticky-within-content jump chips/tabs (plain anchor links or buttons, keyboard accessible) to jump to sections without hiding data unexpectedly.
- Promote headline charts: keep effort combo full width and 3–4 primary charts visible (effort combo, planned vs actual, pass/fail trend, automation savings); collapse secondary charts into per-section native `<details>` "Show N more charts" (or section toggle), initializing ECharts on first open and calling `resize()`; preserve every chart ID/JSON payload/accessible summary/View data table. Ensure hidden chart containers do not become zero-size stale canvases.
- Reduce repeated chrome: compact chart-header hierarchy; move "View data table" into the chart footer as a compact disclosure consistent across charts (keep native details for a11y); ensure `tabindex/role/region` wrapper from 1.7.
- Details tables wrappers from 1.8; preserve existing collapsible IDs (`project-*`).

### 3.3 Projects list table cleanup
- Add Progress and Lead columns using the same batch summary helper; keep code link and health/status badges semantic.
- Soften uniform status noise without removing semantics: for normal `Active` project status use a compact inline dot+text style while keeping filled/tonal badges for exceptions (on hold/archived, amber/red health); ensure color is not sole signal (text remains).
- Keep table sort headers/params and pagination contract.

### Tests (Workstream 3)
- *Unit:* batch summary helper (latest snapshot selection, missing snapshot fallback, lead selection, visibility/scope respected, no N+1 regression assertion if existing perf tests); `q` filter matching/trimming; progress percentage formatting.
- *Integration:* picker table columns, counts, row links, no "No active phase"/per-card button repetition, q filter results and empty state; project detail section anchors/jump links, headline vs collapsed charts still present in DOM with identical IDs/JSON; table wrappers; projects list new columns and summary data; permissions unchanged.
- *Browser (desktop light/dark):* picker search/filter + navigating by keyboard; detail jump chips scroll/focus target; expanding secondary charts initializes and renders (no JS errors, canvas non-zero); data tables open; projects table sort/filter still works; update desktop visual baselines.

---

## Workstream 4 — Daily Entry as a Time Ledger (design-spark #2 + visual #5)

**Files:** `app/templates/entry_form.html`, `app/templates/partials/entry_totals.html`, `app/static/js/entry-form.js`, `app/static/css/app.css`, `app/routes/entries.py` (only if helper not exposed to JS; no calculation changes).

### 4.1 Collapsed ledger rows
- Restyle collapsed `.work-row` summary (currently "New project work" nested card) as ledger line:
  - row index (mono), project code `.tag-primary`, activity title, work status label, right-aligned hours in JetBrains Mono tabular; explicit Blocker / Risk / Dependency markers with text (not color alone).
  - Keep explicit Edit/Close and remove buttons (not a whole-header button with nested controls); remove nested double-card border by flattening row surface inside Project work card (border-bottom divider instead of inner card).
  - `updateSummary()` in `entry-form.js`: build DOM nodes via `textContent` (safe, no innerHTML interpolation of user data), update on `input`/`change` as well as close; preserve one-expanded behavior, data-field names, serialization (`works_json`), htmx totals request, and server-error auto-expansion behavior.

### 4.2 Capacity ruler in totals rail
- `entry_totals.html`: keep authoritative server `<progress>`/numeric values; add capacity tick row with 0/half/available labels derived from `available_min` (borders for ticks, no gradient). Show `recorded / available h`, remaining, project/non-project/utilization lines, readiness state and actions. Reuse existing partial update so ticks refresh via htmx.
- Keep totals rail normal flow (no mobile/fixed footer work).

### 4.3 Visual hierarchy cleanup
- Unify section header icon colors (use `--dt-accent`/`text-primary` consistently; remove arbitrary blue/cyan/teal mix). Make `+ Add project work` a quiet `btn-outline-secondary`; keep Submit entry as the only primary action. Preserve labels, ids (`entry-form`, `work-list`, `totals-panel`, `add-work`), htmx triggers/targets.
- Confirm modal removal per 1.6.

### Tests (Workstream 4)
- *Unit:* if any serialization/helper logic is extracted, test payload/format; server totals unchanged tests already cover calculations.
- *Integration:* entry form markup/ids/data attributes preserved; ledger markers markup; totals partial tick labels derived from capacity; primary vs secondary button classes; existing submit/draft flows unaffected.
- *Browser (desktop):* adding/editing/collapsing work rows updates ledger summary live (project tag, title, status, hours, blocker/risk markers) on input/change; totals ruler updates after htmx recalc; server validation error expands row; saved-row remove uses confirm modal (1.6); keyboard tab/activate Edit/Close/remove; light/dark screenshots/baselines; update existing entry visual tests.

---

## Workstream 5 — Query Ribbon + removable filter chips, headers, and list calm

**Files:** `app/routes/common.py` (URL helper/template global), `app/templates/activity_search.html`, `app/templates/partials/activity_results.html`, `app/templates/projects.html`, `app/templates/raid.html`, `app/templates/dashboard.html`, `app/templates/entries.html`, `app/templates/project_progress.html`, `app/static/css/app.css`, `app/templates/_macros.html`, plus header cleanup across primary data pages.

### 5.1 Query ribbon + filter chips (Activity Search first, then Projects, RAID)
- Add small URL builder helper (e.g., `query_url(path, params, drop=None)`) and Jinja macro `filter_chips(path, params, labels)` rendering:
  - applied chips with real `<a>` remove URLs preserving all other query params; accessible name includes filter label + value (e.g., “Remove Project filter: Apollo”); Clear all normal link.
- Activity Search: keyword input + Search button remain visible; advanced filters into native `<details>` auto-open when any advanced filter is active; chips between form and results. Keep saved presets/export links.
- Projects: compact ribbon with search/status/health/archived chips and advanced details; preserve `q,status,health,archived,sort,page` params (chips drop only their key; changing filters resets page where existing form does).
- RAID: add ribbon/chips for existing filters and quick toggles (Assigned to me, Overdue, etc. only where params already exist); do not invent client-only filters. Preserve tab semantics.
- Reset/clear selected entry on Activity Search when filters change (form GET naturally omits `selected_entry`; ensure htmx results refresh clears inspector too).

### 5.2 Page header chrome
- Rule: screens that show a breadcrumb (rendered by `base.html`) drop the redundant `.text-eyebrow`; keep eyebrow only on surfaces without breadcrumbs (Dashboard, auth/hero). Apply to `entries.html`, `entry_form.html`, `project_progress.html`, `projects.html`, `raid.html`, `activity_search.html`, `capacity*`/admin pages as consistent; keep `<h1>` text/ids and primary action placement. Compact top margins so content starts ~40–60px higher; do not remove breadcrumb semantics or skip-link/landmark contracts.
- Update `docs/ui-design-language.md` page archetypes/decisions to match (section eyebrows only where intended, disclosure summary wording, chart palette).

### 5.3 List view calm
- `entries.html`: entry code already links; turn per-row “Open” buttons into quiet icon/text link (keep accessible label) so 20 rows don't repeat loud buttons; keep table columns/status badges and pagination.
- Ensure row links/quiet actions remain keyboard focusable and accessible names unique.

### Tests (Workstream 5)
- *Unit:* `query_url` helper preserves params/order/encoding, drops one key, handles repeated values/empty params, never produces external URLs.
- *Integration:* chips and remove URLs for Activity Search/Projects/RAID preserve all other params; `details` auto-open when advanced filters active; Clear all; headers no longer render both breadcrumb and eyebrow; entries row action accessible; existing filters/pagination/sort/export contracts pass.
- *Browser (desktop light/dark):* keyboard-only chip removal updates URL/results and restores focus; advanced details open state; Projects/RAID chips; entries row navigation; update affected desktop visual baselines and existing tests asserting header eyebrow/button text.

---

## Workstream 6 — Activity Search Evidence Workspace (design-spark #3)

**Files:** `app/routes/search.py`, `app/services/search.py` (only validation/lookup helper), `app/templates/activity_search.html`, `app/templates/partials/activity_results.html`, `app/static/css/app.css`, `app/static/js/app.js` (focus/selection only if needed).

### Implementation
- Parse optional `selected_entry` integer query param; validate against current `page.items` only (never query outside user's scope). Invalid/out-of-scope → treat as no selection (optionally preserve no error; do not leak existence).
- Desktop master/detail layout: left results list/table (Entry/date, Engineer, Status, Projects, Recorded, Inspect) and right sticky evidence inspector (existing entry details: header DE-code/date/engineer/status, capacity/allocation, project work breakdown, test metrics, failure follow-ups, "Open complete entry" link). Default empty inspector: “Select Inspect to review an entry without leaving your results.”
- Selection via ordinary GET link preserving all current filter/sort/page params + `selected_entry`; selected row `.is-selected` (`--dt-accent-subtle` background + inset accent bar) and `aria-current="true"` on Inspect link; Close removes only `selected_entry`; new filter submit omits `selected_entry`; inspector heading `tabindex="-1"` focuses after GET load if selected (small JS) without focus trap.
- Preserve CSV/export links, pagination, htmx filter behavior, saved presets, empty/error states. Do not build a drawer or alter auth/scope.
- Keep all existing fields/labels; no new DB columns.

### Tests
- *Unit:* selection lookup/validation (in-scope, not in page items/out-of-scope, non-numeric, negative).
- *Integration:* results render master rows; selected entry renders inspector with details for in-scope ID; out-of-scope id renders empty inspector and no data leakage; preserve filters/sort/page in links; Close URL; filter form omits selected_entry; CSV links unchanged.
- *Browser (desktop light/dark):* search → Inspect → inspector shows correct entry and URL param; select another preserves filters; Close returns no selection; filter change clears selection; keyboard flow/aria-current/focus; update desktop visual baselines.

---

## Workstream 7 — Interactive RAID Triage Matrix (design-spark #4)

**Files:** `app/routes/raid.py`, RAID filter/query service (`app/services/raid.py` or current filter dataclass), `app/templates/raid.html`, `app/static/css/app.css`.

### Implementation
- Extend RAID list filter parsing with optional `probability` and `impact` integers 1–5. Invalid values follow existing validation-error handling (or ignored consistently — choose the existing pattern and test); reset pagination to page 1 when either changes. Apply probability/impact filters **only** to the item table query, not the matrix scope, so matrix continues showing all open risks in current scope.
- Each non-empty matrix cell becomes a filter link setting `probability` & `impact` while preserving project/owner/overdue/open/archived/tab filters where meaningful; accessible name: “Filter to probability 5, impact 4: 3 critical risks.” Empty cells stay non-interactive. Cell target >= 2.75rem desktop, mono counts, existing severity tokens unchanged.
- Selected cell: `aria-current="true"` + accent focus outline (`--dt-focus`, offset -3px) not a new severity color. Active filter chip above table “Probability 5 × Impact 4 — Remove” (using `tag-primary` + accessible Remove name) clearing both params while preserving others.
- Keep existing caption/severity labels/top-risk list; no animated heat-map transitions.

### Tests
- *Unit:* probability/impact validation (missing, 0, 6, non-int, whitespace), pagination reset, matrix-scope invariance.
- *Integration:* matrix cells are links with correct href/aria-label/preserve filters; selected cell markup/aria-current; table rows filtered while matrix counts unchanged; chip remove URL; permission/scope unchanged; combined with existing filters.
- *Browser (desktop light/dark):* click cell → table filters + chip appears + selected style/focus visible; remove chip restores; keyboard Enter works; matrix count remains full scope; axe passes; desktop visual baseline.

---

## Test additions summary matrix

| Workstream | Unit | Integration | Browser/E2E |
|---|---|---|---|
| 1 review fixes | redirect/query builder, action helpers | route redirects, HTML markup, fallbacks, wrappers, headers | select-all/HTMX, disclosure reload, OS theme live, contrast checks, confirm modal, effort table keyboard, tables keyboard |
| 2 dashboard | next-actions ordering/permissions | populated/empty/team layouts, custom fields, chart IDs/payload preservation | Today+queue, empty state, disclosures, custom period toggle, chart resize on open, HTMX refresh, light/dark |
| 3 project dashboard/projects | batch summary, q search | picker table, sections/jump links, hidden charts in DOM, projects columns | picker keyboard search, jump chips, expand charts render/resize, table details, baselines |
| 4 entry ledger | extracted serialization if any | preserved ids/attrs, markers, totals ticks | live summary, htmx ruler update, error expand, modal removal, light/dark |
| 5 ribbon/chips/headers | query_url | chips/URLs/param preservation, headers | keyboard chip remove, advanced details, entries navigation, baselines |
| 6 search workspace | selection validation | in/out-of-scope inspector, URL preservation | select/close/filter keyboard flow, aria-current, baselines |
| 7 RAID matrix | filter validation | matrix links/table filtering/scope invariance | click/remove/keyboard/selected state, baselines |

**Test files to extend/add (indicative):**
- Unit: `tests/unit/test_dashboard_actions.py`, `tests/unit/test_raid_filters.py`, `tests/unit/test_query_urls.py`, `tests/unit/test_project_summary.py`, plus additions to existing unit tests.
- Integration: extend `tests/integration/test_feature_updates.py`, `test_ui_ux_polish.py`, `test_ui_account.py`, `test_project_dashboard_and_leaves.py`, `test_search_exports.py`, `test_projects_raid.py`, `test_pages.py`; add focused modules as needed.
- Browser: extend `tests/e2e/test_browser_ui_shell.py`, `test_browser_entries.py`, `test_browser_projects.py`, `test_browser_feature_updates.py`, `test_browser_ui_remediation.py`, `test_browser_account.py`, `test_browser_axe_light.py`, `test_browser_axe_dark.py`, `test_visual_regression.py`; update `tests/e2e/test_ui_coverage_gate.py` / `ui_coverage_manifest.json` only if new template contracts require it.
- Visual baselines: regenerate only after deliberate desktop (light/dark) changes are reviewed; do not add mobile baselines.

---

## Execution order & checkpoints

1. **Phase 0 — Baseline:** confirm clean `main @ cbe16d9`; run targeted baseline lint/unit sanity if desired. No code changes.
2. **Phase 1 — Workstream 1 review fixes** (1.1–1.9); run targeted backend + browser tests.
3. **Phase 2 — Workstream 2 dashboard restructure**; update affected dashboard tests and desktop visual baselines.
4. **Phase 3 — Workstream 4 entry ledger** (depends on 1.6); run entry browser tests.
5. **Phase 4 — Workstream 5 query ribbon/headers/list calm** (shared `query_url` helper).
6. **Phase 5 — Workstream 3 project dashboard picker/detail & projects list** (uses summary helper and section nav).
7. **Phase 6 — Workstream 7 RAID matrix** and **Workstream 6 Activity Search workspace**.
8. **Phase 7 — Docs + coverage alignment:** update `docs/ui-design-language.md`, `docs/ui-specification.md`, any affected guides; ensure `tools/check_no_ai.py`, UI coverage manifest/gate pass.
9. **Phase 8 — Full quality gate (final step):**
   - Run the complete suite exactly as defined by the repo:
     ```powershell
     .\scripts\test.ps1
     ```
     This runs ruff format check, ruff lint, mypy, bandit, `tools/check_no_ai.py`, random demo seed reset, full backend pytest in parallel with `--cov=app --cov-fail-under=100`, all 14 Playwright browser modules (including visual regression and axe light/dark), then the UI coverage gate.
   - Fix every failure or coverage gap (add real tests for uncovered branches; never weaken assertions, skip tests, or lower thresholds). Re-run affected tests, then rerun the full gate.
   - **Definition of done:** full `scripts/test.ps1` completes with “All quality checks passed.”; **100% backend tests passed**, **100% coverage**, all browser/visual/axe/UI coverage-gate tests passed; no uncommitted debug artifacts; desktop light/dark checked; no mobile-only changes introduced.

---

## Risks & mitigations

- **Chart lifecycle when disclosures are collapsed:** hidden ECharts containers initialize at zero size; mitigate with lazy init/resize on `details` toggle and browser assertions on canvas dimensions/no console errors.
- **HTMX & template id churn:** enforce preservation of existing `id`, `data-*`, `hx-*`, form names; integration tests assert contracts before/after each phase.
- **Test suite coupling:** many tests assert exact copy/order (“Show details”, KPI cards, chart labels). Update intentionally with UI copy changes; never delete coverage assertions without replacement.
- **Small backend additions:** keep helpers pure/read-only; validate all user query inputs; use existing permissions/scope conditions; add unit + integration coverage for each branch (important for 100% coverage gate).
- **Mobile regression scope:** template restructures may alter DOM text used by existing responsive tests; keep existing markup semantics/ids where practical and fix only failing expectations without adding mobile features.
- **Visual baselines:** update only deliberately changed desktop screenshots after verifying light/dark; keep baseline diffs reviewable.

# Daily Tracker UI Design Language

This document is the reference for the Pfizer-derived visual language used across the
server-rendered Daily Tracker interface. It records the decisions behind the design
system and the intended structure of the main page archetypes.

## Principles

1. **Calm, editorial hierarchy.** A small eyebrow, a clear page title, one short
   description, then the task. Data pages stay compact; the auth/hero surfaces carry
   the large editorial scale.
2. **Blue as a wayfinding system.** Pfizer blue marks navigation, primary actions and
   focus. Cyan is an accent; it is not used for body text.
3. **One obvious next action.** Every page has a primary action aligned with the
   user's role and current state.
4. **Dense but readable.** Tables and forms are compact, with consistent row rhythm,
   tabular numerals and clear section boundaries.
5. **Accessible by construction.** Text and controls meet WCAG 2.2 AA in both themes;
   status never relies on color alone.

## Decisions

| Area | Decision |
| --- | --- |
| Type | Keep locally bundled **Inter** for UI/body and **JetBrains Mono** for metrics. No licensed Pfizer fonts are bundled. |
| Scale | Large editorial headings only on auth/hero surfaces. Data pages use a compact `clamp()` heading scale. |
| Brand | Brand mark `#0000C9` (light) / `#2E29FF` (dark) with white text. |
| Primary CTA | `#2E29FF` fill, `#00009D` hover, white text, `8px` radius (`--dt-radius-md`), `1px` border. |
| Secondary CTA | `1px` control border (`--dt-border-control`), neutral or accent-subtle fill, `8px` radius. |
| Table actions | Quiet outline controls with `1px` borders and clear hover states; avoid stacked loud primary buttons inside rows. |
| Surfaces | Solid opaque surfaces (`--dt-bg-header`, `--dt-bg-sidebar`, `--dt-bg-card`); glassmorphism (`backdrop-filter`) is intentionally avoided for crisp legibility across desktop and mobile overlays. |
| Cyan | `#006EB2` for cyan text; `#0095FF` only for graphics and fills. |
| Dark mode | Deep navy surfaces; `#9CC0FF` text/border on dark outline-primary buttons for contrast; white on primary fills; distinct muted fill on disabled inputs/selects. |

## Tokens

### Light

| Token | Value |
| --- | --- |
| `--dt-bg-app` | `#F5F5F9` |
| `--dt-bg-card` | `#FFFFFF` |
| `--dt-bg-muted` | `#F2F9FC` |
| `--dt-text-primary` | `#0A0A0A` |
| `--dt-text-secondary` | `#525252` |
| `--dt-text-tertiary` | `#666666` |
| `--dt-border-default` | `#E0E0E0` |
| `--dt-border-strong` | `#C9C9C9` |
| `--dt-border-control` | `#8A8A8A` |
| `--dt-accent` | `#2E29FF` |
| `--dt-accent-hover` | `#00009D` |
| `--dt-accent-subtle` | `#E8F2FF` |
| `--dt-primary-fill` | `#2E29FF` |
| `--dt-on-primary` | `#FFFFFF` |
| `--dt-brand` | `#0000C9` |
| `--dt-text-link` | `#0000C9` |
| `--dt-green-text` | `#146b4e` |
| `--dt-amber-text` | `#8a5207` |
| `--dt-red-text` | `#a62d3d` |

### Dark

| Token | Value |
| --- | --- |
| `--dt-bg-app` | `#11131B` |
| `--dt-bg-card` | `#181B26` |
| `--dt-bg-muted` | `#202433` |
| `--dt-bg-disabled` | `#141722` |
| `--dt-bg-subcard` | `#141722` |
| `--dt-text-primary` | `#FFFFFF` |
| `--dt-text-secondary` | `#CFDFFF` |
| `--dt-text-tertiary` | `#8F9BB3` |
| `--dt-border-default` | `#2B3044` |
| `--dt-border-strong` | `#3E4663` |
| `--dt-border-control` | `#6876A8` |
| `--dt-accent` | `#6397FF` |
| `--dt-accent-hover` | `#9CC0FF` |
| `--dt-accent-subtle` | `#1E2847` |
| `--dt-primary-fill` | `#2E29FF` |
| `--dt-on-primary` | `#FFFFFF` |
| `--dt-brand` | `#2E29FF` |
| `--dt-text-link` | `#9CC0FF` |
| `--dt-green-text` | `#7fe0b6` |
| `--dt-amber-text` | `#f0c878` |
| `--dt-red-text` | `#f5a0ab` |

## Components

- **Header:** solid white/navy (`60px`), soft elevation, brand mark, environment pill, 2-way Light/Dark theme toggle, notification bell with header-color knockout badge ring. Theme toggle keeps its id, labels and `aria-pressed` contract.
- **Sidebar:** four labelled groups (**Daily work**, **Projects**, **Risks and Actions**, and role-aware **Planning & Reports** / **Reports & Admin**); active item avoids `/admin` vs `/admin/project-requests` prefix collisions; mobile offcanvas drawer capped at `min(300px, 85vw)`. Entry reminders show as a compact badge on **Daily entries**.
- **Main container:** capped at `max-width: 1440px` so forms and controls do not over-stretch on `1920×1080` displays.
- **Page header:** `.text-eyebrow` + page title + one-sentence description; single primary action on the right. Pages with breadcrumbs rely on the breadcrumb + title and omit the eyebrow.
- **Cards:** `12px` radius (`--dt-radius-lg`), `1px` `--dt-border-default` borders, whisper-quiet elevation (`--dt-shadow-sm`), flat KPI cards without curved side-stripes, and overflow guards on mobile disclosure cards (`.dashboard-disclosure`).
- **Buttons:** unified `8px` radius (`--dt-radius-md`), `1px` borders, `inline-flex` alignment, and `0.45rem` icon-to-text gap. Consequential `data-confirm` actions use the styled Bootstrap `#dt-confirm-modal` (never native `window.confirm`).
- **Tabs & Pagination:** underline `nav-tabs` across views (including `/notifications`, `/roles/request`, and `/admin/users`); `Previous` and `Next` controls include `bi-chevron-left` / `bi-chevron-right` icons.
- **Links & Typography:** table and list links use crisp primary ink with hover underline; **JetBrains Mono** is reserved for immutable IDs (`DE-000001`, `WT-000001`), codes, and aligned numeric values. Inter preload URL matches `@font-face` without query mismatch.
- **Tags:** `.tag-primary` for informational labels (project codes, categories,
  permission names); status badges remain semantic green/amber/red/blue. Inline health-reason labels on `/projects/progress` use `.health-reason-red`, `.health-reason-amber`, and `.health-reason-green` bound to `--dt-{red,amber,green}-text` so the `(i) Why <Status>:` / `<Status>:` icon and label match the badge color in both themes.
- **Forms:** white/navy inputs, 1.5px borders, blue focus ring, helper text below the
  control, inline errors adjacent to the field. Blocking summaries appear after
  interaction or an attempted submit.
- **Charts:** twelve-colour categorical palette; semantic health colours are separate.

### Chart palette

- Light: `#0000C9`, `#006EB2`, `#187D5A`, `#A96508`, `#6B4FBB`, `#9C3D7A`, `#005E5E`, `#B23A48`, `#3F6C9E`, `#7A5A2E`, `#4E7D3A`, `#7B4B94`
- Dark: `#6397FF`, `#68D1FF`, `#58C99A`, `#E7B45A`, `#B9A6FF`, `#F39AC7`, `#5ED6C8`, `#F07888`, `#A8C7FF`, `#D7C48C`, `#9FD17A`, `#D2A8F0`

Chart tooltip status pills use the same semantic `tone-green` / `tone-amber` / `tone-red`
foreground/background pairs as status badges (never white text on solid health fills).

## Page archetypes

### Dashboard

```
[eyebrow] Workspace overview
[title] Dashboard                              [single primary action]
[date]
[compact attention panel when missing/draft entries exist]
[day sheet: date stub (day number, month, weekday; 3px accent top inset)
  | main day area: My day, period range, status badge, recorded/available hours,
    utilization, allocation meter + legend, summary, projects today
  | Needs attention column: count, queue rows with hover/focus accent, footer links]
[Getting started card when checklist incomplete: purpose sentence + steps]
[section] My work and project overview         [period; date fields only for Custom range]
  [compact analytics period toolbar; irrelevant date inputs disabled]
  [empty note with start-entry action OR 3 primary metrics (no colored top rules) + "More period metrics"]
  [two primary charts asymmetrical at xl: effort 7/12, utilization 5/12 + "More analytics" disclosure]
  [Details: visible project health, recent entries]
[Team & Portfolio tab when allowed]
  [summary] [Needs attention queue, always rendered with empty message]
  [Operational queues: Pending reviews, At-risk projects, Active blockers, Capacity exceptions]
  [Trends and diagnostics: effort/utilization + "More analytics" disclosure]
  [Details: Team daily entries, overdue actions, recent project-health changes]
```

Decorative body glows and hover lift/glow on non-interactive cards are intentionally
avoided. Disclosure summaries use a count and chevron (with a visually hidden "Toggle
details" label) rather than repeating "Show/Hide details".

### Sign-in, Register & Forgot Password

All three unauthenticated entry pages (`/login`, `/register`, `/forgot-password`) share the centered **Focused Access** card (`max-width: 460px`, `.auth-shell.auth-shell-login`) beneath the standard header with no split hero or backdrop:

```
[standard header: brand, env pill, theme toggle]
[centered Focused Access card, max-width 460px, no hero/backdrop]
  [eyebrow] Workspace access
  [title] Sign in / Register / Forgot password
  [one-line helper]
  [notice / error summary]
  [form fields]
  [primary submit button]
  [footer border] cross-link (Register / Back to sign in)
```

### Entry form

```
[eyebrow] Daily work
[title] New/Edit daily entry                   [copy previous]
[Day card: date, status, role, capacity]
[Project work card]
  [ledger summary row with project tag, title, status, markers, mono hours] or [active editor]
  [summary/description] [blocker/risk/dependency toggles]
  [optional: detailed breakdown] [optional: test metrics]
[Non-project time and notes]
[sticky Calculated totals + capacity ruler ticks]
  [neutral readiness until interaction]
  [submit] [save draft] [cancel]
```

Ledger summaries update visually on edit. A separate visually hidden status region announces
only structural add/remove events so screen readers are not interrupted while typing.

### Activity search

```
[query ribbon + removable filter chips]
[results table (sortable, paginated) | sticky evidence inspector for selected_entry]
  [selected row highlighted; Inspect / Close links]
  [inspector: summary metrics, project work, test metrics tables, follow-ups]
```

### Project requests

```
[eyebrow] Portfolio
[title] Project requests                       [back]
[New request card]
  [code] [name]
  [start] [planned end]
  [More details (optional)] -> description, reason
  [submit]
[My requests card: table or empty state]
```

### Projects portfolio (`/projects`)

```
[title] Projects                               [Project progress] [Request/Onboard project]
[subtitle] Track health, delivery progress, and target milestones across your scope.
[4-column hairline metric rail: top-aligned baseline labels]
  PROJECTS | HEALTH DISTRIBUTION (stacked bar + clickable filter dots) | AVG. PROGRESS | WATCHLIST
[unified portfolio sheet card]
  [toolbar: search input, inline-labeled STATUS & HEALTH selects, archive pill, Filter / Clear]
  [active filter chips bar when filtered]
  [table: monospace CODE badge, bold NAME link, dot STATUS, borderless HEALTH pill,
          health-matched PROGRESS bar + %, LEAD initials avatar, START / END dates, hover chevron]
  [pagination footer]
```

### Project onboarding & edit studio (`/projects/onboard`, `/projects/{id}/edit`)

```
[title] Project onboarding / Edit project {CODE}
[2-column studio layout (single column below xl)]
  [left unified editorial sheet (.rf-sheet / .ob-sheet)]
    01 Project identity (code, name, description)
    02 Schedule & ownership (status, priority, automation lead, start/end dates)
    03 Blueprint template (interactive 3-card picker synced with #f-template; onboarding only)
    04 Baselines & test targets (collapsible optional disclosure)
    [footer: ghost Cancel | primary Onboard project / Save changes]
  [right sticky live preview instrument (.ob-preview)]
    [live status pill, monospace code badge, priority tag, title]
    [schedule range + computed duration, lead avatar]
    [scaffolded blueprint: numbered phase timeline + auto-dated milestones]
```

### Leave Tracker (`/leaves`) & Team Leave Calendar (`/leaves/team`)

- **`/leaves`**: 3-column hairline metric rail (`.lv2-metric-rail`), interactive 6-week timeline with single-row leave track, AM/PM half-day split bars, click-to-pick date ranges, quick presets (`Today`, `Tomorrow`, `Next Mon`) with live working-days counter, and unified leaves/holidays sheet.
- **`/leaves/team`**: 3-card KPI strip, unified card shell with segmented `Week | Month` toggle (defaults to `Week`), initials avatars (`.ltc-avatar`), Today pill, distinct Blue/Violet/Amber/Emerald leave palette, and integrated footer legend.

### RAID

```
[eyebrow] Governance
[title] Risks, blockers, dependencies and actions   [new item]
[tabs] Risks | Blockers | Dependencies | Action items
[filters: project, status, assigned, overdue, closed, archived]
[query ribbon chips: project/status/mine/overdue/closed/archived + matrix cell pair]
[Cartesian Risk exposure matrix]
  [5×5 heatmap: ↑ PROBABILITY (y) / IMPACT → (x), Critical top-right,
   borderless empty tiles, elevated occupied tiles with P × I corner score]
  [total open risks, 4-band KPI strip (Low → Critical), unpaginated highest-scoring risks]
  [matrix counts share every non-cell filter; cell pair is atomic and removable]
[item table or empty state]
```

The new/edit risk form (`/raid/new?kind=risks`) uses the unified editorial sheet (`01`–`04`, `.rf-sheet`) paired with a sticky severity-tinted **Exposure score** sidebar (`.rf-instrument`) featuring a clickable 5×5 mini matrix, 4-segment active meter, and dynamic required-field markers (`Owner *`, `Target date *`).

### Admin settings

```
[eyebrow] Administration
[title] Application settings
[card] Capacity and time
[card] Productive time
[card] Project health
[card] Risk and reporting
[save settings]
```

## States

- **Empty:** compact, explains why and offers one relevant action.
- **Loading:** inline spinner or skeleton where the content is asynchronous.
- **Error:** summary near the top for screen-reader focus, field messages adjacent
  to the field; no duplicate full message in both places.
- **Permission denied:** clear page, no partial data leakage, one route back.
- **Success:** flash messages use the semantic success tone and dismiss manually or
  automatically after six seconds; warnings and errors remain until dismissed.

## Verification

- `scripts/test.ps1` for formatting, linting, typing, backend coverage, browser tests,
  visual regression and the 9-axis UI coverage gate.
- Axe sweep in light and dark across the key routes, project tabs, admin area and
  representative error/validation states.
- Visual baselines are local and git-ignored; regenerate only after a deliberate visual
  change.

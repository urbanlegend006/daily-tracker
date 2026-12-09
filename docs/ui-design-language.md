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
| Primary CTA | `#2E29FF` fill, `#00009D` hover, white text, pill radius, 2px border. |
| Secondary CTA | Black 2px border, blue text, blue fill + white text on hover. Reserved for auth/header flows. |
| Table actions | Light pill outline buttons; no heavy black borders inside dense tables. |
| Cyan | `#006EB2` for cyan text; `#0095FF` only for graphics and fills. |
| Dark mode | Deep navy surfaces; `#6397FF`/`#9CC0FF` for links and icons; white on primary fills. |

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

### Dark

| Token | Value |
| --- | --- |
| `--dt-bg-app` | `#000024` |
| `--dt-bg-card` | `#00003A` |
| `--dt-bg-muted` | `#000067` |
| `--dt-bg-disabled` | `#0B1038` |
| `--dt-bg-subcard` | `#0C1238` |
| `--dt-text-primary` | `#FFFFFF` |
| `--dt-text-secondary` | `#CFDFFF` |
| `--dt-text-tertiary` | `#9CC0FF` |
| `--dt-border-default` | `#293570` |
| `--dt-border-strong` | `#4654A3` |
| `--dt-border-control` | `#6F7FBF` |
| `--dt-accent` | `#6397FF` |
| `--dt-accent-hover` | `#9CC0FF` |
| `--dt-accent-subtle` | `#000067` |
| `--dt-primary-fill` | `#2E29FF` |
| `--dt-on-primary` | `#FFFFFF` |
| `--dt-brand` | `#2E29FF` |
| `--dt-text-link` | `#9CC0FF` |

## Components

- **Header:** white/navy, soft elevation, brand mark, environment pill, theme toggle,
  notification bell. Theme toggle keeps its id, labels and `aria-pressed` contract.
- **Sidebar:** four labelled groups; active item is a full pill using accent-subtle
  with blue text and a primary icon tile.
- **Page header:** `.text-eyebrow` + page title + one-sentence description; primary
  action on the right.
- **Cards:** 16px radius, `--dt-border-strong` borders (`#C9C9C9` light / `#4654A3` dark), soft 32px elevation, and overflow clipping on table cards (`.card:has(> .table-responsive)`) so table corners stay inside card borders.
- **Buttons:** pill primary/secondary with `inline-flex` alignment and `0.45rem` icon-to-text gap; outline action pills use semantic subtle fills in Light mode (`--dt-accent-subtle`, `--dt-amber-bg`, `--dt-red-bg`, `--dt-green-bg`, `--dt-gray-bg`) for contrast. Focus rings use the high-contrast `--dt-focus` outline across `.btn` and form controls.
- **Pagination:** `Previous` and `Next` controls include `bi-chevron-left` / `bi-chevron-right` icons across all webtables.
- **Tags:** `.tag-primary` for informational labels (project codes, categories,
  permission names); status badges remain semantic green/amber/red/blue.
- **Forms:** white/navy inputs, 1.5px borders, blue focus ring, helper text below the
  control, inline errors adjacent to the field. Blocking summaries appear after
  interaction or an attempted submit.
- **Charts:** six-colour categorical palette; semantic health colours are separate.

### Chart palette

- Light: `#0000C9`, `#2E29FF`, `#3578FF`, `#0095FF`, `#68D1FF`, `#006EB2`
- Dark: `#6397FF`, `#35B6FF`, `#9CC0FF`, `#68D1FF`, `#3578FF`, `#E8F2FF`

## Page archetypes

### Dashboard

```
[eyebrow] Workspace overview
[title] Dashboard                              [primary action]
[date]
[attention panel: missing entries]             [review]
[section] My day
  [entry status] [recorded] [available] [utilization]
[section] My work and project overview         [period and dates]
  [compact analytics period toolbar]
  [empty note OR KPI grid]
  [charts: effort, utilization, allocation, tests, progress, velocity]
  [visible project health table]
[team dashboard when the role allows it]
```

### Entry form

```
[eyebrow] Daily work
[title] New/Edit daily entry                   [copy previous]
[Day card: date, status, role, capacity]
[Project work card]
  [collapsed summary row] or [active editor]
  [summary/description] [blocker/risk/dependency toggles]
  [optional: detailed breakdown] [optional: test metrics]
[Non-project time and notes]
[sticky Calculated totals]
  [neutral readiness until interaction]
  [submit] [save draft] [cancel]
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

### RAID

```
[eyebrow] Governance
[title] Risks, blockers, dependencies and actions   [new item]
[tabs] Risks | Blockers | Dependencies | Action items
[filters: project, status, assigned, overdue, closed, archived]
[matrix card]
  [probability x impact matrix] [open-risk total, band explanation, top risks]
[item table or empty state]
```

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

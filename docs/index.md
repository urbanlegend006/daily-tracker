# Design Documentation Index

Maps the planning artifacts required by spec §43 to documents.

| # | Artifact | Location |
|---|---|---|
| 1 | Executive solution summary | [requirements-analysis.md §1](./requirements-analysis.md#1-executive-solution-summary) |
| 2 | Technology decision and justification | [requirements-analysis.md §2](./requirements-analysis.md#2-technology-decision-and-justification) |
| 3 | Assumptions | [assumptions.md](./assumptions.md) |
| 4 | Scope and out-of-scope | [requirements-analysis.md §4](./requirements-analysis.md#4-scope) |
| 5 | User roles | [requirements-analysis.md §5](./requirements-analysis.md#5-actors), [permissions.md](./permissions.md) |
| 6 | Permission matrix | [permissions.md §2](./permissions.md#2-permission-catalog-and-default-matrix) |
| 7 | End-to-end workflows | [workflows.md](./workflows.md) |
| 8 | Functional requirements | [requirements-analysis.md §6](./requirements-analysis.md#6-functional-requirements-traceable-ids) |
| 9 | Non-functional requirements | [requirements-analysis.md §7](./requirements-analysis.md#7-non-functional-requirements) |
| 10 | Domain entities | [database-schema.md](./database-schema.md) |
| 11 | Entity relationships | [database-schema.md §2](./database-schema.md#2-entity-relationship-diagram) |
| 12 | Operational database schema (including audit tables) | [database-schema.md](./database-schema.md) |
| 13 | Constraints and indexes | [database-schema.md §10](./database-schema.md#10-index-summary-common-searches) |
| 14 | Business rules | [business-rules.md](./business-rules.md) |
| 15 | Capacity formulas | [business-rules.md §3](./business-rules.md#3-capacity-and-hours-spec-20) |
| 16 | Test-metric formulas | [kpi-definitions.md §1](./kpi-definitions.md#1-test-metric-kpis-per-metric-group-or-summed-across-any-filter) |
| 17 | Project-progress method | [business-rules.md §5](./business-rules.md#5-project-progress-method-spec-18) |
| 18 | Project-health rules | [business-rules.md §6](./business-rules.md#6-project-health-rules-spec-19-rule-health-v1) |
| 19 | Risk-scoring method | [business-rules.md §7](./business-rules.md#7-risk-scoring-spec-26) |
| 20 | KPI dictionary | [kpi-definitions.md](./kpi-definitions.md) |
| 21 | Route and API design | [api-overview.md](./api-overview.md) |
| 22 | UI sitemap | [ui-specification.md §1](./ui-specification.md#1-sitemap) |
| 23 | Page-by-page specification | [ui-specification.md §2–9](./ui-specification.md) |
| 24 | Daily-entry form specification | [ui-specification.md §4](./ui-specification.md#4-daily-entry-form-entriesnew-entriesidedit), [user-guide.md](./user-guide.md) |
| 25 | Project-onboarding form specification | [ui-specification.md §5](./ui-specification.md#5-project-onboarding-projectsonboard-projectsidedit) |
| 26 | Search design | [ui-specification.md §6](./ui-specification.md#6-activity-search-searchactivity) |
| 27 | Dashboard design | [ui-specification.md §8](./ui-specification.md#8-dashboards-) |
| 28 | Validation and error-handling strategy | [architecture.md §9](./architecture.md#9-validation-and-error-handling-strategy), [api-overview.md](./api-overview.md#error-structure) |
| 29 | Security strategy | [security.md](./security.md) |
| 30 | Accessibility strategy | [test-strategy.md §4](./test-strategy.md#4-accessibility-strategy) |
| 31 | Automated test strategy | [test-strategy.md](./test-strategy.md) |
| 32 | Implementation phases and dependency order | [requirements-analysis.md §10](./requirements-analysis.md#10-implementation-phases-and-dependency-order) |
| 33 | Major risks and mitigations | [requirements-analysis.md §9](./requirements-analysis.md#9-risks-and-mitigations), [security.md §1](./security.md#1-threat-model-summary) |
| 34 | Acceptance-criteria matrix | [acceptance-criteria.md](./acceptance-criteria.md) |
| 35 | Blocking questions | [requirements-analysis.md §11](./requirements-analysis.md#11-blocking-questions) — none |

Also: [architecture.md](./architecture.md) (high-level diagram, layers, repository structure, deployment notes).

Guides and references: [quickstart.md](../quickstart.md), [user-guide.md](./user-guide.md),
[admin-guide.md](./admin-guide.md), [csv-data-dictionary.md](./csv-data-dictionary.md),
[open-source-dependencies.md](./open-source-dependencies.md), [future-roadmap.md](./future-roadmap.md),
root [README.md](../README.md), [LICENSE](../LICENSE) and [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

Operational instructions: [operations.md](./operations.md). Production service installation:
[production-deployment.md](./production-deployment.md).

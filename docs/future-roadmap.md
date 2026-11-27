# Future Roadmap

Candidate enhancements, all deterministic and rule-based. None involves artificial intelligence, machine learning,
language models, embeddings or semantic search; that prohibition is permanent (spec §2).

| Area | Enhancement | Notes |
|---|---|---|
| Deployment | PostgreSQL for centralised multi-team use | Path in [architecture.md §8](./architecture.md#8-postgresql-migration-path); portable types already used. |
| Deployment | Multiple Uvicorn workers | Possible only after the PostgreSQL move. |
| Operations | Built-in scheduled backup and nightly health reassessment | Currently scheduled with Windows Task Scheduler and on-demand recalculation. |
| Identity | Azure AD (Microsoft Entra ID) single sign-on | Replaces the interim email/password sign-in in `app/auth`; production also moves to SQL Server. |
| API | Locally vendored OpenAPI viewer | Requires approving vendored Swagger UI assets. |
| Reporting | Saved search filters and scheduled CSV exports | Same parameterised queries. |
| Reporting | Configurable working-day calendar with public holidays | Improves missing-entry detection. |
| Integrations | Ordinary (non-AI) Jira or Azure DevOps defect-count import | Explicitly out of scope for the MVP. |

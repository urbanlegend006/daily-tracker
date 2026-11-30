# Future Roadmap

Candidate enhancements, all deterministic and rule-based. None involves artificial intelligence, machine learning,
language models, embeddings or semantic search; that prohibition is permanent (spec §2).

| Area | Enhancement | Notes |
|---|---|---|
| Deployment | Client-server database (e.g. PostgreSQL) | SQLite is used initially; evaluate a client-server database if concurrency grows. |
| Deployment | Multiple Uvicorn workers | Validate database concurrency, audit-write reliability, and deployment behavior before increasing worker count. |
| Operations | Built-in scheduled backup and nightly health reassessment | Currently scheduled with Windows Task Scheduler and on-demand recalculation. |
| Identity | Azure AD (Microsoft Entra ID) single sign-on | Replaces the interim email/password sign-in in `app/auth` if organizational identity becomes available. |
| API | Locally vendored OpenAPI viewer | Requires approving vendored Swagger UI assets. |
| Reporting | Saved search filters and scheduled CSV exports | Same parameterized queries. |
| Reporting | External holiday calendar synchronization | The shared admin-maintained work calendar is implemented; integrations would require a supported source and policy review. |
| Integrations | Ordinary (non-AI) Jira or Azure DevOps defect-count import | Explicitly out of scope for the MVP. |

# MASTER DEVELOPMENT PROMPT FOR GITHUB COPILOT

## Team Daily Activity, Capacity, Project Progress, Health, Risk, and KPI Tracking Application

Act as a principal software architect, senior Python developer, frontend developer, database architect, UX designer, security reviewer, QA architect, and technical writer.

Plan, design, implement, test, debug, and document a complete, locally runnable application for tracking daily engineering activities, resource capacity, test execution, project progress, project health, risks, blockers, dependencies, and action items.

This must be a working database\-backed application, not a visual prototype.

---

# 1\. Development Context

GitHub Copilot is authorized to assist with:

- Requirement analysis.
- Architecture design.
- Database design.
- Code generation.
- Code review.
- Test generation.
- Test execution.
- Debugging.
- Documentation.
- Security review.
- Accessibility review.
- Dependency and license review.

GitHub Copilot is a development\-time assistant only.

GitHub Copilot, GitHub Models, or any other AI service must not be integrated into the completed application.

Do not begin by generating the entire codebase. First complete the planning and design phases described in this prompt. After the design is internally consistent, proceed through the implementation phases in order.

When working autonomously, make reasonable and documented assumptions for non\-blocking ambiguities. Ask questions only when an answer would materially affect data integrity, security, architecture, or an essential workflow.

---

# 2\. Absolute Prohibition on AI, LLM, and Machine\-Learning Features

The completed application must not use artificial intelligence, generative AI, large language models, machine learning, embeddings, vector search, semantic search, natural\-language processing models, or AI agents in any capacity.

This prohibition applies to:

- Frontend functionality.
- Backend functionality.
- Database processing.
- Search.
- Reports.
- Dashboards.
- Calculations.
- Project\-health assessment.
- Risk assessment.
- Recommendations.
- Status summaries.
- Activity classification.
- Data extraction.
- Validation.
- Background jobs.
- Administrative tools.
- Optional features.
- Disabled features.
- Future\-facing placeholders.

Do not use or integrate:

- OpenAI.
- Azure OpenAI.
- Anthropic Claude.
- Google Gemini.
- GitHub Models.
- Microsoft Copilot APIs.
- Hugging Face inference services or model libraries.
- Local language models.
- Machine\-learning models.
- Generative\-AI models.
- AI agents.
- Agent orchestration frameworks.
- Embedding models.
- Vector databases.
- Retrieval\-augmented generation.
- Semantic search.
- Natural\-language\-to\-SQL.
- AI\-generated summaries.
- AI\-generated recommendations.
- AI\-based classification.
- AI\-based risk prediction.
- AI\-based project\-health prediction.

Do not add dependencies whose primary purpose is AI, machine learning, LLM integration, agent orchestration, embeddings, or vector search.

Prohibited runtime dependencies include, but are not limited to:

- openai
- anthropic
- google\-generativeai
- transformers
- torch
- tensorflow
- scikit\-learn
- langchain
- llama\-index
- semantic\-kernel
- chromadb
- faiss
- sentence\-transformers

Do not create unused AI integration classes, API endpoints, environment variables, database columns, feature flags, configuration sections, or UI controls.

The application must not require:

- An AI API key.
- An LLM API key.
- A model download.
- A model server.
- An embedding index.
- A vector database.
- An AI subscription.
- Internet connectivity for application processing.

All processing must use deterministic Python code, JavaScript code, SQL queries, database constraints, documented formulas, configurable thresholds, and rule\-based logic.

Given the same records and configuration, the application must always produce the same result.

---

# 3\. Product Objective

Build an internal engineering activity and project\-health tracking accelerator.

The application must enable teams to record and report:

1. Daily activities completed by engineers.
2. Hours spent on each activity and project.
3. Available capacity and capacity utilization.
4. Work completed and work pending.
5. Test planning, design, automation, and execution metrics.
6. Test pass, failure, blocked, skipped, and not\-run counts.
7. Failed\-test reviews and follow\-up actions.
8. Project onboarding details.
9. Project progress from onboarding to the current date.
10. Project milestones and deliverables.
11. Project health.
12. Risks, blockers, dependencies, and action items.
13. Planned versus actual progress.
14. Effort consumption.
15. Historical trends and KPI dashboards.
16. Search by engineer, date, team, project, status, and other structured criteria.
17. CSV exports for offline reporting and analysis.
18. Audit history for important changes.

The application should help answer:

- What did each engineer work on today?
- Which projects did the engineer support?
- How many hours were spent on each project?
- Was the engineer under capacity, fully utilized, or over capacity?
- How many tests were designed, automated, executed, passed, or failed?
- Which failed tests are awaiting review?
- What work remains pending?
- How has a project progressed since onboarding?
- Is the project on track, at risk, or off track?
- Which milestones or actions are overdue?
- What risks or blockers need management attention?
- Which projects have high test\-failure rates?
- Which engineers have missing daily entries?
- What changes occurred in project progress or health?

Important reportable information must be captured through structured fields. Do not store critical KPI values only in free\-text descriptions.

---

# 4\. Selected Technology Architecture

Build a browser\-based web application with a Python backend.

Do not build a desktop GUI with Tkinter, CustomTkinter, PyQt, PySide, Kivy, wxPython, or another desktop UI framework.

Do not use Streamlit.

Do not use React, Angular, Vue, Node.js, or a separate JavaScript frontend build pipeline unless a documented technical blocker makes it impossible to satisfy a requirement with the selected stack.

Use the following stack:

## Backend

- Python 3.12 or newer.
- FastAPI.
- Uvicorn.
- Pydantic.
- SQLAlchemy 2.x.
- Alembic.
- SQLite.

## Frontend

- Jinja2 server\-rendered HTML templates.
- HTML5.
- CSS3.
- HTMX for dynamic server interactions and partial\-page updates.
- Alpine.js only when small amounts of local UI state are necessary.
- Bootstrap 5.
- Bootstrap Icons.
- Apache ECharts for KPI visualizations.

## Testing and quality

- Pytest.
- Pytest coverage.
- FastAPI TestClient or HTTPX.
- Playwright for critical browser tests.
- Ruff for formatting and linting.
- mypy for static type checking.
- SQLite temporary databases for automated integration tests.

All browser assets must be packaged locally. Do not depend on public CDNs at runtime.

The application must run locally at an address such as:

[http://127.0.0.1:8000](http://127.0.0.1:8000)

The SQLite database must be named:

data.db

Separate the presentation, routing, validation, service, calculation, data\-access, and persistence concerns.

Keep the data\-access design portable enough that SQLite can later be replaced by PostgreSQL without redesigning the entire application.

---

# 5\. Free and Open\-Source Requirements

Use only free and open\-source runtime tools and libraries.

Before adding any dependency:

1. Confirm that it is free and open source.
2. Confirm that required functionality is available without a paid edition.
3. Record its name, pinned version, purpose, source, and license.
4. Confirm that it is not an AI or machine\-learning dependency.
5. Avoid adding it when the requirement can be implemented reliably with the existing stack.

Prefer permissive licenses such as:

- MIT.
- BSD.
- Apache License 2.0.

Create and maintain:

- LICENSE
- THIRD\_PARTY\_NOTICES.md
- docs/open\-source\-dependencies.md
- A pinned Python dependency file or lock file.

Do not assume that the application can be distributed publicly merely because its dependencies are open source. Document that publication and licensing remain subject to the owning organization’s policies.

---

# 6\. Local and Offline Operation

After dependencies and static assets have been installed, the application must operate without an internet connection.

It must not require:

- A cloud account.
- A cloud database.
- A hosted API.
- A third\-party authentication service.
- A paid subscription.
- A telemetry service.
- An analytics service.
- An external font or CSS service.
- A CDN.
- An AI or model service.

Provide scripts or documented commands for:

1. Creating a Python virtual environment.
2. Installing dependencies.
3. Configuring local environment variables.
4. Creating data.db.
5. Running Alembic migrations.
6. Loading seed data.
7. Starting the application.
8. Running all tests.
9. Creating a database backup.
10. Restoring a database backup.
11. Resetting the development database safely.

---

# 7\. Initial Scope and Assumptions

Implement the first release as a locally runnable internal application.

Apply these assumptions unless planning identifies a critical conflict:

- SQLite is acceptable for the MVP.
- The initial application may run on one computer.
- The design must allow later centralized team deployment.
- Authentication may be simplified for the MVP.
- Users, roles, and permissions must still exist in the database.
- Store dates using ISO\-compatible date values.
- Store timestamps in UTC.
- Convert timestamps to the display timezone in the UI.
- Make the display timezone configurable.
- Default the display timezone to Asia/Kolkata.
- Use a configurable standard workday, initially 8 hours.
- Use decimal hours.
- Support quarter\-hour increments by default.
- Preserve historical data.
- Use archive or soft\-delete behavior for business records.
- Do not hard\-delete submitted activity records through normal screens.
- Do not store display\-formatted values when they can be calculated from normalized data.
- Use database\-generated integer primary keys unless a better documented choice is made.
- Add created and updated metadata to significant business entities.

Document all assumptions in:

docs/assumptions.md

---

# 8\. User Roles and Permissions

Implement centralized role\-based authorization.

## Engineer

An engineer can:

- Create their daily activity entry.
- Edit an entry while it is in Draft or Returned status.
- Add multiple project\-work records to one daily entry.
- Add multiple test\-metric groups to a project\-work record.
- Add risks, blockers, dependencies, and follow\-ups.
- Save an incomplete entry as a draft.
- Submit a valid entry.
- View their own activity history.
- View assigned projects.
- View follow\-ups assigned to them.

An engineer cannot:

- Review their own submitted entry.
- Change a Reviewed or Locked entry without an authorized return or unlock action.
- Modify another engineer’s records unless explicitly authorized.
- Override project progress or project health.

## Validation Lead or Project Lead

A lead can:

- View assigned project and team activity.
- Review submitted daily entries.
- Add review comments.
- Return an entry for correction.
- Mark an entry as reviewed.
- Review failed\-test follow\-ups.
- Update project progress.
- Update project health.
- Manage project risks, blockers, dependencies, and actions.
- Perform authorized progress or health overrides with a required reason.

## Manager

A manager can:

- View team\-wide activity.
- View dashboards and reports.
- Manage team capacity.
- Review project health.
- View all team risks, blockers, and actions.
- Access applicable audit history.
- Manage projects and assignments if authorized.

## Administrator

An administrator can:

- Manage users.
- Manage teams.
- Manage roles.
- Manage projects.
- Manage assignments.
- Manage lookup values.
- Manage application settings.
- Archive eligible records.
- View audit history.
- Perform controlled unlock operations.
- Run system administration operations.

Create a permission matrix in:

docs/permissions.md

Do not scatter role\-name comparisons throughout route functions. Centralize permission checks.

---

# 9\. Main Navigation

Create a responsive application shell with these navigation areas:

1. Dashboard
2. My Daily Activity
3. New Daily Entry
4. Activity Search
5. Projects
6. Project Onboarding
7. Project Search and Progress
8. Risks and Actions
9. Reports
10. Administration
11. Audit History

Hide or disable navigation based on permissions.

---

# 10\. UI and UX Requirements

Create a modern, professional enterprise interface.

Use:

- A sidebar on larger screens.
- A compact responsive navigation pattern on smaller screens.
- Breadcrumbs.
- Clear page titles.
- Accessible form labels.
- Keyboard\-accessible controls.
- Visible focus indicators.
- Responsive layouts.
- Consistent spacing.
- Status badges.
- Loading indicators.
- Empty states.
- Success and error notifications.
- Inline validation.
- Confirmation dialogs where appropriate.
- Tables with filtering, sorting, and pagination.
- Expandable detail sections.
- Accessible chart descriptions.

Follow WCAG 2.1 AA practices where practical.

Do not communicate status using color alone. Combine color with text or an icon.

Use consistent status colors:

- Green for healthy or completed.
- Amber for warning or at risk.
- Red for critical or off track.
- Blue for informational or in progress.
- Gray for inactive, archived, or not assessed.

Do not create buttons or controls that have no working functionality.

---

# 11\. Daily Activity Entry

The daily\-entry screen is the primary application workflow.

Create one daily entry per engineer per work date. Enforce a unique active record for that engineer and date unless versioning is explicitly implemented.

## Daily\-entry fields

Capture:

- Work date.
- Engineer.
- Team.
- Role or job function for that day.
- Standard daily capacity.
- Leave hours.
- Holiday hours.
- Training hours.
- Meeting hours.
- Administrative hours.
- Support hours not linked to a project.
- Other non\-project hours.
- Total project hours, calculated.
- Total non\-project hours, calculated.
- Total recorded hours, calculated.
- Available capacity, calculated.
- Productive hours, calculated.
- Capacity utilization, calculated.
- Project allocation utilization, calculated.
- Overtime, calculated.
- Unaccounted time, calculated.
- Overall day status.
- General notes.
- Submission status.
- Submitted timestamp.
- Reviewed by.
- Reviewed timestamp.
- Review comments.
- Created timestamp.
- Updated timestamp.

## Daily\-entry statuses

Support:

- Draft.
- Submitted.
- Reviewed.
- Returned.
- Locked.

Define allowed status transitions.

For example:

- Draft to Submitted.
- Submitted to Reviewed.
- Submitted to Returned.
- Returned to Submitted.
- Reviewed to Locked.
- Reviewed or Locked to Returned only through an authorized administrative action.

Record every consequential transition in the audit log.

## User experience

The user must be able to:

- Add multiple project\-work sections.
- Remove an unsaved project\-work section.
- Save an incomplete entry as Draft.
- Review calculated totals before submission.
- See validation messages before submission.
- Receive a warning about unsaved changes.
- Copy a previous entry into a new Draft.
- Review and correct copied dates, hours, counts, statuses, and follow\-ups.
- Submit only after all mandatory validations pass.

Use progressive disclosure so advanced test metrics do not overwhelm users who are recording non\-testing activity.

---

# 12\. Project\-Work Entries

Each daily entry can contain zero or more project\-work entries.

Each project\-work entry must capture:

- Project.
- Project phase.
- Workstream.
- Module.
- Feature or component.
- Activity type.
- Activity title.
- Activity description.
- Hours spent.
- Work completed.
- Work pending.
- Next planned activity.
- Progress made during the day.
- Current work\-item progress percentage.
- Status.
- Blocker indicator.
- Risk indicator.
- Dependency indicator.
- Comments.
- Created timestamp.
- Updated timestamp.

Recommended project\-work statuses:

- Not started.
- In progress.
- Completed.
- Blocked.
- On hold.
- Cancelled.

Store activity types in a configurable table.

Initial activity types should include:

- Requirement analysis.
- Test planning.
- Test\-case design.
- Test\-case review.
- Manual test execution.
- UI automation.
- API automation.
- Automation maintenance.
- Defect reproduction.
- Defect validation.
- Regression testing.
- Smoke testing.
- Integration testing.
- Database testing.
- Performance testing.
- Validation review.
- Documentation.
- Environment setup.
- Test\-data preparation.
- Project meeting.
- Training.
- Production support.
- Administrative activity.
- Other.

Do not hardcode activity\-type labels throughout the application.

---

# 13\. Structured Test Metrics

A project\-work entry can contain zero or more test\-metric groups.

Use separate metric records for different testing categories. For example, UI and API metrics must be separate records.

Each test\-metric group must capture:

- Testing category.
- Execution type.
- Test suite.
- Module.
- Feature.
- Component.
- Test cases planned.
- Test cases designed.
- Test cases reviewed.
- Automation candidates.
- Test cases automated.
- Test cases executed.
- Passed.
- Failed.
- Blocked.
- Skipped.
- Not run.
- Defects raised.
- Defects retested.
- Defects closed.
- Automation scripts created.
- Automation scripts updated.
- Automation scripts executed.
- Notes.

Initial testing categories:

- UI.
- API.
- Integration.
- Database.
- Mobile.
- Performance.
- Security.
- Accessibility.
- Other.

Initial execution types:

- Manual.
- Automated.
- Mixed.

## Validation rules

- All count values must be non\-negative whole numbers.
- Passed, failed, blocked, and skipped cannot individually exceed executed.
- Passed \+ failed \+ blocked \+ skipped cannot exceed executed.
- Not\-run counts must not be interpreted as executed.
- Executed should not exceed the available planned test population without a warning and explanation.
- Automated counts should not exceed automation candidates without a warning and explanation.
- Test metrics must not be mandatory for activities that do not involve testing.
- No calculation may produce NaN, infinity, or a negative percentage.
- Validation must execute on both the client\-facing form and the server.

## Calculation rules

Calculate:

- Pass rate = passed / executed × 100.
- Failure rate = failed / executed × 100.
- Blocked rate = blocked / executed × 100.
- Execution progress = executed / planned × 100.
- Test\-design progress = designed / planned × 100.
- Review progress = reviewed / designed × 100.
- Automation progress = automated / automation candidates × 100.
- Defect closure rate = defects closed / defects raised × 100.

If a denominator is zero:

- Store or calculate the result as null when the rate is not applicable.
- Display “Not applicable” in detailed views.
- Display zero only when the business definition specifically requires zero.
- Never display NaN, infinity, None, null, or undefined to users.

Document every formula and its zero\-denominator behavior in:

docs/kpi\-definitions.md

---

# 14\. Failed\-Test Reviews and Follow\-Ups

When tests fail, allow the engineer to create a linked follow\-up.

Capture:

- Related project.
- Related daily entry.
- Related project\-work entry.
- Related test\-metric entry.
- Failure summary.
- Number of affected tests.
- Failure category.
- Root\-cause status.
- Review status.
- Review owner.
- Action owner.
- Target review date.
- Target review time.
- Due timestamp.
- Actual completion timestamp.
- Priority.
- Resolution.
- Reference or evidence link.
- Comments.
- Created by.
- Created timestamp.
- Updated timestamp.

Review statuses:

- Not required.
- Pending engineer review.
- Pending validation\-lead review.
- Pending project\-team review.
- Under investigation.
- Action identified.
- Resolved.
- Closed.

Root\-cause statuses:

- Not started.
- Under investigation.
- Product defect.
- Test\-script defect.
- Test\-data issue.
- Environment issue.
- Requirement issue.
- Configuration issue.
- Expected behavior.
- Other.
- Confirmed.
- Resolved.

Highlight overdue follow\-ups.

Do not rely on free text to determine review owner, status, due date, affected test count, or priority.

---

# 15\. Project Onboarding

Create a dedicated project\-onboarding workflow.

Capture:

- Project code.
- Project name.
- Description.
- Business unit.
- Customer, if applicable.
- Project manager.
- Validation lead.
- Engineering lead.
- Start date.
- Planned end date.
- Actual end date.
- Current phase.
- Project status.
- Project health.
- Priority.
- Total planned effort hours.
- Total planned capacity hours.
- Planned team size.
- Planned test cases.
- Planned UI test cases.
- Planned API test cases.
- Planned integration test cases.
- Planned automation candidates.
- Initial scope.
- Success criteria.
- Reporting frequency.
- Baseline completion percentage.
- Created by.
- Created timestamp.
- Updated by.
- Updated timestamp.
- Archived status.

Initial project statuses:

- Proposed.
- Onboarding.
- Active.
- On hold.
- Completed.
- Cancelled.
- Archived.

Create linked project entities for:

- Team assignments.
- Project phases.
- Milestones.
- Deliverables.
- Progress snapshots.
- Health history.
- Risks.
- Blockers.
- Dependencies.
- Action items.
- Status history.

Do not overwrite historical project progress or health. Create time\-based snapshots and history records.

---

# 16\. Project Assignments

Capture:

- Project.
- User.
- Project role.
- Allocation percentage.
- Planned allocation hours.
- Assignment start date.
- Assignment end date.
- Active status.
- Notes.

Validate:

- Assignment dates.
- Allocation percentages.
- Overlapping assignments.
- Project active state.
- User active state.

Warn when a user enters activity for a project to which they are not assigned. Decide during planning whether leads or administrators may override this warning.

---

# 17\. Milestones and Deliverables

## Milestone fields

Capture:

- Project.
- Name.
- Description.
- Planned start date.
- Planned completion date.
- Actual completion date.
- Planned weight.
- Progress percentage.
- Status.
- Owner.
- Priority.
- Dependencies.
- Comments.

Statuses:

- Not started.
- In progress.
- Completed.
- Delayed.
- Blocked.
- On hold.
- Cancelled.

## Deliverable fields

Capture:

- Project.
- Deliverable name.
- Description.
- Owner.
- Planned date.
- Actual date.
- Status.
- Completion percentage.
- Acceptance criteria.
- Acceptance status.
- Comments.

Validate that active milestone weights total 100% when milestones are used as the primary progress method.

---

# 18\. Project Progress

Support structured project\-progress snapshots.

Each snapshot should capture:

- Project.
- Snapshot date.
- Planned overall progress.
- Calculated overall progress.
- Approved overall progress.
- Phase progress.
- Milestone progress.
- Test\-planning progress.
- Test\-design progress.
- Test\-execution progress.
- Automation progress.
- Defect\-resolution progress.
- Planned effort to date.
- Actual effort to date.
- Effort remaining.
- Schedule variance.
- Effort variance.
- Forecast completion date.
- Accomplishments.
- Work pending.
- Next steps.
- Calculated by rule version.
- Created by.
- Created timestamp.

Support:

1. Calculated progress using documented formulas.
2. Authorized manual progress override.

If an override is used, record:

- Calculated value.
- Override value.
- Override reason.
- Overridden by.
- Override timestamp.
- Review or expiration date.

Do not average unrelated percentages without weighting.

Create a configurable weighted\-progress method using dimensions such as:

- Requirements and planning.
- Test design.
- Environment and data readiness.
- Test execution.
- Automation.
- Defect closure.
- Final validation and sign\-off.

Provide default weights, but allow authorized project\-specific configuration.

Active weights must total 100%.

Document the exact progress method in:

docs/business\-rules.md

---

# 19\. Project Health

Support these project\-health values:

- Not assessed.
- Green.
- Amber.
- Red.
- On hold.
- Completed.

Calculate project health using explicit, configurable rules.

Initial default rules:

## Green

Green applies when:

- Actual progress is no more than 5 percentage points behind plan.
- No critical blocker is active.
- No critical milestone is overdue.
- No critical action is overdue.

## Amber

Amber applies when any warning condition exists, including:

- Actual progress is more than 5 but no more than 15 percentage points behind plan.
- A high\-severity risk is active.
- An important milestone is overdue.
- A high\-priority action is overdue.
- Test failure rate exceeds a configured warning threshold.
- Capacity variance exceeds a configured warning threshold.

## Red

Red applies when any critical condition exists, including:

- Actual progress is more than 15 percentage points behind plan.
- A critical blocker is active.
- A critical milestone is overdue.
- A critical action is overdue.
- A deterministic schedule rule indicates serious end\-date risk.

Store thresholds in application settings or documented configuration.

For every health calculation, record or display the rule or rules that caused the result.

Do not use AI, statistical prediction, or machine learning to determine health.

Allow an authorized override, requiring:

- Original calculated health.
- Override health.
- Reason.
- User.
- Timestamp.
- Review or expiration date.

Audit every override.

---

# 20\. Capacity and Utilization

Centralize capacity calculations in a dedicated service or calculation module.

Use these default formulas:

- Available capacity = standard capacity − leave hours − holiday hours.
- Productive hours = project hours \+ approved productive internal hours.
- Total recorded hours = project hours \+ meeting hours \+ training hours \+ administrative hours \+ support hours \+ other hours.
- Capacity utilization = productive hours / available capacity × 100.
- Project allocation utilization = project hours / available capacity × 100.
- Overtime = maximum of zero and total recorded hours − available capacity.
- Unaccounted time = maximum of zero and available capacity − total recorded hours.

Configure whether meetings, training, support, and internal activities count as productive hours.

Rules:

- Hours must be non\-negative.
- Default entry increment should be 0.25 hours.
- Warn when total recorded time exceeds available capacity.
- Require an explanation when overtime exceeds a configurable threshold.
- Warn when recorded time is below capacity.
- Allow incomplete Draft entries.
- Prevent submission when mandatory errors remain.
- Do not automatically reject legitimate overtime.
- Prevent obviously invalid totals, such as more than 24 hours in one calendar day, unless an administrator\-approved business rule says otherwise.

Document all capacity rules.

---

# 21\. Worked Acceptance Scenario

Create seed data and an automated end\-to\-end test for this scenario.

## Engineer and date

- Work date: 2026\-11\-16.
- Engineer: John.
- Role: Automation Engineer.
- Standard capacity: 8 hours.
- Leave: 0 hours.
- Holiday: 0 hours.

## Project 1

- Hours spent: 4.
- Test category: use an appropriate configured category.
- Test cases executed: 4.
- Passed: 3.
- Failed: 1.
- Failed\-test review status: Pending validation\-lead review.
- Target completion: End of day on 2026\-11\-16.
- Include a review owner and meaningful failure summary.

Expected calculations:

- Pass rate: 75%.
- Failure rate: 25%.

## Project 2, UI metrics

- Hours are recorded at the project\-work level.
- Testing category: UI.
- Test cases executed: 20.
- Passed: 5.
- Failed: 15.

Expected calculations:

- UI pass rate: 25%.
- UI failure rate: 75%.

## Project 2, API metrics

- Testing category: API.
- Test cases executed: 5.
- Passed: 5.
- Failed: 0.

Expected calculations:

- API pass rate: 100%.
- API failure rate: 0%.

## Project 2 effort

- Total Project 2 hours: 4.

## Daily totals

- Total Project 1 hours: 4.
- Total Project 2 hours: 4.
- Total daily project hours: 8.
- Available capacity: 8.
- Project allocation utilization: 100%.
- Capacity utilization: 100%, assuming no excluded time.
- Total tests executed: 29.
- Total tests passed: 13.
- Total tests failed: 16.

Project 2 UI and API metrics must be stored as separate records.

The end\-to\-end test must confirm that all values are retrieved correctly through activity search and project views.

---

# 22\. Activity Search

Create an Activity Search page.

Support filters for:

- Exact date.
- Start date.
- End date.
- Engineer.
- Team.
- Role.
- Project.
- Project phase.
- Activity type.
- Daily\-entry status.
- Project\-work status.
- Testing category.
- Execution type.
- Review status.
- Risk presence.
- Blocker presence.
- Overdue follow\-up status.

Users must be able to:

- Select a date and engineer.
- View all activities completed by that engineer on that date.
- Search over a date range.
- Open the complete daily entry.
- View all project\-work entries.
- View test metrics.
- View follow\-ups.
- View hours and utilization.
- Export filtered results to CSV.

Provide:

- A compact result table.
- An expandable detail view.
- Pagination.
- Sorting.
- A clear\-filters action.
- Empty\-state handling.
- Permission\-aware results.

Use ordinary parameterized SQL and SQLAlchemy queries.

Do not implement semantic, vector, similarity, or natural\-language search.

---

# 23\. Project Search and Progress

Create a Project Search and Progress page.

Allow selection of:

- Project.
- Optional start date.
- Optional end date.
- Phase.
- Health.
- Status.

Display:

- Project onboarding details.
- Project team.
- Start and planned end dates.
- Current phase.
- Current progress.
- Planned progress.
- Actual progress.
- Progress variance.
- Historical progress.
- Total effort consumed.
- Effort by engineer.
- Effort by activity type.
- Test metrics by category.
- Test pass and failure trends.
- Automation progress.
- Defect trends.
- Current risks.
- Current blockers.
- Dependencies.
- Pending actions.
- Overdue milestones.
- Project health.
- Project\-health history.
- Forecast completion date.
- Recent daily activity.

Use charts where useful:

- Planned versus actual progress.
- Weekly effort.
- Test execution by status.
- Pass and failure trend.
- Capacity allocation.
- Project\-health history.
- Risk distribution.
- Milestone status.
- Action\-item status.

Every chart must include:

- A title.
- Axis labels where applicable.
- A legend where needed.
- Tooltips.
- Empty\-state handling.
- Accessible color contrast.
- A text summary or accessible alternative.

Use aggregated database queries for chart data. Do not load complete history into the browser when a summarized dataset is sufficient.

---

# 24\. Dashboard

Create role\-appropriate dashboards.

## Personal dashboard

Display:

- Today’s entry status.
- Recorded hours.
- Available capacity.
- Capacity utilization.
- Projects worked on.
- Pending follow\-ups.
- Overdue actions.
- Recent entries.
- Missing entry warning, when applicable.

## Lead and manager dashboard

Display:

- Team submission status.
- Engineers with missing entries.
- Team capacity utilization.
- Engineers over capacity.
- Engineers under recorded capacity.
- Project allocation.
- Active projects by health.
- At\-risk projects.
- Active blockers.
- Pending validation\-lead reviews.
- Overdue actions.
- Test execution volume.
- Pass and failure rates.
- Planned versus actual progress.
- Recent project\-health changes.

Dashboard filters:

- Exact date.
- Date range.
- Team.
- Engineer.
- Project.
- Project health.

Do not use AI to generate insight statements. Use deterministic labels and template\-based summaries derived from structured values.

---

# 25\. Deterministic Summary Templates

Where a written summary is required, construct it from structured database values using fixed templates.

Example:

“John recorded 8 project hours across 2 projects on 16 November 2026. A total of 29 tests were executed: 13 passed and 16 failed. One failed\-test follow\-up is pending validation\-lead review.”

Template behavior must:

- Use validated database fields.
- Handle singular and plural grammar.
- Handle zero values.
- Handle missing optional values.
- Never display None, null, NaN, undefined, or infinity.
- Produce the same output for the same records.
- Be covered by automated tests.

Do not extract or infer summary values from free\-text notes.

---

# 26\. Risks, Blockers, Dependencies, and Actions

## Risk fields

Capture:

- Project.
- Title.
- Description.
- Category.
- Probability.
- Impact.
- Risk score.
- Severity.
- Mitigation plan.
- Contingency plan.
- Owner.
- Target date.
- Status.
- Identified date.
- Closed date.
- Created by.
- Created timestamp.
- Updated timestamp.

Use a documented probability × impact matrix.

## Blocker fields

Capture:

- Project.
- Related daily activity, if applicable.
- Title.
- Description.
- Severity.
- Owner.
- Identified date.
- Target resolution date.
- Actual resolution date.
- Status.
- Resolution.
- Created timestamp.
- Updated timestamp.

## Dependency fields

Capture:

- Project.
- Dependency type.
- Internal or external indicator.
- Owner.
- Description.
- Required\-by date.
- Status.
- Impact if delayed.
- Comments.
- Created timestamp.
- Updated timestamp.

## Action\-item fields

Capture:

- Project.
- Related risk, blocker, follow\-up, milestone, or dependency.
- Action description.
- Owner.
- Assigned date.
- Due date.
- Priority.
- Status.
- Completion date.
- Closure evidence.
- Comments.
- Created by.
- Created timestamp.
- Updated timestamp.

Determine overdue status using due date and current status.

Do not store overdue status as an independently editable field unless required for snapshot reporting.

---

# 27\. Database Design

Design a normalized relational database.

At minimum, evaluate and create tables equivalent to:

- users
- roles
- permissions
- user\_roles
- teams
- user\_team\_assignments
- projects
- project\_assignments
- project\_phases
- project\_milestones
- project\_deliverables
- project\_progress\_configurations
- project\_progress\_snapshots
- project\_health\_history
- daily\_entries
- project\_work\_entries
- activity\_types
- testing\_categories
- test\_metric\_entries
- failure\_follow\_ups
- risks
- blockers
- dependencies
- action\_items
- review\_comments
- app\_settings
- audit\_logs

Create additional lookup, history, or junction tables when relational integrity requires them.

For every table, document:

- Purpose.
- Columns.
- SQLAlchemy data types.
- SQLite representation.
- Primary key.
- Foreign keys.
- Nullability.
- Defaults.
- Check constraints.
- Unique constraints.
- Indexes.
- Relationship behavior.
- Cascade behavior.
- Audit metadata.
- Archive or soft\-delete behavior.

Enable SQLite foreign\-key enforcement for every application and test connection.

Use database constraints as well as application validation for critical integrity rules.

Create indexes supporting common searches, including:

- Work date.
- Engineer.
- Team.
- Project.
- Entry status.
- Activity type.
- Due date.
- Review status.
- Project health.
- Project status.
- Active or archived state.
- Created timestamp.

Use Alembic migrations. Do not create production tables solely by calling ORM metadata creation during normal application startup.

---

# 28\. Audit Trail

Create an audit trail for important operations:

- Create.
- Update.
- Submit.
- Review.
- Return.
- Lock.
- Unlock.
- Override.
- Archive.
- Restore.
- Controlled delete.
- Status transition.
- Assignment change.
- Settings change.

Capture:

- Entity type.
- Entity ID.
- Action.
- Changed fields.
- Previous values.
- New values.
- Changed by.
- Timestamp.
- Reason, where applicable.
- Request or correlation identifier, if implemented.

Do not store passwords, password hashes, secrets, or sensitive authentication values in audit details.

Audit entries must be read\-only through normal application functionality.

---

# 29\. Routes and Service Design

Implement versioned JSON endpoints where useful under:

/api/v1

Also implement server\-rendered page routes and HTMX partial routes.

At minimum, support resources for:

- Users.
- Teams.
- Roles.
- Projects.
- Assignments.
- Project onboarding.
- Phases.
- Milestones.
- Deliverables.
- Daily entries.
- Project\-work entries.
- Test metrics.
- Failure follow\-ups.
- Progress snapshots.
- Health history.
- Risks.
- Blockers.
- Dependencies.
- Action items.
- Dashboards.
- Search.
- CSV export.
- Settings.
- Audit history.

Use:

- Pydantic request and response schemas.
- Correct HTTP status codes.
- Pagination.
- Filtering.
- Sorting.
- Consistent error responses.
- Transactions for multi\-table writes.
- Server\-side validation.
- Optimistic concurrency or another documented lost\-update protection mechanism.
- FastAPI OpenAPI documentation for JSON endpoints.

Do not place core business logic directly in route handlers.

Organize logic into:

- Routes or controllers.
- Schemas.
- Services.
- Calculation modules.
- Repositories or query modules.
- ORM models.
- Templates.
- HTMX partials.

Avoid excessive abstraction, but keep calculations testable and reusable.

---

# 30\. Validation and Error Handling

Validate at appropriate layers:

- HTML form constraints for immediate feedback.
- Small client\-side validation where useful.
- Pydantic validation.
- Domain\-service validation.
- Database constraints.

Validate:

- Required fields.
- Non\-negative hours.
- Non\-negative counts.
- Date ranges.
- Assignment dates.
- Project start and end dates.
- Metric totals.
- Utilization inputs.
- Milestone weights.
- Progress weights.
- Override reasons.
- Follow\-up ownership.
- High\-severity risk ownership and target date.
- Submission completeness.

Use a consistent error structure containing:

- Error code.
- Human\-readable message.
- Field name, when applicable.
- Safe additional detail.
- Request identifier, if applicable.

In production mode:

- Do not expose stack traces.
- Log sufficient technical detail for diagnosis.
- Show concise, actionable messages to users.

Preserve user\-entered form values following recoverable validation failures.

---

# 31\. CSV Export

Create CSV exports for:

- Daily activity.
- Project work.
- Test metrics.
- Engineer utilization.
- Project effort.
- Project progress.
- Risks and blockers.
- Dependencies.
- Action items.
- Failure follow\-ups.

Requirements:

- Respect active filters.
- Use stable column names.
- Use UTF\-8.
- Use ISO dates.
- Escape commas, quotes, and line breaks correctly.
- Keep numeric values numeric\-looking.
- Include IDs and display names where useful.
- Exclude hidden or sensitive data.
- Apply permission filtering.
- Handle large exports without excessive memory usage where practical.

Document columns in:

docs/csv\-data\-dictionary.md

---

# 32\. Security Requirements

Even for a local MVP:

- Use SQLAlchemy parameterized operations.
- Prevent SQL injection.
- Validate all server inputs.
- Safely render free\-text values.
- Use Jinja2 autoescaping.
- Add CSRF protection to state\-changing browser forms.
- Configure CORS narrowly or disable unnecessary cross\-origin access.
- Do not commit secrets.
- Provide .env.example.
- Do not log passwords or sensitive values.
- Use secure cookies where applicable.
- Use HTTP\-only cookies for session identifiers.
- Set appropriate SameSite behavior.
- Add reasonable request\-size limits.
- Use transactions for related writes.
- Protect against duplicate form submission.
- Do not expose internal exception details in production mode.
- Document backup and restore.
- Document SQLite file permissions.
- If passwords are used, store only hashes created by a respected open\-source password\-hashing library such as Argon2 or bcrypt.
- Do not implement custom cryptography.

Create:

docs/security.md

---

# 33\. Performance and Scale Assumptions

Design the MVP for approximately:

- 100 to 500 users.
- 20 to 100 active projects.
- Several years of daily entries.
- Multiple project\-work records per daily entry.
- Tens or hundreds of thousands of test\-metric records.

Use:

- Pagination.
- Appropriate database indexes.
- Aggregated dashboard queries.
- Eager loading or joined loading where appropriate.
- Query\-count review.
- Protection against N\+1 query patterns.
- Date\-range limits on expensive reports where needed.

Document SQLite concurrency limitations.

Document a future migration path to PostgreSQL without implementing PostgreSQL in the MVP.

---

# 34\. Automated Testing Strategy

## Unit tests

Test:

- Capacity calculations.
- Utilization calculations.
- Overtime.
- Unaccounted time.
- Pass rate.
- Failure rate.
- Blocked rate.
- Execution progress.
- Test\-design progress.
- Automation progress.
- Defect closure rate.
- Progress calculations.
- Project\-health rules.
- Risk scoring.
- Test\-count validation.
- Date validation.
- Overdue detection.
- Permission checks.
- Status transitions.
- Override behavior.
- Template\-based summaries.

## Integration tests

Test:

- Database migrations.
- Foreign\-key enforcement.
- Unique constraints.
- Check constraints.
- Transaction rollback.
- Nested daily\-entry creation.
- Project\-work creation.
- Test\-metric creation.
- Follow\-up creation.
- Search filters.
- Sorting.
- Pagination.
- CSV export.
- Audit creation.
- Project snapshots.
- Role\-based data access.

## Frontend and browser tests

Test:

- Page rendering.
- Navigation.
- Responsive entry form behavior.
- Adding and removing project\-work sections.
- Adding and removing test\-metric groups.
- Draft save.
- Submission.
- Validation messages.
- Calculated summaries.
- Search filters.
- Empty states.
- Error states.
- Loading states.
- Role\-based content visibility.
- Unsaved\-change warning.

## End\-to\-end acceptance test

Automate:

1. Create or seed John.
2. Create Project 1.
3. Create Project 2.
4. Assign John to both projects.
5. Create the 2026\-11\-16 daily entry.
6. Add Project 1 activity and metrics.
7. Add its failed\-test follow\-up.
8. Add Project 2 activity.
9. Add separate UI and API metric records.
10. Save as Draft.
11. Submit.
12. Search by date and engineer.
13. Confirm both projects.
14. Confirm separate UI and API metrics.
15. Confirm rates and capacity utilization.
16. Confirm the pending validation\-lead review.
17. Open project\-progress views.
18. Confirm recorded effort.
19. Export results to CSV.
20. Confirm exported values.

## Edge cases

Test:

- Zero executed tests.
- Zero planned tests.
- Failed count greater than executed.
- Negative count.
- Negative hours.
- More than 24 recorded hours.
- Duplicate daily entry.
- Archived project.
- Inactive user.
- Missing project assignment.
- Reverse date range.
- Empty search results.
- Project with no snapshots.
- Project with no planned test total.
- Concurrent edits.
- Database write failure.
- Browser double submission.
- Zero available capacity.
- Full\-day leave.
- Health override without reason.
- Invalid progress weights.

Set an initial coverage target of at least 80% for calculation, service, validation, and permission modules. Do not pursue meaningless coverage through low\-value tests.

---

# 35\. Seed Data

Create an idempotent development seed command.

Seed:

- Administrator.
- Manager.
- Validation lead.
- John as an Automation Engineer.
- At least one additional engineer.
- One default team.
- Project 1.
- Project 2.
- Default roles and permissions.
- Default activity types.
- Default project phases.
- Default testing categories.
- Default project\-health thresholds.
- Default risk matrix.
- The complete 2026\-11\-16 acceptance scenario.

Running the seed command multiple times must not create duplicate records.

If local login is implemented, document development credentials and require changing them outside development mode.

---

# 36\. Repository Structure

Use a structure similar to:

- app/
    - main.py
    - config.py
    - database.py
    - models/
    - schemas/
    - services/
    - repositories/
    - calculations/
    - permissions/
    - routes/
    - api/
    - templates/
    - static/
        - css/
        - js/
        - vendor/
        - icons/
    - utils/
- alembic/
- tests/
    - unit/
    - integration/
    - e2e/
- scripts/
- docs/
- data.db, generated locally and excluded from source control where appropriate
- .env.example
- .gitignore
- alembic.ini
- pyproject.toml
- Dependency lock file
- README.md
- LICENSE
- THIRD\_PARTY\_NOTICES.md

Use domain\-oriented subfolders where they improve readability.

Do not create overly large route, model, service, JavaScript, or template files.

---

# 37\. Documentation

Create a complete README.md containing:

- Product overview.
- Feature list.
- Architecture.
- Prerequisites.
- Local setup.
- Virtual\-environment setup.
- Dependency installation.
- Environment configuration.
- Database initialization.
- Migration commands.
- Seed command.
- Run command.
- Test commands.
- Backup instructions.
- Restore instructions.
- Production\-mode guidance.
- Troubleshooting.
- Known limitations.

Create:

- docs/architecture.md
- docs/assumptions.md
- docs/database\-schema.md
- docs/business\-rules.md
- docs/kpi\-definitions.md
- docs/permissions.md
- docs/security.md
- docs/api\-overview.md
- docs/test\-strategy.md
- docs/user\-guide.md
- docs/admin\-guide.md
- docs/csv\-data\-dictionary.md
- docs/open\-source\-dependencies.md
- docs/future\-roadmap.md

Include Mermaid diagrams for:

- High\-level architecture.
- Entity relationships.
- Daily\-entry workflow.
- Review\-state transitions.

Ensure documentation matches the implemented application.

---

# 38\. Implementation Phases

Proceed in these phases.

## Phase 0: Requirement analysis

Produce:

- Executive requirement summary.
- Actors.
- Functional requirements.
- Non\-functional requirements.
- Assumptions.
- Ambiguities.
- Risks.
- Out\-of\-scope items.
- Confirmed technology decision.

Do not write bulk application code in this phase.

## Phase 1: Architecture and domain design

Produce:

- Application architecture.
- Repository structure.
- Domain model.
- Detailed database schema.
- Entity relationships.
- Constraints and indexes.
- Business rules.
- KPI dictionary.
- Permission matrix.
- Route and API design.
- UI sitemap.
- Page specifications.
- Security strategy.
- Testing strategy.
- Acceptance\-criteria matrix.

Do not start bulk feature implementation until this design is internally consistent.

## Phase 2: Application foundation

Implement:

- Repository structure.
- Configuration.
- Logging.
- FastAPI application.
- Jinja2.
- Static asset handling.
- Database setup.
- SQLAlchemy session handling.
- Alembic.
- Base templates.
- Application shell.
- Health endpoint.
- Error handling.
- Test infrastructure.

Verify that the application starts and its tests run.

## Phase 3: Administration and project onboarding

Implement:

- Users.
- Roles.
- Permissions.
- Teams.
- Projects.
- Assignments.
- Phases.
- Milestones.
- Deliverables.
- Project onboarding.
- Settings.
- Seed data.

## Phase 4: Daily activity

Implement:

- Daily\-entry form.
- Multiple project\-work entries.
- Non\-project time.
- Draft workflow.
- Submission workflow.
- Calculations.
- Validation.
- Review.
- Return and lock workflows.

## Phase 5: Test metrics and follow\-ups

Implement:

- Test\-metric groups.
- UI and API separation.
- Metric validation.
- Rate calculations.
- Failure follow\-ups.
- Follow\-up ownership.
- Overdue detection.

## Phase 6: Search and exports

Implement:

- Activity search.
- Date and engineer search.
- Project filters.
- Detail views.
- Sorting.
- Pagination.
- CSV exports.

## Phase 7: Project progress and health

Implement:

- Progress configuration.
- Progress snapshots.
- Planned versus actual progress.
- Health rules.
- Health history.
- Progress and health overrides.
- Historical project view.

## Phase 8: Risks and actions

Implement:

- Risks.
- Blockers.
- Dependencies.
- Action items.
- Risk matrix.
- Overdue logic.
- Ownership views.

## Phase 9: Dashboards

Implement:

- Personal dashboard.
- Lead dashboard.
- Manager dashboard.
- Project dashboard.
- Deterministic summary templates.
- Apache ECharts visualizations.
- Dashboard filters.

## Phase 10: Quality and release preparation

Complete:

- Unit tests.
- Integration tests.
- End\-to\-end tests.
- Security review.
- Accessibility review.
- Performance review.
- License review.
- AI\-prohibition repository check.
- Documentation.
- Backup and restore verification.
- Final acceptance tests.

After each implementation phase:

1. Format the code.
2. Run linting.
3. Run type checking.
4. Run relevant tests.
5. Run migrations against a clean database.
6. Start the affected application components.
7. Fix errors before continuing.
8. Summarize completed work.
9. List files created or changed.
10. Record architecture decisions.
11. List unresolved risks or limitations.

Do not claim that a phase is complete if the application fails to start or applicable tests fail.

---

# 39\. AI\-Prohibition Verification

Create an automated repository check that scans:

- Python dependency manifests.
- Lock files.
- JavaScript files.
- Python files.
- Environment templates.
- Container files, if present.
- Configuration files.
- Application templates.

Fail the check when it detects unauthorized:

- AI SDK dependencies.
- LLM API endpoints.
- AI API\-key variables.
- Vector\-database dependencies.
- Embedding libraries.
- Model\-download scripts.
- AI feature flags.
- Machine\-learning model files.

Maintain a narrow allowlist for documentation that explains the AI prohibition.

Avoid simplistic matching that incorrectly flags every use of words such as “model,” because SQLAlchemy database classes may legitimately be called models.

The check must distinguish database models from machine\-learning models.

Add the check to the standard test or quality command.

---

# 40\. Coding Standards

Apply these standards:

- Use Python type hints.
- Use strict mypy settings where practical.
- Use clear, focused functions.
- Centralize calculations.
- Centralize permissions.
- Centralize status\-transition rules.
- Centralize configurable thresholds.
- Avoid duplicated business logic.
- Use enums carefully while preserving database portability.
- Use transactions for related writes.
- Add comments for decisions, not obvious syntax.
- Use meaningful names.
- Do not leave unexplained TODO comments.
- Do not suppress lint or type errors without a documented reason.
- Do not hardcode machine\-specific paths.
- Do not commit secrets.
- Do not commit generated database files unless explicitly required.
- Log useful events without exposing sensitive data.
- Keep dependencies minimal.
- Pin dependency versions for repeatable installation.

---

# 41\. Definition of Done

The MVP is complete only when:

- The application starts using documented commands.
- data.db can be created through documented migrations.
- SQLite foreign\-key enforcement is active.
- All runtime dependencies are free and open source.
- All required static assets are available locally.
- The application runs without internet access after installation.
- The application contains no AI, LLM, ML, embedding, vector\-search, or semantic\-search functionality.
- A project can be onboarded.
- Users can be assigned to projects.
- An engineer can create a daily entry.
- One daily entry can contain multiple project activities.
- A project activity can contain multiple test\-metric groups.
- UI and API metrics can be stored separately.
- Hours and utilization are calculated correctly.
- Failed tests can create structured review follow\-ups.
- Daily entries support Draft, Submitted, Reviewed, Returned, and Locked states.
- Users can search by date and engineer.
- Users can search by project.
- Project progress can be viewed from onboarding through the current date.
- Progress history is retained.
- Health history is retained.
- Risks, blockers, dependencies, and actions are structured.
- Reports can be exported to CSV.
- Audit history is created for important changes.
- The John acceptance scenario produces the expected results.
- Critical unit, integration, and browser tests pass.
- Setup, usage, testing, backup, restore, and troubleshooting are documented.
- No known critical defects remain.
- A new developer can complete local setup using only repository documentation.

---

# 42\. Out of Scope for the MVP

Do not implement these in the MVP:

- AI or LLM features.
- Machine\-learning predictions.
- Semantic search.
- Natural\-language queries.
- AI\-generated reports.
- AI\-generated recommendations.
- Cloud deployment.
- Microsoft Entra ID integration.
- Jira integration.
- Azure DevOps integration.
- Microsoft Teams notifications.
- Email notifications.
- Power BI integration.
- Attachment storage.
- Mobile\-native applications.
- PostgreSQL deployment.
- Predictive risk indicators.

The architecture may remain extensible for ordinary non\-AI enterprise integrations, but do not create unused placeholder functionality.

Do not include AI features in the future roadmap.

---

# 43\. Required Output Before Coding

Before generating implementation code, provide these planning artifacts in order:

1. Executive solution summary.
2. Technology decision and justification.
3. Assumptions.
4. Scope and out\-of\-scope items.
5. User roles.
6. Permission matrix.
7. End\-to\-end workflows.
8. Functional requirements.
9. Non\-functional requirements.
10. Domain entities.
11. Entity relationships.
12. Detailed SQLite schema.
13. Constraints and indexes.
14. Business rules.
15. Capacity formulas.
16. Test\-metric formulas.
17. Project\-progress method.
18. Project\-health rules.
19. Risk\-scoring method.
20. KPI dictionary.
21. Route and API design.
22. UI sitemap.
23. Page\-by\-page screen specification.
24. Daily\-entry form specification.
25. Project\-onboarding form specification.
26. Search design.
27. Dashboard design.
28. Validation and error\-handling strategy.
29. Security strategy.
30. Accessibility strategy.
31. Automated test strategy.
32. Implementation phases and dependency order.
33. Major risks and mitigations.
34. Acceptance\-criteria matrix.
35. Only those questions that genuinely block implementation.

Resolve non\-blocking questions with reasonable assumptions and record them.

After completing the planning artifacts, review them for contradictions before beginning implementation.

---

# 44\. Final Execution Instructions

Build a complete and reliable application, not a demonstration.

Do not:

- Replace database\-backed functionality with mock data.
- Store structured metrics only in notes.
- Duplicate KPI calculations across multiple layers.
- Skip Alembic migrations.
- Skip foreign\-key enforcement.
- Skip validations.
- Skip error handling.
- Skip automated tests.
- Add controls that do nothing.
- Use public CDNs at runtime.
- Use paid libraries.
- Add AI or machine\-learning dependencies.
- Add optional AI features.
- Create an AI future roadmap.
- Claim success while tests fail.
- Generate documentation that does not match the code.
- Silently change approved formulas or architecture.

At the end of implementation, provide:

1. Final repository tree.
2. Implemented feature list.
3. Python setup commands.
4. Migration commands.
5. Seed commands.
6. Run commands.
7. Test commands.
8. Database backup command.
9. Database restore command.
10. Development login details, if login is implemented.
11. Open\-source dependency and license summary.
12. Known limitations.
13. Confirmation of offline runtime operation.
14. Confirmation that no AI/LLM/ML functionality is present.
15. Confirmation of the John acceptance\-scenario results.
16. Test and coverage summary.
17. Release\-readiness assessment.


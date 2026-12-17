# Open-Source Dependencies

Every dependency was checked before use: free and open source, required features available without a paid edition,
pinned version recorded, license recorded, and not an AI or machine-learning library. License texts are listed in
[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

## Python runtime (`requirements.txt`, pinned)

| Package | Version | Purpose | Source | License |
|---|---|---|---|---|
| fastapi | 0.115.12 | Web framework, routing, dependency injection, OpenAPI | PyPI | MIT |
| uvicorn | 0.34.0 | ASGI server | PyPI | BSD-3-Clause |
| pydantic | 2.11.3 | Request/response validation | PyPI | MIT |
| pydantic-settings | 2.8.1 | Environment configuration | PyPI | MIT |
| sqlalchemy | 2.0.40 | ORM and parameterized SQL | PyPI | MIT |
| alembic | 1.15.2 | Schema migrations | PyPI | MIT |
| jinja2 | 3.1.6 | Server-side templates (autoescaping) | PyPI | BSD-3-Clause |
| itsdangerous | 2.2.0 | Signed session cookie | PyPI | BSD-3-Clause |
| python-multipart | 0.0.20 | HTML form parsing | PyPI | Apache-2.0 |
| tzdata | 2025.2 | IANA time-zone data on Windows | PyPI | Apache-2.0 |
| argon2-cffi | 25.1.0 | Argon2id password hashing for sign-in | PyPI | MIT |
| structlog | 25.1.0 | Structured request-scoped logging | PyPI | MIT / Apache-2.0 |
| slowapi | 0.1.9 | Per-IP rate limiting for auth endpoints | PyPI | MIT |
| typer | 0.15.2 | CLI command framework (`app/cli.py`) | PyPI | MIT |
| click | 8.1.8 | CLI subcommand and exception handling (`typer` dependency) | PyPI | BSD-3-Clause |
| rich | 13.9.4 | Formatted terminal output for CLI | PyPI | MIT |

## Browser assets (`app/static/vendor`, downloaded once at install time, served locally)

| Asset | Version | Purpose | License |
|---|---|---|---|
| Bootstrap | 5.3.3 | Layout, components, offcanvas navigation | MIT |
| Bootstrap Icons | 1.11.3 | Icons (always paired with text) | MIT |
| htmx | 2.0.4 | Partial-page updates (search results, live totals, dashboard filters) | 0BSD |
| Apache ECharts | 5.6.0 | Accessible SVG charts | Apache-2.0 |

## Development (`requirements-dev.txt`)

| Package | Version | Purpose | License |
|---|---|---|---|
| pytest | 8.3.5 | Test runner | MIT |
| pytest-cov | 6.1.1 | Coverage | MIT |
| pytest-timeout | 2.3.1 | Test hang protection | MIT |
| pytest-xdist | 3.6.1 | Parallel test execution | MIT |
| httpx | 0.28.1 | FastAPI TestClient transport | BSD-3-Clause |
| ruff | 0.11.6 | Formatting and linting | MIT |
| mypy | 1.15.0 | Static type checking (strict) | MIT |
| hypothesis | 6.130.5 | Property-based testing for pure calculations | MPL-2.0 |
| bandit | 1.8.3 | Static security linter | Apache-2.0 |
| pip-audit | 2.9.0 | Optional online dependency vulnerability audit | Apache-2.0 |
| playwright | 1.51.0 | Browser tests (Chromium headless) | Apache-2.0 |
| pytest-playwright | 0.7.0 | Playwright pytest fixtures | Apache-2.0 |
| pillow | 13.0.0 | Visual regression screenshot diffing (`tests/e2e/test_visual_regression.py`) | MIT-CMU |
| axe-playwright-python | 0.1.5 | WCAG accessibility auditing in Playwright | MIT |

## Deliberately not used

- Swagger UI / ReDoc assets: FastAPI would load them from a public CDN, so the interactive page is disabled and only
  `/api/openapi.json` is served.
- Any AI, LLM, ML, embedding or vector-search package (enforced by `tools/check_no_ai.py`).

Distribution of this application remains subject to the owning organization's policies regardless of the licenses
above.

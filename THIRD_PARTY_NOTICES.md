# Third-Party Notices

This application uses the following free and open-source components. Each is used under its own licence; the
licence texts are included in the installed Python packages (`.venv\Lib\site-packages\*.dist-info`) and in the
headers of the vendored browser assets under `app/static/vendor`.

## Runtime — Python (requirements.txt)

| Component | Version | Licence |
|---|---|---|
| FastAPI | 0.115.12 | MIT |
| Starlette (FastAPI dependency) | 0.46.2 | BSD-3-Clause |
| Uvicorn | 0.34.0 | BSD-3-Clause |
| structlog | 25.1.0 | MIT / Apache-2.0 |
| slowapi / limits | 0.1.9 / 4.x | MIT |
| Typer | 0.15.2 | MIT |
| Rich | 13.9.4 | MIT |
| Pydantic / pydantic-core | 2.11.3 / 2.33.1 | MIT |
| pydantic-settings | 2.8.1 | MIT |
| python-dotenv (pydantic-settings dependency) | 1.2.4 | BSD-3-Clause |
| SQLAlchemy | 2.0.40 | MIT |
| Alembic | 1.15.2 | MIT |
| Mako (Alembic dependency) | 1.4.3 | MIT |
| Jinja2 | 3.1.6 | BSD-3-Clause |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| itsdangerous | 2.2.0 | BSD-3-Clause |
| python-multipart | 0.0.20 | Apache-2.0 |
| tzdata | 2025.2 | Apache-2.0 |
| argon2-cffi | 25.1.0 | MIT |
| argon2-cffi-bindings (argon2-cffi dependency) | 26.2.0 | MIT |
| cffi / pycparser (argon2-cffi-bindings dependencies) | 2.1.1 / 3.12 | MIT-0 / BSD-3-Clause |
| anyio, h11, click, idna, sniffio, typing-extensions, annotated-types, typing-inspection, greenlet | see `pip list` | MIT / BSD / PSF / Apache-2.0 |

## Runtime — browser assets (vendored, served locally)

| Component | Version | Licence |
|---|---|---|
| Bootstrap (CSS and bundle JS incl. Popper) | 5.3.3 | MIT |
| Bootstrap Icons | 1.11.3 | MIT |
| htmx | 2.0.4 | 0BSD |
| Apache ECharts | 5.6.0 | Apache-2.0 |

## Development and testing only (requirements-dev.txt)

| Component | Version | Licence |
|---|---|---|
| pytest | 8.3.5 | MIT |
| pytest-cov / coverage | 6.1.1 / 7.x | MIT / Apache-2.0 |
| pytest-timeout | 2.3.1 | MIT |
| pytest-xdist | 3.6.1 | MIT |
| HTTPX | 0.28.1 | BSD-3-Clause |
| Ruff | 0.11.6 | MIT |
| mypy | 1.15.0 | MIT |
| Hypothesis | 6.130.5 | MPL-2.0 |
| Bandit | 1.8.3 | Apache-2.0 |
| pip-audit | 2.9.0 | Apache-2.0 |
| Playwright for Python | 1.51.0 | Apache-2.0 |
| pytest-playwright | 0.7.0 | Apache-2.0 |
| axe-playwright-python | 0.1.5 | MIT |

No component is an AI, machine-learning, LLM, embedding or vector-search library, and none requires a paid edition.

# ruff: noqa: F401, F811
from pathlib import Path

from tests.e2e.browser_support import (
    Page,
    _free_port,
    _http_sign_in,
    _record_coverage,
    _record_fields,
    _write_coverage_ledger,
    console_errors,
    live_database,
    live_server,
    run_axe_sweep,
)


def test_axe_sweep_light(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    run_axe_sweep(page, live_server, live_database, "light", console_errors)


def test_axe_sweep_dark(
    page: Page, live_server: str, live_database: Path, console_errors: list[str]
) -> None:
    run_axe_sweep(page, live_server, live_database, "dark", console_errors)

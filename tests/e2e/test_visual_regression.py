"""Local visual-regression checks (baselines are git-ignored, never committed).

Each module gets its own fresh database copy and server so screenshots depend only on
the seeded data, not on other browser tests. Set UPDATE_VISUAL_BASELINES=1 to accept.
"""

from __future__ import annotations

import io
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.conftest import TEST_PASSWORD

playwright_api = pytest.importorskip("playwright.sync_api")
Page = playwright_api.Page
expect = playwright_api.expect
Image = pytest.importorskip("PIL.Image")
ImageChops = pytest.importorskip("PIL.ImageChops")

ROOT = Path(__file__).resolve().parents[2]
VISUAL_BASELINES = Path(__file__).resolve().parent / ".visual_baselines"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def visual_database(template_db: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    database = tmp_path_factory.mktemp("visual") / "visual.db"
    shutil.copy(template_db, database)
    return database


@pytest.fixture(scope="module")
def visual_server(visual_database: Path) -> Iterator[str]:
    port = _free_port()
    environment = {
        **os.environ,
        "DATABASE_PATH": str(visual_database),
        "ARCHIVE_DIR": str(visual_database.with_name("archive")),
        "BACKUP_DIR": str(visual_database.with_name("backups")),
        "APP_ENV": "development",
        "LOG_LEVEL": "WARNING",
    }
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for _ in range(300):
            try:
                with opener.open(f"{base}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("Visual server did not start")
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)


def login(page: Page, base: str, username: str) -> None:
    page.goto(f"{base}/login")
    page.fill("#f-email", f"{username}.sample@pfizer.com")
    page.fill("#f-password", TEST_PASSWORD)
    page.click("button:has-text('Sign in')")
    expect(page.locator("h1")).to_contain_text("Dashboard")


def sign_out(page: Page) -> None:
    sidebar = page.locator("#sidebar")
    if not sidebar.is_visible():
        page.click("button[aria-controls='sidebar']")
    page.locator("#sidebar-account .account-action-signout").click()


def _images_match(actual_bytes: bytes, baseline_bytes: bytes) -> bool:
    baseline = Image.open(io.BytesIO(baseline_bytes)).convert("RGB")
    actual = Image.open(io.BytesIO(actual_bytes)).convert("RGB")
    if baseline.size != actual.size:
        return False
    difference = ImageChops.difference(baseline, actual).convert("L")
    histogram = difference.histogram()
    changed = sum(histogram[9:])  # pixels differing by more than 8/255
    return changed / (baseline.size[0] * baseline.size[1]) <= 0.0005


def _assert_visual(page: Page, name: str, theme: str, size: tuple[int, int]) -> None:
    target = VISUAL_BASELINES / theme / f"{size[0]}x{size[1]}" / f"{name}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    shot = page.screenshot(animations="disabled", full_page=True)
    if not target.exists() or os.environ.get("UPDATE_VISUAL_BASELINES"):
        target.write_bytes(shot)
        return
    if not _images_match(shot, target.read_bytes()):
        actual = target.with_suffix(".actual.png")
        actual.write_bytes(shot)
        pytest.fail(
            f"Visual regression for {name} ({theme}, {size[0]}x{size[1]});"
            f" see {actual}. Re-run with UPDATE_VISUAL_BASELINES=1 to accept."
        )


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", [(1280, 800), (1440, 900)])
def test_visual_regression_key_pages(
    page: Page, visual_server: str, visual_database: Path, theme: str, size: tuple[int, int]
) -> None:
    with sqlite3.connect(visual_database) as connection:
        project_id = connection.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()[0]
        entry_id = connection.execute(
            "SELECT de.id FROM daily_entries de JOIN users u ON u.id = de.user_id"
            " WHERE u.username = 'john' ORDER BY de.id LIMIT 1"
        ).fetchone()[0]
    page.set_viewport_size({"width": size[0], "height": size[1]})

    page.goto(f"{visual_server}/login", wait_until="networkidle")
    page.evaluate("theme => localStorage.setItem('dt-theme', theme)", theme)
    page.reload(wait_until="networkidle")
    _assert_visual(page, "login", theme, size)

    login(page, visual_server, "manager")
    for name, path in (
        ("dashboard", "/"),
        (
            "dashboard-empty",
            "/?personal_period=custom&personal_start_date=2020-01-01&personal_end_date=2020-01-02",
        ),
        ("team-dashboard", "/?team_period=7"),
        ("entries-week", "/entries?week=2026-11-16"),
        ("entry-new", "/entries/new?work_date=2026-11-30"),
        ("projects", "/projects"),
        ("project-progress", "/projects/progress"),
        ("project-report", f"/projects/progress?project_id={project_id}"),
        ("search-inspector", f"/search/activity?selected_entry={entry_id}"),
        ("project-capacity", "/projects/1?tab=capacity"),
        ("leaves-personal", "/leaves"),
        ("leaves-team-month", "/leaves/team?view=month&anchor=2026-12-14"),
        ("raid-risks", "/raid?tab=risks"),
    ):
        page.goto(f"{visual_server}{path}", wait_until="networkidle")
        _assert_visual(page, name, theme, size)
    sign_out(page)

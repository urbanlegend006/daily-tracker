import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.domain.errors import DomainError
from app.services import app_settings
from app.services.exports import DATASETS, cell, stream_csv
from tools.check_no_ai import scan, scan_text


def test_csv_escapes_commas_quotes_and_line_breaks() -> None:
    text = "".join(stream_csv(["a", "b"], [['x, "y"', "line1\nline2"], [Decimal("7.50"), None]]))
    assert text.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    assert rows == [["a", "b"], ['x, "y"', "line1\nline2"], ["7.5", ""]]


def test_csv_cells_are_stable() -> None:
    assert cell(date(2026, 11, 16)) == "2026-11-16"
    assert cell(Decimal("75.000")) == "75"
    assert cell(Decimal("NaN")) == ""
    assert cell(True) == "true"


def test_dataset_columns_are_documented() -> None:
    import re

    dictionary = (
        Path(__file__).resolve().parents[2] / "docs" / "csv-data-dictionary.md"
    ).read_text(encoding="utf-8")
    for key, dataset in DATASETS.items():
        assert f"`{key}`" in dictionary, key
        section = re.search(rf"## `{re.escape(key)}`.*?(?=\n## |\Z)", dictionary, re.S)
        assert section is not None, key
        documented_columns = re.findall(r"^\| `([^`]+)` \|", section.group(0), re.M)
        assert documented_columns == list(dataset.header), key


def test_setting_coercion_and_cross_checks() -> None:
    assert app_settings.coerce("productive_training", "yes") is True
    assert app_settings.coerce("working_weekdays", "4, 0,1") == [0, 1, 4]
    with pytest.raises(DomainError):
        app_settings.coerce("max_daily_hours", "30")
    with pytest.raises(DomainError):
        app_settings.coerce("hour_increment_minutes", "abc")
    values = app_settings.defaults()
    with pytest.raises(DomainError):
        app_settings.validate_combination({**values, "health_amber_lag_pp": 20})


def test_ai_check_flags_prohibited_usage() -> None:
    assert scan_text("requirements.txt", "fastapi==1\nopenai==1.0\n")[0].rule == "ai-dependency"
    assert scan_text("app/x.py", "from transformers import AutoModel\n")
    assert scan_text("app/x.js", 'fetch("https://api.openai.com/v1/chat")')
    assert scan_text(".env.example", "OPENAI_API_KEY=\n")
    assert scan_text("app/config.py", "ENABLE_AI = True\n")


def test_ai_check_ignores_database_models() -> None:
    source = (
        "from app.models import Project\nfrom sqlalchemy.orm import DeclarativeBase\n"
        "class Base(DeclarativeBase):\n    pass  # ORM model registry\n"
    )
    assert scan_text("app/models/__init__.py", source) == []


def test_repository_passes_ai_prohibition_check() -> None:
    findings = scan(Path(__file__).resolve().parents[2])
    assert findings == [], "\n".join(str(finding) for finding in findings)


def test_dependency_manifests_stay_in_sync() -> None:
    import tomllib

    root = Path(__file__).resolve().parents[2]
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    runtime_lines = [
        line.strip()
        for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    dev_lines = [
        line.strip()
        for line in (root / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith(("#", "-r"))
    ]
    assert sorted(runtime_lines) == sorted(pyproject["project"]["dependencies"])
    optional = pyproject["project"]["optional-dependencies"]
    assert sorted(dev_lines) == sorted([*optional["dev"], *optional["e2e"]])

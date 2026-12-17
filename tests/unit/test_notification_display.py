from __future__ import annotations

import pytest

from app.services.notifications import display_summary


@pytest.mark.parametrize(
    ("title", "summary", "expected"),
    [
        ("Demo Lead logged blocker: MES-CORE staging credentials pending", "", ""),
        ("Demo Lead logged blocker: MES-CORE staging credentials pending", None, ""),
        ("Demo Lead logged blocker: MES-CORE staging credentials pending", "   ", ""),
        (
            "Demo Lead logged blocker: MES-CORE staging credentials pending",
            "MES-CORE staging credentials pending",
            "",
        ),
        (
            "Demo Lead logged blocker: MES-CORE   staging credentials pending",
            "  MES-CORE staging credentials pending ",
            "",
        ),
        (
            "Demo Lead logged blocker: MES-CORE staging credentials pending",
            "MES-CORE STAGING CREDENTIALS PENDING",
            "",
        ),
        (
            "Team Manager commented on Daily Entry #1",
            "Please check the retry count.",
            "Please check the retry count.",
        ),
        (
            "Team Manager commented on Daily Entry #1",
            "Daily Entry #1 retry count",
            "Daily Entry #1 retry count",
        ),
        (None, "Standalone summary", "Standalone summary"),
    ],
)
def test_display_summary_hides_duplicate_text(
    title: str | None, summary: str | None, expected: str
) -> None:
    assert display_summary(title, summary) == expected

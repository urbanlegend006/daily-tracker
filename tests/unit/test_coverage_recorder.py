"""Render-tracking helper used by the template-coverage gate."""

from app import coverage


def test_record_and_list_templates() -> None:
    coverage.record_template("zz-coverage-test.html")
    coverage.record_template("zz-coverage-test.html")
    assert "zz-coverage-test.html" in coverage.rendered_templates()

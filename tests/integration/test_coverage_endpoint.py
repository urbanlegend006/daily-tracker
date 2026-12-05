"""Test-only template coverage endpoint."""

from tests.conftest import Env


def test_coverage_templates_endpoint(env: Env) -> None:
    env.login("john")
    env.client.get("/")
    response = env.client.get("/__coverage/templates")
    assert response.status_code == 200
    templates = response.json()["templates"]
    assert "dashboard.html" in templates


def test_coverage_endpoint_is_not_api(env: Env) -> None:
    # The endpoint is excluded from the UI route gate and the API surface.
    response = env.client.get("/__coverage/templates")
    assert response.status_code == 200
    assert isinstance(response.json()["templates"], list)

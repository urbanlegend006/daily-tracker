"""Lightweight render tracker used by the execution-based UI coverage gate.

`render()` records every template name it renders. A test-only endpoint exposes the
collected set so the browser run can write a template-coverage ledger. The endpoint is
registered only outside production (see `app.main`).
"""

from threading import Lock
from typing import Any

from jinja2 import BaseLoader

_RENDERED: set[str] = set()
_LOCK = Lock()


def record_template(name: str) -> None:
    with _LOCK:
        _RENDERED.add(name)


def rendered_templates() -> list[str]:
    with _LOCK:
        return sorted(_RENDERED)


class RecordingLoader(BaseLoader):
    """Delegate to the real loader but record every template Jinja loads.

    This captures `{% extends %}`, `{% include %}` and `{% from %}` targets, not just the
    template passed to `render()`.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def get_source(self, environment: Any, template: str) -> Any:
        record_template(template)
        return self._inner.get_source(environment, template)

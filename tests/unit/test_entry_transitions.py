from types import SimpleNamespace
from typing import Any, cast

import pytest

from app.domain.errors import DomainError
from app.models import DailyEntry
from app.permissions.catalog import PERMISSIONS
from app.permissions.policy import Access
from app.services.entry_transitions import TRANSITIONS, transition_entry


def test_owner_cannot_review_own_entry() -> None:
    access = cast(Access, SimpleNamespace(actor=SimpleNamespace(id=7)))
    entry = cast(DailyEntry, SimpleNamespace(user_id=7, status="submitted"))

    with pytest.raises(DomainError) as error:
        transition_entry(cast(Any, None), None, access, entry, action="review")

    assert error.value.status_code == 403
    assert error.value.code == "self_review_forbidden"


def test_transition_table_matches_lifecycle() -> None:
    assert TRANSITIONS["review"][:2] == (frozenset({"submitted"}), "reviewed")
    assert TRANSITIONS["return"][:2] == (frozenset({"submitted"}), "returned")
    assert TRANSITIONS["lock"][:2] == (frozenset({"reviewed"}), "locked")
    assert TRANSITIONS["unlock"][:2] == (frozenset({"reviewed", "locked"}), "returned")
    assert PERMISSIONS[TRANSITIONS["unlock"][2]][1] is True

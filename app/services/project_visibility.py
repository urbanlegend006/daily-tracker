"""Single source of truth for which projects a user may log time against.

Only Active, non-archived projects that are within the user's scope are loggable.
"""

from sqlalchemy import ColumnElement

from app.models import Project
from app.permissions.policy import Access


def active_visible_projects(access: Access) -> tuple[ColumnElement[bool], ...]:
    return (
        Project.status == "active",
        Project.archived_at.is_(None),
        access.project_condition(),
    )

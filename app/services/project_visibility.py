"""Single source of truth for which projects a user may log time against.

Only Active, non-archived projects that are within the user's scope are loggable. For
non-admin scopes, the project assignment must also cover the entry's work date so a
backdated entry still shows a project whose assignment has since ended.
"""

from collections.abc import Iterable
from datetime import date

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session

from app.models import Project, ProjectAssignment
from app.permissions.policy import Access


def active_visible_projects(access: Access) -> tuple[ColumnElement[bool], ...]:
    return (
        Project.status == "active",
        Project.archived_at.is_(None),
        access.project_condition(),
    )


def loggable_projects(
    session: Session,
    access: Access,
    work_date: date,
    include_ids: Iterable[int] = (),
) -> list[Project]:
    """Projects the actor may log against on ``work_date``.

    ``include_ids`` keeps projects already present on an edited entry visible even if
    their assignment has since ended or the project was archived.
    """
    include = {project_id for project_id in include_ids}
    if access.scopes.get("project.view") == "all":
        conditions: list[ColumnElement[bool]] = [*active_visible_projects(access)]
    else:
        assigned_ids = set(
            session.scalars(
                select(ProjectAssignment.project_id).where(
                    ProjectAssignment.user_id == access.actor.id,
                    ProjectAssignment.is_active.is_(True),
                    ProjectAssignment.start_date <= work_date,
                    or_(
                        ProjectAssignment.end_date.is_(None),
                        ProjectAssignment.end_date >= work_date,
                    ),
                )
            ).all()
        )
        allowed = assigned_ids | include
        conditions = [
            Project.status == "active",
            Project.archived_at.is_(None),
            Project.id.in_(allowed or {-1}),
        ]
    if include:
        conditions = [or_(and_(*conditions), Project.id.in_(include))]
    return list(session.scalars(select(Project).where(*conditions).order_by(Project.code)).all())

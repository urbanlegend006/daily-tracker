"""Shared comment creation route for entries, tasks, projects, follow-ups, and RAID items."""

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app.domain.errors import DomainError
from app.models import (
    ActionItem,
    Blocker,
    DailyEntry,
    Dependency,
    FailureFollowUp,
    Project,
    ProjectWorkEntry,
    Risk,
)
from app.routes.common import PageContext, flash, form_context, form_dict, redirect
from app.services import raid as raid_service
from app.services.comments_history import COMMENT_ENTITY_TYPES, add_comment

router = APIRouter()


def _safe_next(path: str | None) -> str:
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


def _authorize_comment_target(ctx: PageContext, entity_type: str, entity_id: int) -> None:
    if entity_type == "daily_entry":
        entry = ctx.session.get(DailyEntry, entity_id)
        if entry is None or entry.archived_at is not None:
            raise DomainError("not_found", "Comment target not found.", status_code=404)
        if not ctx.access.can_on_entry("entry.view", entry):
            raise DomainError(
                "forbidden", "You cannot access comments on this entry.", status_code=403
            )
        return
    if entity_type == "project_work_entry":
        work = ctx.session.get(ProjectWorkEntry, entity_id)
        if work is None or work.daily_entry is None or work.daily_entry.archived_at is not None:
            raise DomainError("not_found", "Comment target not found.", status_code=404)
        return
    if entity_type == "project":
        project = ctx.session.get(Project, entity_id)
        if project is None or project.archived_at is not None:
            raise DomainError("not_found", "Comment target not found.", status_code=404)
        if not ctx.access.can_on_project("project.view", project.id):
            raise DomainError("forbidden", "You cannot comment on this project.", status_code=403)
        return
    if entity_type == "followup":
        followup = ctx.session.get(FailureFollowUp, entity_id)
        if followup is None or followup.archived_at is not None:
            raise DomainError("not_found", "Comment target not found.", status_code=404)
        owners = {followup.created_by_id, followup.review_owner_id, followup.action_owner_id}
        can_view = (
            ctx.actor.id in owners
            or (
                followup.daily_entry is not None
                and ctx.access.can_on_entry("entry.view", followup.daily_entry)
            )
            or ctx.access.can_on_project("project.view", followup.project_id)
        )
        if not can_view:
            raise DomainError("forbidden", "You cannot comment on this follow-up.", status_code=403)
        return
    raid_models: dict[str, type[Any]] = {
        "risk": Risk,
        "blocker": Blocker,
        "dependency": Dependency,
        "action_item": ActionItem,
    }
    model = raid_models.get(entity_type)
    if model is None:  # pragma: no cover - every comment entity type is handled above
        raise DomainError("not_found", "Unknown comment target.", status_code=404)
    item = ctx.session.get(model, entity_id)
    if item is None or item.archived_at is not None:
        raise DomainError("not_found", "Comment target not found.", status_code=404)
    if not (
        ctx.access.can_on_project("project.view", item.project_id)
        or ctx.actor.id in raid_service.owners_of(item)
    ):
        raise DomainError("forbidden", "You cannot comment on this item.", status_code=403)


@router.post("/comments/{entity_type}/{entity_id}", name="entity_comment_add")
async def entity_comment_add(
    entity_type: str,
    entity_id: int,
    ctx: PageContext = Depends(form_context),
) -> Response:
    ctx.access.require("comment.create")
    if entity_type not in COMMENT_ENTITY_TYPES:
        raise DomainError("not_found", "Unknown comment target.", status_code=404)
    _authorize_comment_target(ctx, entity_type, entity_id)
    form = form_dict(await ctx.request.form())
    next_url = _safe_next(str(form.get("next") or ""))
    if "#" not in next_url:
        next_url += (
            f"#comments-work-{entity_id}" if entity_type == "project_work_entry" else "#comments"
        )
    parent_raw = str(form.get("parent_id") or "").strip()
    parent_id = int(parent_raw) if parent_raw.isdigit() else None
    try:
        add_comment(
            ctx.session,
            ctx.request,
            ctx.actor,
            entity_type,
            entity_id,
            str(form.get("body") or ""),
            parent_id=parent_id,
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "danger")
        return redirect(next_url)
    flash(ctx.request, "Reply posted." if parent_id else "Comment posted.")
    return redirect(next_url)

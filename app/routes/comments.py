"""Shared comment creation route for entries, tasks, projects, follow-ups, and RAID items."""

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app.domain.errors import DomainError
from app.routes.common import PageContext, flash, form_context, form_dict, redirect
from app.services.comments_history import COMMENT_ENTITY_TYPES, add_comment

router = APIRouter()


def _safe_next(path: str | None) -> str:
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path


@router.post("/comments/{entity_type}/{entity_id}", name="entity_comment_add")
async def entity_comment_add(
    entity_type: str,
    entity_id: int,
    ctx: PageContext = Depends(form_context),
) -> Response:
    ctx.access.require("comment.create")
    if entity_type not in COMMENT_ENTITY_TYPES:
        raise DomainError("not_found", "Unknown comment target.", status_code=404)
    form = form_dict(await ctx.request.form())
    next_url = _safe_next(str(form.get("next") or ""))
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

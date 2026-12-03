"""Notification bell dropdown, inbox, and read-state routes."""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from app.routes.common import (
    PageContext,
    flash,
    form_context,
    form_dict,
    page_context,
    redirect,
    render,
)
from app.services import notifications as notif_service

router = APIRouter()
PAGE_SIZE = 25

FILTER_LABELS: dict[str, str] = {
    "all": "All",
    "unread": "Unread",
    "comments": "Comments & replies",
    "feedback": "Follow-ups & risks/actions",
    "activity": "Entries, projects & requests",
}


def _safe_next(path: str | None) -> str:
    if not path or not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/notifications"
    return path


def _dropdown_response(ctx: PageContext, *, oob_badge: bool = False) -> Response:
    items, total = notif_service.list_notifications(ctx.session, ctx.actor.id, limit=15)
    unread = notif_service.unread_count(ctx.session, ctx.actor.id)
    return render(
        ctx,
        "partials/notifications_dropdown.html",
        {
            "notifications": items,
            "notifications_total": total,
            "unread_notification_count": unread,
            "oob_badge": oob_badge,
        },
    )


@router.get("/notifications/badge", name="notifications_badge")
def notifications_badge(ctx: PageContext = Depends(page_context)) -> Response:
    unread = notif_service.unread_count(ctx.session, ctx.actor.id)
    return render(
        ctx,
        "partials/notifications_badge.html",
        {"unread_notification_count": unread},
    )


@router.get("/notifications/dropdown", name="notifications_dropdown")
def notifications_dropdown(ctx: PageContext = Depends(page_context)) -> Response:
    return _dropdown_response(ctx, oob_badge=False)


@router.get("/notifications", name="notifications_inbox")
def notifications_inbox(
    filter_key: str = Query("all", alias="filter"),
    page: int = Query(1, ge=1),
    ctx: PageContext = Depends(page_context),
) -> Response:
    selected = filter_key if filter_key in FILTER_LABELS else "all"
    unread_only = selected == "unread"
    category = "all" if selected in {"all", "unread"} else selected
    offset = (page - 1) * PAGE_SIZE
    items, total = notif_service.list_notifications(
        ctx.session,
        ctx.actor.id,
        category=category,
        unread_only=unread_only,
        limit=PAGE_SIZE,
        offset=offset,
    )
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    return render(
        ctx,
        "notifications.html",
        {
            "notifications": items,
            "total": total,
            "page": page,
            "pages": pages,
            "selected_filter": selected,
            "filter_labels": FILTER_LABELS,
            "breadcrumbs": [("Notifications", None)],
        },
    )


@router.post("/notifications/{notification_id}/open", name="notification_open")
def notification_open(notification_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    item = notif_service.mark_read(ctx.session, ctx.actor.id, notification_id)
    ctx.session.commit()
    if item is None:
        return redirect("/notifications")
    return redirect(notif_service.sanitize_link_url(item.link_url))


@router.post("/notifications/{notification_id}/read", name="notification_mark_read")
async def notification_mark_read(
    notification_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    notif_service.mark_read(ctx.session, ctx.actor.id, notification_id)
    ctx.session.commit()
    if ctx.request.headers.get("hx-request") == "true":
        return _dropdown_response(ctx, oob_badge=True)
    form = form_dict(await ctx.request.form())
    return redirect(_safe_next(str(form.get("next") or "")))


@router.post("/notifications/read-all", name="notifications_mark_all_read")
async def notifications_mark_all_read(ctx: PageContext = Depends(form_context)) -> Response:
    updated = notif_service.mark_all_read(ctx.session, ctx.actor.id)
    ctx.session.commit()
    if (
        ctx.request.headers.get("hx-request") == "true"
        and ctx.request.headers.get("hx-target") == "notifications-dropdown-body"
    ):
        return _dropdown_response(ctx, oob_badge=True)
    if updated:
        flash(ctx.request, f"Marked {updated} notification{'s' if updated != 1 else ''} as read.")
    form = form_dict(await ctx.request.form())
    return redirect(_safe_next(str(form.get("next") or "")))

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, or_, select

from app.calculations.risk import risk_matrix
from app.domain.choices import TERMINAL
from app.domain.choices import label as choices_label
from app.domain.errors import DomainError
from app.models import (
    ActionItem,
    Blocker,
    Dependency,
    FailureFollowUp,
    Project,
    Risk,
    User,
)
from app.routes.common import (
    PageContext,
    checkbox,
    consume_form_token,
    error_context,
    flash,
    form_context,
    form_dict,
    issue_form_token,
    page_context,
    redirect,
    render,
    safe_page_int,
)
from app.schemas.common import parse
from app.schemas.raid import ActionInput, BlockerInput, DependencyInput, RiskInput
from app.services import app_settings, raid
from app.services.comments_history import list_comments, list_history
from app.services.search import Page
from app.utils.timeutil import local_today

router = APIRouter()
PAGE_SIZE = 25
KIND_META: dict[str, dict[str, Any]] = {
    "risks": {
        "title": "Risks",
        "singular": "risk",
        "model": Risk,
        "schema": RiskInput,
        "save": raid.save_risk,
        "entity": "risk",
        "due": "target_date",
        "status_kind": "risk_status",
    },
    "blockers": {
        "title": "Blockers",
        "singular": "blocker",
        "model": Blocker,
        "schema": BlockerInput,
        "save": raid.save_blocker,
        "entity": "blocker",
        "due": "target_resolution_date",
        "status_kind": "blocker_status",
    },
    "dependencies": {
        "title": "Dependencies",
        "singular": "dependency",
        "model": Dependency,
        "schema": DependencyInput,
        "save": raid.save_dependency,
        "entity": "dependency",
        "due": "required_by_date",
        "status_kind": "dependency_status",
    },
    "actions": {
        "title": "Action items",
        "singular": "action",
        "model": ActionItem,
        "schema": ActionInput,
        "save": raid.save_action,
        "entity": "action_item",
        "due": "due_date",
        "status_kind": "action_status",
    },
}
TERMINAL_KEY = {
    "risks": "risk",
    "blockers": "blocker",
    "dependencies": "dependency",
    "actions": "action",
}


def _meta(kind: str) -> dict[str, Any]:
    if kind not in KIND_META:
        raise DomainError("not_found", "Unknown item type.", status_code=404)
    return KIND_META[kind]


def _visible_projects(ctx: PageContext) -> list[Project]:
    return list(
        ctx.session.scalars(
            select(Project)
            .where(Project.archived_at.is_(None), ctx.access.project_condition())
            .order_by(Project.code)
        ).all()
    )


def _users(ctx: PageContext) -> list[User]:
    return list(
        ctx.session.scalars(
            select(User)
            .where(User.is_active.is_(True), User.is_system.is_(False))
            .order_by(User.display_name)
        ).all()
    )


def _cell_filter(value: str | None) -> int | None:
    if value and value.isdigit():
        parsed = int(value)
        if 1 <= parsed <= 5:
            return parsed
    return None


@router.get("/raid", name="raid")
def raid_page(ctx: PageContext = Depends(page_context)) -> Response:
    if not (ctx.access.can("raid.create") or ctx.access.can("raid.manage")):
        ctx.access.require("raid.create")
    params = ctx.request.query_params
    kind = params.get("tab", "risks")
    meta = _meta(kind)
    model = meta["model"]
    today = local_today()
    base_conditions = [
        model.archived_at.is_not(None)
        if params.get("archived") == "yes"
        else model.archived_at.is_(None),
        ctx.access.project_condition(),
    ]
    mine = params.get("mine") == "yes"
    if mine:
        base_conditions.append(
            or_(model.owner_id == ctx.actor.id, model.created_by_id == ctx.actor.id)
        )
    project_id = params.get("project_id")
    if project_id and project_id.isdigit():
        base_conditions.append(model.project_id == int(project_id))
    status = params.get("status")
    if status:
        base_conditions.append(model.status == status)
    due_column = getattr(model, meta["due"])
    if params.get("overdue") == "yes":
        base_conditions.extend(
            [due_column < today, model.status.not_in(TERMINAL[TERMINAL_KEY[kind]])]
        )
    if params.get("open") != "no":
        base_conditions.append(model.status.not_in(TERMINAL[TERMINAL_KEY[kind]]))
    statement = select(model).join(Project, Project.id == model.project_id).where(*base_conditions)
    probability_filter = _cell_filter(params.get("probability")) if kind == "risks" else None
    impact_filter = _cell_filter(params.get("impact")) if kind == "risks" else None
    # Probability and impact form one atomic matrix filter. A partial or invalid
    # pair is ignored completely so the visible filter state always matches data.
    if probability_filter is None or impact_filter is None:
        probability_filter = None
        impact_filter = None
    if kind == "risks" and probability_filter is not None and impact_filter is not None:
        statement = statement.where(
            Risk.probability == probability_filter, Risk.impact == impact_filter
        )
    page_number = safe_page_int(params.get("page"))
    total = ctx.session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    order = model.risk_score.desc() if kind == "risks" else due_column.asc()
    items = ctx.session.scalars(
        statement.order_by(order, model.id).limit(PAGE_SIZE).offset((page_number - 1) * PAGE_SIZE)
    ).all()

    def query(**overrides: Any) -> dict[str, Any]:
        values = dict(params)
        values.update({key: value for key, value in overrides.items()})
        return {key: value for key, value in values.items() if value not in ("", None)}

    visible_projects = _visible_projects(ctx)
    context: dict[str, Any] = {
        "kind": kind,
        "meta": meta,
        "kinds": KIND_META,
        "query": dict(params),
        "page": Page(list(items), int(total), page_number, PAGE_SIZE),
        "params": query,
        "projects": visible_projects,
        "user_names": {u.id: u.display_name for u in _users(ctx)},
        "project_codes": {p.id: p.code for p in visible_projects},
        "breadcrumbs": [("Risks and Actions", None)],
    }
    if kind == "risks":
        settings = app_settings.load(ctx.session)
        bands = {
            "low_max": int(settings.risk_band_low_max),
            "medium_max": int(settings.risk_band_medium_max),
            "high_max": int(settings.risk_band_high_max),
        }
        # The matrix and top-risk summary share every non-cell filter with the
        # table (access, project, owner, status, open/archived, overdue) but
        # intentionally ignore only the selected probability/impact cell.
        counts = dict(
            ((p, i), n)
            for p, i, n in ctx.session.execute(
                select(Risk.probability, Risk.impact, func.count(Risk.id))
                .join(Project, Project.id == Risk.project_id)
                .where(*base_conditions)
                .group_by(Risk.probability, Risk.impact)
            ).all()
        )
        top_risks = ctx.session.scalars(
            select(Risk)
            .join(Project, Project.id == Risk.project_id)
            .where(*base_conditions)
            .order_by(Risk.risk_score.desc(), Risk.id)
            .limit(5)
        ).all()
        context["matrix"] = risk_matrix(**bands)
        context["matrix_counts"] = counts
        context["matrix_top_risks"] = list(top_risks)
        context["matrix_scope_label"] = (
            "Open risks in scope"
            if params.get("open") != "no" and params.get("archived") != "yes"
            else "Risks in scope"
        )
        context["bands"] = bands
        context["probability_filter"] = probability_filter
        context["impact_filter"] = impact_filter
        context["active_matrix_filter"] = (
            probability_filter is not None and impact_filter is not None
        )
    active_chips: list[tuple[str, str, str]] = []
    if project_id and project_id.isdigit():
        project = next((p for p in visible_projects if p.id == int(project_id)), None)
        if project is not None:
            active_chips.append(("project_id", "Project", project.code))
    if status:
        active_chips.append(("status", "Status", choices_label(meta["status_kind"], status)))
    if mine:
        active_chips.append(("mine", "Assigned", "Me"))
    if params.get("overdue") == "yes":
        active_chips.append(("overdue", "Overdue", "Only"))
    if params.get("open") == "no":
        active_chips.append(("open", "Include", "Closed"))
    if params.get("archived") == "yes":
        active_chips.append(("archived", "Archived", "Only"))
    context["active_chips"] = active_chips
    return render(ctx, "raid.html", context)


def _link_options(ctx: PageContext, project_id: int | None) -> list[tuple[str, str]]:
    if not project_id or not ctx.access.can_on_project("project.view", project_id):
        return []
    options: list[tuple[str, str]] = []
    sources: tuple[tuple[str, Any, Any], ...] = (
        ("risk", Risk, lambda x: x.title),
        ("blocker", Blocker, lambda x: x.title),
        ("dependency", Dependency, lambda x: x.description[:60]),
        ("followup", FailureFollowUp, lambda x: x.failure_summary[:60]),
    )
    for prefix, model, text in sources:
        for item in ctx.session.scalars(
            select(model).where(model.project_id == project_id, model.archived_at.is_(None))
        ).all():
            options.append((f"{prefix}:{item.id}", f"{prefix.capitalize()}: {text(item)}"))
    return options


def _form_page(
    ctx: PageContext,
    kind: str,
    form: dict[str, Any],
    item: Any = None,
    errors: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    meta = _meta(kind)
    project_id = form.get("project_id")
    project_id = int(project_id) if project_id and str(project_id).isdigit() else None
    project_obj = (
        ctx.session.get(Project, item.project_id if item else project_id)
        if (item or project_id)
        else None
    )
    source_entry = None
    entry_id = (
        item.daily_entry_id
        if item and hasattr(item, "daily_entry_id")
        else form.get("daily_entry_id")
    )
    if entry_id and str(entry_id).isdigit():
        from app.models import DailyEntry

        source_entry = ctx.session.get(DailyEntry, int(entry_id))
    settings = app_settings.load(ctx.session)
    return render(
        ctx,
        "raid_form.html",
        {
            "kind": kind,
            "meta": meta,
            "form": form,
            "item": item,
            "project_obj": project_obj,
            "source_entry": source_entry,
            "projects": _visible_projects(ctx),
            "users": _users(ctx),
            "link_options": _link_options(ctx, project_id),
            "linked_actions": raid.linked_actions(ctx.session, kind=kind, item_id=item.id)
            if item and kind in {"risks", "blockers", "dependencies"}
            else [],
            "parent_link": raid.action_link_summary(ctx.session, item)
            if item and kind == "actions"
            else None,
            "form_token": issue_form_token(ctx.session, ctx.actor, f"raid-{kind}")
            if not item
            else "",
            "can_archive": item is not None and _can_manage(ctx, item),
            "can_create_action": ctx.access.can("raid.create"),
            "risk_bands": {
                "low": int(settings.risk_band_low_max),
                "medium": int(settings.risk_band_medium_max),
                "high": int(settings.risk_band_high_max),
            },
            "can_comment": ctx.access.can("comment.create"),
            "item_comments": list_comments(ctx.session, meta["entity"], item.id) if item else [],
            "history": list_history(ctx.session, meta["entity"], item.id) if item else [],
            "breadcrumbs": [
                ("Risks and Actions", f"/raid?tab={kind}"),
                (f"Edit {meta['singular']}" if item else f"New {meta['singular']}", None),
            ],
            **(errors or {}),
        },
        status_code=status_code,
    )


@router.get("/raid/partials/action-links", name="raid_action_links")
def raid_action_links(ctx: PageContext = Depends(page_context)) -> Response:
    if not (ctx.access.can("raid.create") or ctx.access.can("raid.manage")):
        ctx.access.require("raid.create")
    raw_pid = ctx.request.query_params.get("project_id", "")
    project_id = int(raw_pid) if raw_pid.isdigit() else None
    if project_id is not None and not ctx.access.can_on_project("project.view", project_id):
        raise DomainError("forbidden", "You cannot access items for this project.", status_code=403)
    return render(
        ctx,
        "partials/raid_action_links.html",
        {"link_options": _link_options(ctx, project_id), "form": {}, "field_errors": {}},
    )


def _can_manage(ctx: PageContext, item: Any) -> bool:
    return ctx.access.can_on_owned("raid.manage", item.project_id, raid.owners_of(item))


def _require_create(ctx: PageContext, project_id: Any) -> None:
    ctx.access.require("raid.create")
    if (
        project_id
        and str(project_id).isdigit()
        and not ctx.access.can_on_project("raid.create", int(project_id))
    ):
        raise DomainError(
            "project_out_of_scope",
            "You cannot add items to this project.",
            field="project_id",
            status_code=403,
        )


@router.get("/raid/new", name="raid_new")
def raid_new(ctx: PageContext = Depends(page_context)) -> Response:
    params = ctx.request.query_params
    kind = params.get("kind", "risks")
    _require_create(ctx, params.get("project_id"))
    today = local_today().isoformat()
    form: dict[str, Any] = {
        "project_id": params.get("project_id") or "",
        "daily_entry_id": params.get("daily_entry_id") or "",
        "work_entry_id": params.get("work_entry_id") or "",
        "link": params.get("link") or "",
        "identified_date": today,
        "assigned_date": today,
        "owner_id": ctx.actor.id,
        "status": "open",
        "probability": 3,
        "impact": 3,
        "severity": "medium",
        "priority": "medium",
    }
    return _form_page(ctx, kind, form)


def _form_values(form: dict[str, Any], kind: str) -> dict[str, Any]:
    if kind == "dependencies":
        form["is_external"] = checkbox(form, "is_external")
    return form


@router.post("/raid/{kind}", name="raid_create")
async def raid_create(kind: str, ctx: PageContext = Depends(form_context)) -> Response:
    meta = _meta(kind)
    raw = await ctx.request.form()
    form = _form_values(form_dict(raw), kind)
    try:
        _require_create(ctx, form.get("project_id"))
        consume_form_token(ctx.session, ctx.actor, raw.get("form_token"), f"raid-{kind}")
        item = meta["save"](ctx.session, ctx.request, ctx.actor, parse(meta["schema"], form))
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        if error.code == "duplicate_submission":
            flash(ctx.request, error.message, "warning")
            return redirect(f"/raid?tab={kind}")
        return _form_page(
            ctx, kind, form, errors=error_context(error), status_code=error.status_code
        )
    flash(ctx.request, f"{meta['singular'].capitalize()} created.")
    return redirect(f"/raid/{kind}/{item.id}")


def _load(ctx: PageContext, kind: str, item_id: int) -> Any:
    meta = _meta(kind)
    item = ctx.session.get(meta["model"], item_id)
    if item is None or (
        not ctx.access.can_on_project("project.view", item.project_id)
        and ctx.actor.id not in raid.owners_of(item)
    ):
        raise DomainError("not_found", "Item not found.", status_code=404)
    return item


def _values(item: Any, kind: str) -> dict[str, Any]:
    columns = [c.name for c in item.__table__.columns if c.name not in {"created_at", "updated_at"}]
    values = {name: getattr(item, name) for name in columns}
    if kind == "actions":
        for prefix, column in (
            ("risk", "risk_id"),
            ("blocker", "blocker_id"),
            ("followup", "followup_id"),
            ("dependency", "dependency_id"),
        ):
            if getattr(item, column):
                values["link"] = f"{prefix}:{getattr(item, column)}"
    return values


@router.get("/raid/{kind}/{item_id}", name="raid_detail")
def raid_detail(kind: str, item_id: int, ctx: PageContext = Depends(page_context)) -> Response:
    item = _load(ctx, kind, item_id)
    if not _can_manage(ctx, item):
        meta = _meta(kind)
        project_obj = ctx.session.get(Project, item.project_id)
        source_entry = None
        if getattr(item, "daily_entry_id", None):
            from app.models import DailyEntry

            source_entry = ctx.session.get(DailyEntry, item.daily_entry_id)
        return render(
            ctx,
            "raid_view.html",
            {
                "kind": kind,
                "meta": meta,
                "item": item,
                "project_obj": project_obj,
                "source_entry": source_entry,
                "linked_actions": raid.linked_actions(ctx.session, kind=kind, item_id=item.id)
                if kind in {"risks", "blockers", "dependencies"}
                else [],
                "parent_link": raid.action_link_summary(ctx.session, item)
                if kind == "actions"
                else None,
                "user_names": {u.id: u.display_name for u in _users(ctx)},
                "can_comment": ctx.access.can("comment.create"),
                "item_comments": list_comments(ctx.session, meta["entity"], item.id),
                "history": list_history(ctx.session, meta["entity"], item.id),
                "breadcrumbs": [("Risks and Actions", f"/raid?tab={kind}"), (f"#{item.id}", None)],
            },
        )
    return _form_page(ctx, kind, _values(item, kind), item)


@router.post("/raid/{kind}/{item_id}", name="raid_update")
async def raid_update(
    kind: str, item_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    meta = _meta(kind)
    item = _load(ctx, kind, item_id)
    if not _can_manage(ctx, item):
        raise DomainError("forbidden", "You cannot edit this item.", status_code=403)
    form = _form_values(form_dict(await ctx.request.form()), kind)
    try:
        if str(form.get("project_id")) != str(item.project_id):
            raise DomainError(
                "project_change", "Items cannot move between projects.", field="project_id"
            )
        meta["save"](ctx.session, ctx.request, ctx.actor, parse(meta["schema"], form), item)
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _form_page(ctx, kind, form, item, error_context(error), error.status_code)
    flash(ctx.request, f"{meta['singular'].capitalize()} updated.")
    return redirect(f"/raid/{kind}/{item_id}")


@router.post("/raid/{kind}/{item_id}/archive", name="raid_archive")
async def raid_archive(
    kind: str, item_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    meta = _meta(kind)
    item = _load(ctx, kind, item_id)
    if not _can_manage(ctx, item):
        raise DomainError("forbidden", "You cannot archive this item.", status_code=403)
    form = form_dict(await ctx.request.form())
    archived = form.get("archived", "yes") == "yes"
    raid.set_archived(ctx.session, ctx.request, ctx.actor, item, meta["entity"], archived)
    ctx.session.commit()
    flash(ctx.request, "Archived." if archived else "Restored.")
    return redirect(f"/raid?tab={kind}")

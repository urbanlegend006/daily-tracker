import json
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calculations.capacity import ratio_pct
from app.calculations.rates import metric_rates
from app.calculations.summaries import DailySummaryInput, daily_summary
from app.domain.errors import DomainError, FieldError
from app.models import (
    ActionItem,
    Blocker,
    DailyEntry,
    Dependency,
    Project,
    ProjectMilestone,
    ProjectPhase,
    Risk,
    Team,
    User,
)
from app.routes.common import (
    PageContext,
    consume_form_token,
    error_context,
    flash,
    flash_warnings,
    form_context,
    issue_form_token,
    page_context,
    redirect,
    render,
    safe_page_int,
)
from app.schemas.entries import COUNT_FIELDS, parse_entry
from app.services import app_settings
from app.services.comments_history import list_comments, list_comments_bulk, list_history
from app.services.daily_entries import (
    copy_entry,
    discard_entry,
    entry_to_form,
    load_entry,
    save_entry,
    validate_entry,
)
from app.services.entry_transitions import allowed_actions, transition_entry
from app.services.followups import followups_for_entry
from app.services.lookups import active_activity_types, active_testing_categories
from app.services.search import Page
from app.utils.timeutil import local_today

router = APIRouter()
PAGE_SIZE = 20


def _team_for(session: Session, actor: User) -> Team:
    team = next(
        (
            assignment.team
            for assignment in sorted(actor.team_assignments, key=lambda a: not a.is_primary)
            if assignment.end_date is None and assignment.team.is_active
        ),
        None,
    )
    if team is None:
        team = session.scalar(select(Team).where(Team.is_active.is_(True)).order_by(Team.id))
    if team is None:
        raise DomainError("team_required", "You are not a member of an active team.")
    return team


def _form_options(ctx: PageContext) -> dict[str, Any]:
    session = ctx.session
    projects = list(
        session.scalars(
            select(Project)
            .where(
                Project.status.in_(("onboarding", "active", "on_hold")),
                Project.archived_at.is_(None),
            )
            .order_by(Project.code)
        ).all()
    )
    project_ids = [project.id for project in projects] or [-1]
    visible_project_ids = list(
        session.scalars(
            select(Project.id).where(Project.id.in_(project_ids), ctx.access.project_condition())
        ).all()
    ) or [-1]
    phases = session.scalars(
        select(ProjectPhase)
        .where(ProjectPhase.project_id.in_(visible_project_ids))
        .order_by(ProjectPhase.project_id, ProjectPhase.sequence)
    ).all()
    phase_map: dict[int, list[dict[str, Any]]] = {}
    for phase in phases:
        phase_map.setdefault(phase.project_id, []).append({"id": phase.id, "name": phase.name})
    milestones = session.scalars(
        select(ProjectMilestone)
        .where(
            ProjectMilestone.project_id.in_(visible_project_ids),
            ProjectMilestone.archived_at.is_(None),
        )
        .order_by(ProjectMilestone.project_id, ProjectMilestone.planned_completion_date)
    ).all()
    milestone_map: dict[int, list[dict[str, Any]]] = {}
    for ms in milestones:
        milestone_map.setdefault(ms.project_id, []).append({"id": ms.id, "name": ms.name})
    activity_types = active_activity_types(session)
    categories = active_testing_categories(session)
    settings = app_settings.load(session)
    return {
        "projects": projects,
        "options_json": {
            "projects": [
                {"id": p.id, "label": f"{p.code} — {p.name}", "status": p.status} for p in projects
            ],
            "phases": phase_map,
            "milestones": milestone_map,
            "activityTypes": [
                {"id": a.id, "label": a.label, "testing": a.is_testing} for a in activity_types
            ],
            "categories": [{"id": c.id, "label": c.label} for c in categories],
            "workStatuses": [list(item) for item in _choices("WORK_STATUSES")],
            "executionTypes": [list(item) for item in _choices("EXECUTION_TYPES")],
            "severities": [list(item) for item in _choices("SEVERITIES")],
            "countFields": list(COUNT_FIELDS),
            "step": settings.increment_min / 60,
        },
        "increment_hours": settings.increment_min / 60,
        "standard_hours": settings.standard_workday_hours,
    }


def _choices(name: str) -> Any:
    from app.domain import choices

    return getattr(choices, name)


def _form_page(
    ctx: PageContext,
    *,
    form: dict[str, Any],
    entry: DailyEntry | None,
    errors: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    context = {
        **_form_options(ctx),
        "form": form,
        "entry": entry,
        "form_token": issue_form_token(ctx.session, ctx.actor, "entry") if entry is None else "",
        "recent_entries": ctx.session.scalars(
            select(DailyEntry)
            .where(DailyEntry.user_id == ctx.actor.id, DailyEntry.archived_at.is_(None))
            .order_by(DailyEntry.work_date.desc())
            .limit(10)
        ).all(),
        "breadcrumbs": [
            ("My Daily Activity", "/entries"),
            ("Edit entry" if entry else "New daily entry", None),
        ],
        **(errors or {}),
    }
    return render(ctx, "entry_form.html", context, status_code=status_code)


def _posted_data(form: Any) -> dict[str, Any]:
    names = (
        "work_date",
        "job_function",
        "standard_capacity_hours",
        "leave_hours",
        "holiday_hours",
        "training_hours",
        "meeting_hours",
        "admin_hours",
        "support_hours",
        "other_hours",
        "day_status",
        "general_notes",
        "overtime_explanation",
    )
    data: dict[str, Any] = {name: form.get(name) for name in names}
    for name in names:
        if name.endswith("_hours") and data[name] in (None, ""):
            data[name] = "0"
    version = form.get("version")
    data["version"] = int(version) if version and str(version).isdigit() else None
    try:
        works = json.loads(str(form.get("works_json") or "[]"))
    except json.JSONDecodeError as error:
        raise DomainError("invalid_works", "The project-work data could not be read.") from error
    data["works"] = works if isinstance(works, list) else []
    return data


@router.get("/entries", name="entries")
def entries_page(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("entry.create")
    status = ctx.request.query_params.get("status") or None
    page_number = safe_page_int(ctx.request.query_params.get("page"))
    statement = select(DailyEntry).where(
        DailyEntry.user_id == ctx.actor.id, DailyEntry.archived_at.is_(None)
    )
    if status:
        statement = statement.where(DailyEntry.status == status)
    total = ctx.session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    entries = ctx.session.scalars(
        statement.order_by(DailyEntry.work_date.desc())
        .limit(PAGE_SIZE)
        .offset((page_number - 1) * PAGE_SIZE)
    ).all()
    page = Page(list(entries), int(total), page_number, PAGE_SIZE)

    def params(**overrides: Any) -> dict[str, Any]:
        values = {"status": status or "", "page": page_number}
        values.update(overrides)
        return {key: value for key, value in values.items() if value not in ("", None)}

    return render(
        ctx,
        "entries.html",
        {
            "page": page,
            "status": status,
            "params": params,
            "breadcrumbs": [("My Daily Activity", None)],
        },
    )


@router.get("/entries/new", name="entry_new")
def entry_new(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("entry.create")
    params = ctx.request.query_params
    settings = app_settings.load(ctx.session)
    form: dict[str, Any] = {
        "work_date": params.get("work_date") or local_today().isoformat(),
        "job_function": ctx.actor.job_title or "Engineer",
        "standard_capacity_hours": f"{(ctx.actor.standard_daily_hours_min or 0) / 60:g}"
        if ctx.actor.standard_daily_hours_min
        else f"{settings.standard_workday_hours:g}",
        "day_status": "completed_as_planned",
        "works": [],
    }
    existing = ctx.session.scalar(
        select(DailyEntry.id).where(
            DailyEntry.user_id == ctx.actor.id,
            DailyEntry.work_date == form["work_date"],
            DailyEntry.archived_at.is_(None),
        )
    )
    if existing is not None:
        flash(ctx.request, "An entry already exists for that date; opening it.", "info")
        return redirect(f"/entries/{existing}")
    return _form_page(ctx, form=form, entry=None)


@router.post("/entries", name="entry_create")
async def entry_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("entry.create")
    raw = await ctx.request.form()
    submit = raw.get("intent") == "submit"
    if submit:
        ctx.access.require("entry.submit")
    data: dict[str, Any] = {}
    try:
        data = _posted_data(raw)
        consume_form_token(ctx.session, ctx.actor, raw.get("form_token"), "entry")
        payload = parse_entry(data)
        team = _team_for(ctx.session, ctx.actor)
        result = save_entry(ctx.session, ctx.request, ctx.actor, team.id, payload, submit=submit)
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        if error.code == "duplicate_daily_entry":
            flash(ctx.request, "An entry already exists for that date; opening it.", "info")
            return redirect(f"/entries/{error.extra['entry_id']}")
        if error.code == "duplicate_submission":
            flash(ctx.request, error.message, "warning")
            return redirect("/entries")
        return _form_page(
            ctx,
            form=data or {"works": []},
            entry=None,
            errors=error_context(error),
            status_code=error.status_code,
        )
    flash(ctx.request, "Entry submitted." if submit else "Draft saved.")
    flash_warnings(ctx.request, result.warnings)
    return redirect(f"/entries/{result.entry.id}")


@router.post("/entries/copy", name="entry_copy")
async def entry_copy(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("entry.create")
    raw = await ctx.request.form()
    source_raw = str(raw.get("source_id") or "").strip()
    if not source_raw.isdigit():
        raise DomainError("not_found", "Entry not found.", status_code=404)
    source = load_entry(ctx.session, int(source_raw))
    if not ctx.access.can_on_entry("entry.view", source):
        raise DomainError("forbidden", "You cannot copy this entry.", status_code=403)
    try:
        team = _team_for(ctx.session, ctx.actor)
        entry = copy_entry(
            ctx.session,
            ctx.request,
            ctx.actor,
            source,
            raw.get("work_date") or local_today().isoformat(),
            team.id,
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        if error.code == "duplicate_daily_entry":
            flash(ctx.request, "An entry already exists for that date; opening it.", "info")
            return redirect(f"/entries/{error.extra['entry_id']}")
        flash(ctx.request, error.message, "error")
        return redirect("/entries/new")
    flash(
        ctx.request,
        "Copied into a new Draft. Hours, counts and statuses were reset — review every value "
        "before submitting.",
        "info",
    )
    return redirect(f"/entries/{entry.id}/edit")


@router.post("/entries/partials/totals", name="entry_totals")
async def entry_totals(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("entry.create")
    raw = await ctx.request.form()
    settings = app_settings.load(ctx.session)
    context: dict[str, Any] = {"totals": None, "warnings": [], "problems": [], "groups": []}
    entry = None
    entry_id = raw.get("entry_id")
    if entry_id and str(entry_id).isdigit():
        entry = load_entry(ctx.session, int(str(entry_id)))
        if entry.user_id != ctx.actor.id and not ctx.access.can_on_entry("entry.edit", entry):
            raise DomainError("forbidden", "You cannot access this entry.", status_code=403)
    try:
        payload = parse_entry(_posted_data(raw))
        check, totals = validate_entry(
            ctx.session, ctx.actor, payload, submit=True, settings=settings, entry=entry
        )
        context["totals"] = totals
        context["utilization"] = ratio_pct(totals.productive_min, totals.available_min)
        context["allocation"] = ratio_pct(totals.project_min, totals.available_min)
        context["warnings"] = check.warnings
        context["problems"] = check.errors
        executed = passed = failed = 0
        for index, work in enumerate(payload.works):
            for m_index, metric in enumerate(work.metrics):
                counts = {name: getattr(metric, name) for name in COUNT_FIELDS}
                executed += metric.executed
                passed += metric.passed
                failed += metric.failed
                context["groups"].append(
                    {
                        "work": index + 1,
                        "group": m_index + 1,
                        "title": work.title,
                        "rates": metric_rates(counts),
                        "executed": metric.executed,
                    }
                )
        context["tests"] = {"executed": executed, "passed": passed, "failed": failed}
    except DomainError as error:
        context["problems"] = error.details or [FieldError(error.code, error.message)]
        context["totals"] = None
    except (ValueError, ArithmeticError):
        context["problems"] = [FieldError("invalid", "Some values are not valid numbers.")]
    return render(ctx, "partials/entry_totals.html", context)


@router.get("/entries/{entry_id}", name="entry_detail")
def entry_detail(entry_id: int, ctx: PageContext = Depends(page_context)) -> Response:
    entry = load_entry(ctx.session, entry_id)
    can_view_entry = ctx.access.can_on_entry("entry.view", entry)
    if not (can_view_entry or ctx.access.can("comment.create")):
        raise DomainError("forbidden", "You cannot view this entry.", status_code=403)
    settings = app_settings.load(ctx.session)
    followups = followups_for_entry(ctx.session, entry.id)
    if not can_view_entry:
        followups = [
            f
            for f in followups
            if ctx.actor.id in {f.created_by_id, f.review_owner_id, f.action_owner_id}
            or ctx.access.can_on_project("project.view", f.project_id)
        ]
    metric_rows = {
        metric.id: metric_rates({name: getattr(metric, name) for name in COUNT_FIELDS})
        for work in entry.works
        for metric in work.metrics
    }
    actions = allowed_actions(ctx.access, entry)
    summary = daily_summary(
        DailySummaryInput(
            engineer=entry.user.display_name,
            work_date=entry.work_date,
            project_minutes=entry.calc_project_min,
            project_count=len({work.project_id for work in entry.works if work.hours_min}),
            executed=sum(m.executed for w in entry.works for m in w.metrics),
            passed=sum(m.passed for w in entry.works for m in w.metrics),
            failed=sum(m.failed for w in entry.works for m in w.metrics),
            pending_lead_followups=sum(1 for f in followups if f.review_status == "review"),
            on_leave=entry.day_status == "on_leave",
        )
    )
    tab = ctx.request.query_params.get("tab", "overview")
    if tab not in {"overview", "history"}:
        tab = "overview"
    work_ids = [w.id for w in entry.works]
    entry_comments = list_comments(ctx.session, "daily_entry", entry.id)
    work_comments = list_comments_bulk(ctx.session, "project_work_entry", work_ids)
    linked_blockers = list(
        ctx.session.scalars(
            select(Blocker)
            .where(Blocker.daily_entry_id == entry.id, Blocker.archived_at.is_(None))
            .order_by(Blocker.id.desc())
        ).all()
    )
    linked_risks = list(
        ctx.session.scalars(
            select(Risk)
            .where(Risk.daily_entry_id == entry.id, Risk.archived_at.is_(None))
            .order_by(Risk.id.desc())
        ).all()
    )
    linked_dependencies = list(
        ctx.session.scalars(
            select(Dependency)
            .where(Dependency.daily_entry_id == entry.id, Dependency.archived_at.is_(None))
            .order_by(Dependency.id.desc())
        ).all()
    )
    linked_actions = list(
        ctx.session.scalars(
            select(ActionItem)
            .where(ActionItem.daily_entry_id == entry.id, ActionItem.archived_at.is_(None))
            .order_by(ActionItem.id.desc())
        ).all()
    )
    if not can_view_entry:
        linked_blockers = [
            b for b in linked_blockers if ctx.access.can_on_project("project.view", b.project_id)
        ]
        linked_risks = [
            r for r in linked_risks if ctx.access.can_on_project("project.view", r.project_id)
        ]
        linked_dependencies = [
            d
            for d in linked_dependencies
            if ctx.access.can_on_project("project.view", d.project_id)
        ]
        linked_actions = [
            a for a in linked_actions if ctx.access.can_on_project("project.view", a.project_id)
        ]
    history = (
        list_history(
            ctx.session,
            "daily_entry",
            entry.id,
            extra_targets=[("project_work_entry", wid) for wid in work_ids],
        )
        if can_view_entry
        else []
    )
    return render(
        ctx,
        "entry_detail.html",
        {
            "entry": entry,
            "tab": tab,
            "summary": summary,
            "followups": followups,
            "linked_blockers": linked_blockers,
            "linked_risks": linked_risks,
            "linked_dependencies": linked_dependencies,
            "linked_actions": linked_actions,
            "rates": metric_rows,
            "utilization": ratio_pct(entry.calc_productive_min, entry.calc_available_min),
            "allocation": ratio_pct(entry.calc_project_min, entry.calc_available_min),
            "actions": actions,
            "is_owner": entry.user_id == ctx.actor.id,
            "can_edit": ctx.access.can_on_entry("entry.edit", entry),
            "can_followup": ctx.access.can("followup.create"),
            "can_raid": ctx.access.can("raid.create"),
            "can_comment": ctx.access.can("comment.create"),
            "entry_comments": entry_comments,
            "work_comments": work_comments,
            "history": history,
            "settings_values": settings,
            "breadcrumbs": [
                (
                    "My Daily Activity" if entry.user_id == ctx.actor.id else "Activity Search",
                    "/entries" if entry.user_id == ctx.actor.id else "/search/activity",
                ),
                (f"{entry.user.display_name} · {entry.work_date:%d %b %Y}", None),
            ],
        },
    )


@router.get("/entries/{entry_id}/edit", name="entry_edit")
def entry_edit(entry_id: int, ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("entry.edit")
    entry = load_entry(ctx.session, entry_id)
    if not ctx.access.can_on_entry("entry.edit", entry):
        raise DomainError(
            "entry_not_editable",
            "You do not have permission to edit this entry.",
            status_code=403,
        )
    return _form_page(ctx, form=entry_to_form(entry), entry=entry)


@router.post("/entries/{entry_id}", name="entry_update")
async def entry_update(entry_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("entry.edit")
    raw = await ctx.request.form()
    submit = raw.get("intent") == "submit"
    if submit:
        ctx.access.require("entry.submit")
    entry = load_entry(ctx.session, entry_id)
    can_edit = ctx.access.can_on_entry("entry.edit", entry)
    data: dict[str, Any] = {}
    try:
        data = _posted_data(raw)
        payload = parse_entry(data)
        result = save_entry(
            ctx.session,
            ctx.request,
            ctx.actor,
            entry.team_id,
            payload,
            submit=submit,
            entry=entry,
            allow_non_owner=can_edit,
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        if error.status_code == 409 and error.code in {"conflict", "entry_not_editable"}:
            flash(ctx.request, error.message, "error")
            return redirect(f"/entries/{entry_id}")
        entry = load_entry(ctx.session, entry_id)
        return _form_page(
            ctx,
            form=data or entry_to_form(entry),
            entry=entry,
            errors=error_context(error),
            status_code=error.status_code,
        )
    flash(ctx.request, "Entry submitted." if submit else "Draft saved.")
    flash_warnings(ctx.request, result.warnings)
    return redirect(f"/entries/{entry_id}")


@router.post("/entries/{entry_id}/transition", name="entry_transition")
async def entry_transition(entry_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    raw = await ctx.request.form()
    entry = load_entry(ctx.session, entry_id)
    action = str(raw.get("action", ""))
    confirmed = {
        int(value)
        for value in raw.getlist("confirmed_work_ids")
        if isinstance(value, str) and value.isdigit()
    }
    try:
        transition_entry(
            ctx.session,
            ctx.request,
            ctx.access,
            entry,
            action=action,
            reason=str(raw.get("reason", "")) or None,
            confirmed_work_ids=confirmed,
        )
        ctx.session.commit()
    except DomainError:
        ctx.session.rollback()
        raise
    messages = {
        "review": "Entry marked as reviewed.",
        "return": "Entry returned to the engineer.",
        "lock": "Entry locked.",
        "unlock": "Entry unlocked and returned.",
        "comment": "Comment added.",
    }
    flash(ctx.request, messages.get(action, "Done."))
    return redirect(f"/entries/{entry_id}")


@router.post("/entries/{entry_id}/discard", name="entry_discard")
async def entry_discard(entry_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("entry.discard")
    entry = load_entry(ctx.session, entry_id)
    discard_entry(ctx.session, ctx.request, ctx.actor, entry)
    ctx.session.commit()
    flash(ctx.request, "Draft discarded.")
    return redirect("/entries")

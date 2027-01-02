from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from app.domain.choices import PHASE_STATUSES, codes, label
from app.domain.errors import DomainError
from app.models import (
    ActionItem,
    Blocker,
    DailyEntry,
    Dependency,
    FailureFollowUp,
    Project,
    ProjectAssignment,
    ProjectDeliverable,
    ProjectHealthHistory,
    ProjectPhase,
    ProjectProgressSnapshot,
    ProjectRequest,
    ProjectStatusHistory,
    ProjectWorkEntry,
    Risk,
    User,
)
from app.routes.common import (
    PageContext,
    checkbox,
    consume_form_token,
    error_context,
    flash,
    flash_warnings,
    form_context,
    form_dict,
    issue_form_token,
    page_context,
    parse_date,
    redirect,
    render,
    safe_page_int,
)
from app.schemas.common import parse
from app.schemas.projects import (
    AssignmentInput,
    DeliverableInput,
    ProjectInput,
)
from app.services import health as health_service
from app.services import progress as progress_service
from app.services import project_requests as request_service
from app.services import project_templates
from app.services import projects as project_service
from app.services.audit import capture, record
from app.services.comments_history import list_comments, list_history
from app.services.progress import DIMENSIONS, MANUAL_DIMENSIONS, configuration_for
from app.services.project_report import project_report, project_summaries
from app.services.search import Page

router = APIRouter()
PAGE_SIZE = 25
PICKER_PAGE_SIZE = 25
TABS = (
    "overview",
    "team",
    "capacity",
    "plan",
    "progress",
    "health",
    "raid",
    "followups",
    "activity",
    "history",
)
SORTS = {
    "code": Project.code,
    "name": Project.name,
    "status": Project.status,
    "health": Project.current_health,
    "start": Project.start_date,
    "end": Project.planned_end_date,
}


def _users(ctx: PageContext) -> list[User]:
    return list(
        ctx.session.scalars(
            select(User)
            .where(User.is_active.is_(True), User.is_system.is_(False))
            .order_by(User.display_name)
        ).all()
    )


def _project(ctx: PageContext, project_id: int, permission: str = "project.view") -> Project:
    project = project_service.get_project(ctx.session, project_id)
    if permission == "project.view":
        ctx.access.require("project.view")
        if not ctx.access.can_on_project("project.view", project.id):
            raise DomainError("forbidden", "This project is outside your scope.", status_code=403)
    else:
        ctx.access.require_on_project(permission, project.id)
    return project


@router.get("/projects", name="projects")
def projects_page(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("project.view")
    params = ctx.request.query_params
    text = (params.get("q") or "").strip()
    status = params.get("status") or ""
    health = params.get("health") or ""
    archived = params.get("archived") == "yes"
    sort = params.get("sort") or "code"
    if sort.lstrip("-") not in SORTS:
        sort = "code"
    page_number = safe_page_int(params.get("page"))
    statement = select(Project).where(ctx.access.project_condition())
    if not archived:
        statement = statement.where(Project.archived_at.is_(None))
    if text:
        like = f"%{text}%"
        statement = statement.where(or_(Project.code.ilike(like), Project.name.ilike(like)))
    if status:
        statement = statement.where(Project.status == status)
    if health:
        statement = statement.where(Project.current_health == health)
    total = ctx.session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    column = SORTS[sort.lstrip("-")]
    projects = ctx.session.scalars(
        statement.order_by(column.desc() if sort.startswith("-") else column.asc())
        .limit(PAGE_SIZE)
        .offset((page_number - 1) * PAGE_SIZE)
    ).all()

    def query(**overrides: Any) -> dict[str, Any]:
        values = {
            "q": text,
            "status": status,
            "health": health,
            "archived": "yes" if archived else "",
            "sort": sort,
            "page": page_number,
        }
        values.update(overrides)
        return {key: value for key, value in values.items() if value not in ("", None)}

    chips: list[tuple[str, str, str]] = []
    if text:
        chips.append(("q", "Search", text))
    if status:
        chips.append(("status", "Status", label("project_status", status)))
    if health:
        chips.append(("health", "Health", label("health", health)))
    if archived:
        chips.append(("archived", "Archived", "Only"))
    return render(
        ctx,
        "projects.html",
        {
            "page": Page(list(projects), int(total), page_number, PAGE_SIZE),
            "params": query,
            "sort": sort,
            "query": dict(params),
            "project_summaries": project_summaries(ctx.session, list(projects)),
            "active_chips": chips,
            "breadcrumbs": [("Projects", None)],
        },
    )


def _onboard_page(
    ctx: PageContext,
    form: dict[str, Any],
    errors: dict[str, Any] | None = None,
    project: Project | None = None,
    status_code: int = 200,
) -> Response:
    return render(
        ctx,
        "project_form.html",
        {
            "form": form,
            "project": project,
            "users": _users(ctx),
            "templates": project_templates.TEMPLATES,
            "form_token": issue_form_token(ctx.session, ctx.actor, "project")
            if not project
            else "",
            "breadcrumbs": [
                ("Projects", "/projects"),
                (f"Edit {project.code}" if project else "Project onboarding", None),
            ],
            **(errors or {}),
        },
        status_code=status_code,
    )


@router.get("/projects/onboard", name="project_onboard")
def project_onboard(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("project.create")
    form = {
        "status": "active",
        "priority": "medium",
        "reporting_frequency": "weekly",
        "template": "standard",
    }
    return _onboard_page(ctx, form)


@router.post("/projects/onboard", name="project_create")
async def project_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("project.create")
    raw = await ctx.request.form()
    form = form_dict(raw)
    try:
        consume_form_token(ctx.session, ctx.actor, raw.get("form_token"), "project")
        if not str(form.get("code") or "").strip():
            raise DomainError("project_code_required", "Project code is required.", field="code")
        data = parse(ProjectInput, form)
        project = project_service.save_project(
            ctx.session,
            ctx.request,
            ctx.actor,
            data,
            create_default_phases=True,
        )
        project_templates.apply_template(
            ctx.session, project, str(form.get("template") or "standard")
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        if error.code == "duplicate_submission":
            flash(ctx.request, error.message, "warning")
            return redirect("/projects")
        return _onboard_page(ctx, form, error_context(error), status_code=error.status_code)
    flash(
        ctx.request,
        f"Project {project.code} onboarded. Add the team and deliverables next.",
    )
    return redirect(f"/projects/{project.id}?tab=team")


@router.get("/projects/progress", name="project_progress")
def project_progress(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("report.view")
    params = ctx.request.query_params
    project_id = params.get("project_id")
    selected_project = (
        _project(ctx, int(project_id)) if project_id and project_id.isdigit() else None
    )
    statement = (
        select(Project)
        .options(selectinload(Project.phases))
        .where(Project.archived_at.is_(None), ctx.access.project_condition())
    )
    if params.get("status"):
        statement = statement.where(Project.status == params["status"])
    if params.get("health"):
        statement = statement.where(Project.current_health == params["health"])
    picker_search = (params.get("q") or "").strip()
    if picker_search:
        like = f"%{picker_search}%"
        statement = statement.where(or_(Project.code.ilike(like), Project.name.ilike(like)))
    projects = list(ctx.session.scalars(statement.order_by(Project.code)).all())
    if selected_project is not None and selected_project not in projects:
        projects.append(selected_project)
        projects.sort(key=lambda project: project.code)
    picker_total = len(projects)
    picker_pages = max(1, -(-picker_total // PICKER_PAGE_SIZE))
    picker_page_number = min(max(1, safe_page_int(params.get("page"))), picker_pages)
    picker_offset = (picker_page_number - 1) * PICKER_PAGE_SIZE
    picker_projects = projects[picker_offset : picker_offset + PICKER_PAGE_SIZE]
    picker_page = Page(picker_projects, picker_total, picker_page_number, PICKER_PAGE_SIZE)

    def picker_params(**overrides: Any) -> dict[str, Any]:
        values = dict(params)
        values.update(overrides)
        return {key: value for key, value in values.items() if value not in ("", None)}

    phase_map = {
        str(project.id): [{"id": phase.id, "name": phase.name} for phase in project.phases]
        for project in projects
    }
    filter_note = None
    if selected_project is not None and (
        (params.get("health") and selected_project.current_health != params["health"])
        or (params.get("status") and selected_project.status != params["status"])
    ):
        filter_note = (
            "Health and status filters only narrow the project list. "
            f"{selected_project.code} remains visible because it is selected."
        )
    context: dict[str, Any] = {
        "projects": projects,
        "picker_projects": picker_projects,
        "picker_page": picker_page,
        "params": picker_params,
        "query": dict(params),
        "report": None,
        "project": selected_project,
        "phases": [],
        "phase_map": phase_map,
        "project_filter_note": filter_note,
        "project_summaries": project_summaries(ctx.session, picker_projects),
        "breadcrumbs": [("Project progress", None)],
    }
    if selected_project is not None:
        try:
            start = parse_date(params.get("start_date"))
            end = parse_date(params.get("end_date"))
            if start and end and start > end:
                raise DomainError(
                    "reverse_date_range",
                    "The start date must be on or before the end date.",
                    field="start_date",
                )
            phase_id = params.get("phase_id")
            context["report"] = project_report(
                ctx.session,
                selected_project,
                start,
                end,
                int(phase_id) if phase_id and phase_id.isdigit() else None,
            )
        except DomainError as error:
            context.update(error_context(error))
        context["phases"] = selected_project.phases
        context["users"] = {u.id: u.display_name for u in _users(ctx)}
    return render(ctx, "project_progress.html", context)


def _detail(
    ctx: PageContext,
    project: Project,
    tab: str,
    child: dict[str, Any] | None = None,
    status_code: int = 200,
) -> Response:
    session = ctx.session
    tab = tab if tab in TABS else "overview"
    users = _users(ctx)
    context: dict[str, Any] = {
        "project": project,
        "tab": tab,
        "tabs": TABS,
        "users": users,
        "user_names": {u.id: u.display_name for u in users},
        "child": child or {},
        "breadcrumbs": [("Projects", "/projects"), (project.code, None)],
        "config": configuration_for(session, project.id),
        "latest": progress_service.latest_snapshot(session, project.id),
        "can": {
            code: ctx.access.can_on_project(code, project.id)
            for code in (
                "project.onboard",
                "assignment.manage",
                "plan.manage",
                "progress.update",
                "health.update",
                "raid.create",
            )
        },
        "can_override_progress": ctx.access.can("progress.override"),
        "can_override_health": ctx.access.can("health.override"),
        "can_archive": ctx.access.can("project.archive"),
        "can_comment": ctx.access.can("comment.create"),
        "can_followup": ctx.access.can("followup.create"),
        "project_comments": list_comments(session, "project", project.id),
    }
    context["assignments"] = session.scalars(
        select(ProjectAssignment)
        .where(ProjectAssignment.project_id == project.id)
        .order_by(ProjectAssignment.is_active.desc(), ProjectAssignment.start_date)
    ).all()
    context["phases"] = project.phases
    context["deliverables"] = session.scalars(
        select(ProjectDeliverable)
        .where(ProjectDeliverable.project_id == project.id)
        .order_by(ProjectDeliverable.planned_date)
    ).all()
    context["status_history"] = session.scalars(
        select(ProjectStatusHistory)
        .where(ProjectStatusHistory.project_id == project.id)
        .order_by(ProjectStatusHistory.changed_at.desc())
    ).all()
    if tab == "progress":
        context["snapshots"] = session.scalars(
            select(ProjectProgressSnapshot)
            .where(ProjectProgressSnapshot.project_id == project.id)
            .order_by(
                ProjectProgressSnapshot.snapshot_date.desc(), ProjectProgressSnapshot.id.desc()
            )
        ).all()
        context["dimensions"] = DIMENSIONS
        context["manual_dimensions"] = MANUAL_DIMENSIONS
        today = _today()
        context["preview"] = (
            progress_service.compute_snapshot(session, project, today)
            if project.start_date <= today
            else None
        )
        context["active_override"] = progress_service.active_override(session, project.id, today)
    if tab in ("health", "overview"):
        history = session.scalars(
            select(ProjectHealthHistory)
            .where(ProjectHealthHistory.project_id == project.id)
            .order_by(ProjectHealthHistory.id.desc())
            .limit(50)
        ).all()
        context["health_history"] = [(item, health_service.rules_of(item)) for item in history]
        if tab == "health":
            from app.services.project_report import project_effort_combo_chart

            context["health_effort_chart"] = project_effort_combo_chart(session, project)
    if tab in ("raid", "overview"):
        context["risks"] = session.scalars(
            select(Risk)
            .where(Risk.project_id == project.id, Risk.archived_at.is_(None))
            .order_by(Risk.risk_score.desc())
        ).all()
        context["blockers"] = session.scalars(
            select(Blocker).where(Blocker.project_id == project.id, Blocker.archived_at.is_(None))
        ).all()
        context["dependencies"] = session.scalars(
            select(Dependency).where(
                Dependency.project_id == project.id, Dependency.archived_at.is_(None)
            )
        ).all()
        context["actions"] = session.scalars(
            select(ActionItem)
            .where(ActionItem.project_id == project.id, ActionItem.archived_at.is_(None))
            .order_by(ActionItem.due_date)
        ).all()
    if tab == "capacity":
        from app.services.project_capacity import project_capacity

        context["capacity"] = project_capacity(session, project, project.start_date, _today())
    if tab == "followups":
        context["followups"] = session.scalars(
            select(FailureFollowUp)
            .where(FailureFollowUp.project_id == project.id, FailureFollowUp.archived_at.is_(None))
            .order_by(FailureFollowUp.due_at.asc())
        ).all()
    if tab == "history":
        context["history"] = list_history(session, "project", project.id)
    if tab == "activity":
        context["activity"] = session.execute(
            select(ProjectWorkEntry, DailyEntry)
            .join(DailyEntry, DailyEntry.id == ProjectWorkEntry.daily_entry_id)
            .where(
                ProjectWorkEntry.project_id == project.id,
                DailyEntry.archived_at.is_(None),
                ctx.access.entry_condition(),
            )
            .order_by(DailyEntry.work_date.desc())
            .limit(50)
        ).all()
    return render(ctx, "project_detail.html", context, status_code=status_code)


def _today() -> Any:
    from app.utils.timeutil import local_today

    return local_today()


@router.get("/projects/{project_id}", name="project_detail")
def project_detail(project_id: int, ctx: PageContext = Depends(page_context)) -> Response:
    project = _project(ctx, project_id)
    return _detail(ctx, project, ctx.request.query_params.get("tab", "overview"))


@router.get("/projects/{project_id}/edit", name="project_edit")
def project_edit(project_id: int, ctx: PageContext = Depends(page_context)) -> Response:
    project = _project(ctx, project_id, "project.onboard")
    return _onboard_page(ctx, project_service.project_form_values(project), project=project)


@router.post("/projects/{project_id}/edit", name="project_update")
async def project_update(project_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    project = _project(ctx, project_id, "project.onboard")
    form = form_dict(await ctx.request.form())
    try:
        if not str(form.get("code") or "").strip():
            raise DomainError("project_code_required", "Project code is required.", field="code")
        data = parse(ProjectInput, form)
        if data.status == "archived" and project.status != "archived":
            ctx.access.require("project.archive")
        project_service.save_project(ctx.session, ctx.request, ctx.actor, data, project=project)
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _onboard_page(
            ctx, form, error_context(error), project=project, status_code=error.status_code
        )
    flash(ctx.request, "Project updated.")
    return redirect(f"/projects/{project_id}")


@router.post("/projects/{project_id}/on-hold", name="project_on_hold")
async def project_on_hold(project_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    project = _project(ctx, project_id, "project.onboard")
    form = form_dict(await ctx.request.form())
    try:
        project_service.set_on_hold(
            ctx.session,
            ctx.request,
            ctx.actor,
            project,
            form.get("on_hold") == "1",
            form.get("reason") or None,
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "error")
        return redirect(f"/projects/{project_id}")
    flash(ctx.request, "Project put on hold." if project.on_hold else "Project resumed.")
    return redirect(f"/projects/{project_id}")


@router.post("/projects/{project_id}/archive", name="project_archive")
async def project_archive(project_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("project.archive")
    project = project_service.get_project(ctx.session, project_id)
    form = form_dict(await ctx.request.form())
    archived = form.get("archived", "yes") == "yes"
    project_service.set_archived(
        ctx.session, ctx.request, ctx.actor, project, archived, form.get("reason") or None
    )
    ctx.session.commit()
    flash(ctx.request, "Project archived." if archived else "Project restored.")
    return redirect(f"/projects/{project_id}")


async def _child_save(
    ctx: PageContext,
    project: Project,
    kind: str,
    item_id: int | None,
    tab: str,
) -> Response:
    form = form_dict(await ctx.request.form())
    if kind == "assignment":
        form["is_active"] = checkbox(form, "is_active")
    item: Any = None
    try:
        warnings: list[Any] = []
        if kind == "assignment":
            item = ctx.session.get(ProjectAssignment, item_id) if item_id else None
            result = project_service.save_assignment(
                ctx.session,
                ctx.request,
                ctx.actor,
                project,
                parse(AssignmentInput, form),
                assignment=_owned(item, project),
            )
            warnings = result.warnings
        else:
            item = ctx.session.get(ProjectDeliverable, item_id) if item_id else None
            project_service.save_deliverable(
                ctx.session,
                ctx.request,
                ctx.actor,
                project,
                parse(DeliverableInput, form),
                deliverable=_owned(item, project),
            )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _detail(
            ctx,
            project,
            tab,
            {"kind": kind, "item_id": item_id, "form": form, **error_context(error)},
            status_code=error.status_code,
        )
    flash(ctx.request, f"{kind.capitalize()} saved.")
    flash_warnings(ctx.request, warnings)
    return redirect(f"/projects/{project.id}?tab={tab}#{kind}s")


def _owned(item: Any, project: Project) -> Any:
    if item is not None and item.project_id != project.id:
        raise DomainError("not_found", "Item not found in this project.", status_code=404)
    return item


@router.post("/projects/{project_id}/assignments", name="assignment_create")
@router.post("/projects/{project_id}/assignments/{item_id}", name="assignment_update")
async def assignment_save(
    project_id: int, ctx: PageContext = Depends(form_context), item_id: int | None = None
) -> Response:
    project = _project(ctx, project_id, "assignment.manage")
    return await _child_save(ctx, project, "assignment", item_id, "team")


@router.post("/projects/{project_id}/deliverables", name="deliverable_create")
@router.post("/projects/{project_id}/deliverables/{item_id}", name="deliverable_update")
async def deliverable_save(
    project_id: int, ctx: PageContext = Depends(form_context), item_id: int | None = None
) -> Response:
    project = _project(ctx, project_id, "plan.manage")
    return await _child_save(ctx, project, "deliverable", item_id, "plan")


@router.post("/projects/{project_id}/phases/{phase_id}", name="phase_update")
async def phase_update(
    project_id: int, phase_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    ctx.access.require("project.onboard")
    project = _project(ctx, project_id, "project.onboard")
    phase = ctx.session.get(ProjectPhase, phase_id)
    if phase is None or phase.project_id != project.id:
        raise DomainError("not_found", "Phase not found in this project.", status_code=404)
    form = form_dict(await ctx.request.form())
    before = capture(phase, ("status", "progress_bp"))
    try:
        if "progress_pct" in form:
            phase.progress_bp = _pct_to_bp(form.get("progress_pct"), "progress_pct")
        status = str(form.get("status") or "").strip()
        if status:
            if status not in codes(PHASE_STATUSES):
                raise DomainError("invalid_status", "Choose a valid phase status.", field="status")
            phase.status = status
        if "actual_start_date" in form:
            phase.actual_start_date = parse_date(form.get("actual_start_date"))
        if "actual_end_date" in form:
            phase.actual_end_date = parse_date(form.get("actual_end_date"))
        if (
            phase.actual_start_date
            and phase.actual_end_date
            and phase.actual_end_date < phase.actual_start_date
        ):
            raise DomainError(
                "invalid_dates",
                "Actual end date must be on or after the actual start date.",
                field="actual_end_date",
            )
        phase.version += 1
        if capture(phase, ("status", "progress_bp")) != before:
            record(
                ctx.session,
                ctx.request,
                actor=ctx.actor,
                entity_type="project_phase",
                entity_id=phase.id,
                action="update",
                previous_values=before,
                new_values=capture(phase, ("status", "progress_bp")),
            )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "error")
        return redirect(f"/projects/{project_id}?tab=plan")
    flash(ctx.request, f"Phase {phase.name} updated.")
    return redirect(f"/projects/{project_id}?tab=plan")


def _pct_to_bp(value: Any, field: str) -> int:
    try:
        number = Decimal(str(value or "0"))
    except InvalidOperation as error:
        raise DomainError("invalid_number", "Enter a number.", field=field) from error
    if not 0 <= number <= 100:
        raise DomainError("invalid_number", "Enter a value between 0 and 100.", field=field)
    return int(number * 100)


@router.post("/projects/{project_id}/snapshots", name="snapshot_create")
async def snapshot_create(project_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    project = _project(ctx, project_id, "progress.update")
    form = form_dict(await ctx.request.form())
    try:
        manual = {
            code: _pct_to_bp(form.get(f"manual_{code}"), f"manual_{code}")
            for code in MANUAL_DIMENSIONS
            if form.get(f"manual_{code}") not in (None, "")
        }
        progress_service.create_snapshot(
            ctx.session,
            ctx.request,
            ctx.actor,
            project,
            snapshot_date=parse_date(form.get("snapshot_date")),
            manual_values=manual,
            accomplishments=form.get("accomplishments") or None,
            work_pending=form.get("work_pending") or None,
            next_steps=form.get("next_steps") or None,
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _detail(
            ctx,
            project,
            "progress",
            {"kind": "snapshot", "form": form, **error_context(error)},
            status_code=error.status_code,
        )
    flash(ctx.request, "Progress snapshot recorded and health reassessed.")
    return redirect(f"/projects/{project_id}?tab=progress")


@router.post("/projects/{project_id}/progress-override", name="progress_override")
async def progress_override(project_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("progress.override")
    project = project_service.get_project(ctx.session, project_id)
    form = form_dict(await ctx.request.form())
    try:
        progress_service.override_progress(
            ctx.session,
            ctx.request,
            ctx.actor,
            project,
            value_pct=Decimal(_pct_to_bp(form.get("value"), "value")) / 100,
            reason=str(form.get("reason") or ""),
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _detail(
            ctx,
            project,
            "progress",
            {"kind": "override", "form": form, **error_context(error)},
            status_code=error.status_code,
        )
    flash(ctx.request, "Progress override recorded.")
    return redirect(f"/projects/{project_id}?tab=progress")


@router.post("/projects/{project_id}/health/recalculate", name="health_recalculate")
async def health_recalculate(project_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    project = _project(ctx, project_id, "health.update")
    history = health_service.assess_health(ctx.session, ctx.request, ctx.actor, project)
    ctx.session.commit()
    flash(ctx.request, f"Health assessed: {history.effective_health.replace('_', ' ')}.")
    return redirect(f"/projects/{project_id}?tab=health")


@router.post("/projects/{project_id}/health-override", name="health_override")
async def health_override(project_id: int, ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("health.override")
    project = project_service.get_project(ctx.session, project_id)
    form = form_dict(await ctx.request.form())
    try:
        health_service.override_health(
            ctx.session,
            ctx.request,
            ctx.actor,
            project,
            health=str(form.get("health") or ""),
            reason=str(form.get("reason") or ""),
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return _detail(
            ctx,
            project,
            "health",
            {"kind": "health_override", "form": form, **error_context(error)},
            status_code=error.status_code,
        )
    flash(ctx.request, "Health override recorded.")
    return redirect(f"/projects/{project_id}?tab=health")


@router.get("/project-requests", name="project_requests_page")
def project_requests_page(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("project.request_create")
    return render(
        ctx,
        "project_requests.html",
        {
            "requests": _filter_my_requests(
                request_service.list_requests(ctx.session, ctx.access, mine=True),
                ctx.request.query_params.get("view", "all"),
            ),
            "view": ctx.request.query_params.get("view", "all"),
            "user_names": {u.id: u.display_name for u in _users(ctx)},
            "breadcrumbs": [("Projects", "/projects"), ("Project requests", None)],
        },
    )


def _filter_my_requests(requests: list[Any], view: str) -> list[Any]:
    if view == "pending":
        return [item for item in requests if item.status == "pending"]
    if view == "resolved":
        return [item for item in requests if item.status != "pending"]
    return requests


@router.post("/project-requests", name="project_request_create")
async def project_request_create(ctx: PageContext = Depends(form_context)) -> Response:
    ctx.access.require("project.request_create")
    form = form_dict(await ctx.request.form())
    try:
        data = parse(
            ProjectInput,
            {
                "code": form.get("code"),
                "name": form.get("name"),
                "description": form.get("description") or None,
                "start_date": form.get("start_date"),
                "planned_end_date": form.get("planned_end_date"),
                "engineering_lead_id": form.get("engineering_lead_id") or None,
            },
        )
        request_service.submit_create_request(
            ctx.session, ctx.request, ctx.actor, data, form.get("reason") or None
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        return render(
            ctx,
            "project_requests.html",
            {
                "requests": request_service.list_requests(ctx.session, ctx.access, mine=True),
                "user_names": {u.id: u.display_name for u in _users(ctx)},
                "form": form,
                "breadcrumbs": [("Projects", "/projects"), ("Project requests", None)],
                **error_context(error),
            },
            status_code=error.status_code,
        )
    flash(ctx.request, "Project request submitted for Admin approval.")
    return redirect("/project-requests")


@router.get("/admin/project-requests", name="admin_requests")
def admin_requests(ctx: PageContext = Depends(page_context)) -> Response:
    ctx.access.require("project.approve_request")
    tab = "resolved" if ctx.request.query_params.get("tab") == "resolved" else "pending"
    pending_list = request_service.list_requests(ctx.session, ctx.access, mine=False)
    resolved_list = list(
        ctx.session.scalars(
            select(ProjectRequest)
            .where(ProjectRequest.status != "pending")
            .order_by(ProjectRequest.id.desc())
        ).all()
    )
    return render(
        ctx,
        "admin_requests.html",
        {
            "tab": tab,
            "requests": resolved_list if tab == "resolved" else pending_list,
            "pending_count": len(pending_list),
            "resolved_count": len(resolved_list),
            "user_names": {u.id: u.display_name for u in _users(ctx)},
            "breadcrumbs": [("Administration", "/admin"), ("Project requests", None)],
        },
    )


@router.post("/admin/project-requests/{request_id}/approve", name="admin_request_approve")
async def admin_request_approve(
    request_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    ctx.access.require("project.approve_request")
    request_row = ctx.session.get(ProjectRequest, request_id)
    if request_row is None:
        raise DomainError("not_found", "Request not found.", status_code=404)
    try:
        request_service.approve_request(ctx.session, ctx.request, ctx.actor, request_row)
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "error")
        return redirect("/admin/project-requests")
    flash(ctx.request, "Request approved.")
    return redirect("/admin/project-requests")


@router.post("/admin/project-requests/{request_id}/reject", name="admin_request_reject")
async def admin_request_reject(
    request_id: int, ctx: PageContext = Depends(form_context)
) -> Response:
    ctx.access.require("project.approve_request")
    request_row = ctx.session.get(ProjectRequest, request_id)
    if request_row is None:
        raise DomainError("not_found", "Request not found.", status_code=404)
    form = form_dict(await ctx.request.form())
    try:
        request_service.reject_request(
            ctx.session, ctx.request, ctx.actor, request_row, form.get("reason") or None
        )
        ctx.session.commit()
    except DomainError as error:
        ctx.session.rollback()
        flash(ctx.request, error.message, "error")
        return redirect("/admin/project-requests")
    flash(ctx.request, "Request rejected.")
    return redirect("/admin/project-requests")

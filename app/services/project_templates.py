"""Built-in project templates: phase plans and milestones applied at project onboarding."""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.domain.choices import DEFAULT_PHASES
from app.models import Project, ProjectMilestone, ProjectPhase


def _milestone(name: str, at: float, phase: str | None = None) -> dict[str, Any]:
    return {"name": name, "at": at, "phase": phase}


TEMPLATES: list[dict[str, Any]] = [
    {
        "code": "standard",
        "name": "Standard automation",
        "description": "The seven standard automation phases; no milestones preset.",
        "phases": list(DEFAULT_PHASES),
        "milestones": [],
    },
    {
        "code": "validation",
        "name": "Computer system validation",
        "description": "Validation lifecycle phases with four sign-off milestones.",
        "phases": [
            "Planning & Risk Assessment",
            "Requirements & Traceability",
            "Test Protocol Authoring",
            "Test Execution",
            "Deviation & CAPA Resolution",
            "Validation Summary & Sign-off",
        ],
        "milestones": [
            _milestone("Validation plan approved", 0.15, "Requirements & Traceability"),
            _milestone("Test protocols approved", 0.40, "Test Execution"),
            _milestone("Execution complete", 0.80, "Deviation & CAPA Resolution"),
            _milestone("Validation report signed", 1.0, "Validation Summary & Sign-off"),
        ],
    },
    {
        "code": "migration",
        "name": "Migration / platform cutover",
        "description": "Discovery to hypercare phases with go-live milestones.",
        "phases": [
            "Discovery",
            "Design",
            "Pilot Migration",
            "Cutover & Validation",
            "Hypercare & Closure",
        ],
        "milestones": [
            _milestone("Design sign-off", 0.25, "Pilot Migration"),
            _milestone("Pilot complete", 0.55, "Cutover & Validation"),
            _milestone("Go-live", 0.90, "Hypercare & Closure"),
        ],
    },
]


def template_codes() -> Sequence[str]:
    return [item["code"] for item in TEMPLATES]


def get_template(code: str) -> dict[str, Any]:
    for item in TEMPLATES:
        if item["code"] == code:
            return item
    return TEMPLATES[0]


def _milestone_date(start: date, end: date, at: float) -> date:
    span = max(0, (end - start).days)
    return start + timedelta(days=round(span * at))


def apply_template(session: Session, project: Project, code: str) -> None:
    """Replace the default phases with the chosen template and add its milestones."""
    template = get_template(code)
    session.execute(delete(ProjectPhase).where(ProjectPhase.project_id == project.id))
    session.flush()
    phases: dict[str, ProjectPhase] = {}
    for sequence, name in enumerate(template["phases"], start=1):
        phase = ProjectPhase(
            project_id=project.id,
            name=name,
            sequence=sequence,
            status="not_started",
            progress_bp=0,
        )
        session.add(phase)
        session.flush()
        phases[name.lower()] = phase
    for item in template["milestones"]:
        target: ProjectPhase | None = phases.get(str(item.get("phase") or "").lower())
        session.add(
            ProjectMilestone(
                project_id=project.id,
                phase_id=target.id if target else None,
                name=item["name"],
                planned_completion_date=_milestone_date(
                    project.start_date, project.planned_end_date, float(item["at"])
                ),
                weight_bp=0,
                progress_bp=0,
                status="not_started",
                priority="medium",
            )
        )
    session.flush()

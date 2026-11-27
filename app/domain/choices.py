"""Central catalogue of constrained values and their display labels.

Database CHECK constraints use the same codes; templates and validators read from here so labels
are never hard-coded elsewhere. Configurable lists (activity types, testing categories) live in
lookup tables instead.
"""

from app.models.metrics import REVIEW_STATUSES, ROOT_CAUSE_STATUSES

Choices = tuple[tuple[str, str], ...]


def _labelled(codes: tuple[str, ...], overrides: dict[str, str] | None = None) -> Choices:
    overrides = overrides or {}
    return tuple((code, overrides.get(code, code.replace("_", " ").capitalize())) for code in codes)


ENTRY_STATUSES: Choices = _labelled(("draft", "submitted", "reviewed", "returned", "locked"))
DAY_STATUSES: Choices = _labelled(
    ("completed_as_planned", "partially_completed", "blocked", "on_leave")
)
WORK_STATUSES: Choices = _labelled(
    ("not_started", "in_progress", "completed", "blocked", "on_hold", "cancelled")
)
EXECUTION_TYPES: Choices = _labelled(("manual", "automated", "mixed"))
PRIORITIES: Choices = _labelled(("low", "medium", "high", "critical"))
SEVERITIES: Choices = PRIORITIES
PROJECT_STATUSES: Choices = _labelled(
    ("proposed", "onboarding", "active", "on_hold", "completed", "cancelled", "archived")
)
PROJECT_HEALTH: Choices = _labelled(
    ("not_assessed", "green", "amber", "red", "on_hold", "completed")
)
REPORTING_FREQUENCIES: Choices = _labelled(("daily", "weekly", "biweekly", "monthly"))
PROJECT_ROLES: Choices = _labelled(
    (
        "engineer",
        "automation_engineer",
        "validation_lead",
        "project_lead",
        "manager",
        "reviewer",
        "other",
    )
)
PHASE_STATUSES: Choices = _labelled(
    ("not_started", "in_progress", "completed", "on_hold", "cancelled")
)
MILESTONE_STATUSES: Choices = _labelled(
    ("not_started", "in_progress", "completed", "delayed", "blocked", "on_hold", "cancelled")
)
DELIVERABLE_STATUSES: Choices = _labelled(
    ("not_started", "in_progress", "delivered", "accepted", "rejected", "cancelled")
)
ACCEPTANCE_STATUSES: Choices = _labelled(("pending", "accepted", "rejected", "not_applicable"))
FOLLOWUP_REVIEW_STATUSES: Choices = _labelled(
    REVIEW_STATUSES,
    {
        "pending_validation_lead_review": "Pending validation-lead review",
        "pending_project_team_review": "Pending project-team review",
    },
)
ROOT_CAUSE: Choices = _labelled(
    ROOT_CAUSE_STATUSES,
    {
        "test_script_defect": "Test-script defect",
        "test_data_issue": "Test-data issue",
    },
)
FAILURE_CATEGORIES: Choices = _labelled(
    (
        "product_defect_suspected",
        "script_failure",
        "test_data",
        "environment",
        "requirement_gap",
        "configuration",
        "unknown",
    )
)
RISK_CATEGORIES: Choices = _labelled(
    (
        "schedule",
        "resource",
        "technical",
        "environment",
        "requirement",
        "quality",
        "vendor_external",
        "other",
    ),
    {"vendor_external": "Vendor / external"},
)
RISK_STATUSES: Choices = _labelled(("open", "monitoring", "mitigated", "occurred", "closed"))
BLOCKER_STATUSES: Choices = _labelled(("open", "in_progress", "resolved", "closed"))
DEPENDENCY_STATUSES: Choices = _labelled(("open", "in_progress", "met", "late", "cancelled"))
DEPENDENCY_TYPES: Choices = _labelled(
    ("environment", "data", "team", "vendor", "approval", "build_release", "other"),
    {"build_release": "Build / release"},
)
ACTION_STATUSES: Choices = _labelled(("open", "in_progress", "done", "cancelled"))
PROGRESS_METHODS: Choices = (
    ("weighted_dimensions", "Weighted dimensions"),
    ("milestone_weighted", "Milestone weighted"),
)

DEFAULT_PHASES: tuple[str, ...] = (
    "Initiation",
    "Requirements & Planning",
    "Test Design",
    "Environment & Data",
    "Test Execution",
    "Automation",
    "Defect Resolution",
    "Validation & Sign-off",
    "Closure",
)

# Items in a terminal status are never overdue and never count as "active".
TERMINAL = {
    "followup": frozenset({"resolved", "closed", "not_required"}),
    "action": frozenset({"done", "cancelled"}),
    "milestone": frozenset({"completed", "cancelled"}),
    "blocker": frozenset({"resolved", "closed"}),
    "dependency": frozenset({"met", "cancelled"}),
    "deliverable": frozenset({"delivered", "accepted", "cancelled"}),
    "risk": frozenset({"mitigated", "closed"}),
}

ALL_CHOICES: dict[str, Choices] = {
    "entry_status": ENTRY_STATUSES,
    "day_status": DAY_STATUSES,
    "work_status": WORK_STATUSES,
    "execution_type": EXECUTION_TYPES,
    "priority": PRIORITIES,
    "severity": SEVERITIES,
    "project_status": PROJECT_STATUSES,
    "health": PROJECT_HEALTH,
    "reporting_frequency": REPORTING_FREQUENCIES,
    "project_role": PROJECT_ROLES,
    "phase_status": PHASE_STATUSES,
    "milestone_status": MILESTONE_STATUSES,
    "deliverable_status": DELIVERABLE_STATUSES,
    "acceptance_status": ACCEPTANCE_STATUSES,
    "review_status": FOLLOWUP_REVIEW_STATUSES,
    "root_cause": ROOT_CAUSE,
    "failure_category": FAILURE_CATEGORIES,
    "risk_category": RISK_CATEGORIES,
    "risk_status": RISK_STATUSES,
    "blocker_status": BLOCKER_STATUSES,
    "dependency_status": DEPENDENCY_STATUSES,
    "dependency_type": DEPENDENCY_TYPES,
    "action_status": ACTION_STATUSES,
    "progress_method": PROGRESS_METHODS,
}


def codes(choices: Choices) -> frozenset[str]:
    return frozenset(code for code, _ in choices)


def label(kind: str, code: str | None) -> str:
    if code is None or code == "":
        return "—"
    return dict(ALL_CHOICES.get(kind, ())).get(code, code.replace("_", " ").capitalize())

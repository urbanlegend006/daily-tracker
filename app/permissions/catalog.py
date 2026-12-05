"""Permission catalogue and default role grants (see docs/permissions.md).

Scopes: own < project < team < all. Permissions flagged as admin-only are granted to the Admin
role only.
"""

# code -> (description, admin_only)
PERMISSIONS: dict[str, tuple[str, bool]] = {
    "entry.create": ("Create or copy own daily entries", False),
    "entry.edit": ("Edit own Draft or Returned entries", False),
    "entry.submit": ("Submit own entries", False),
    "entry.discard": ("Discard never-submitted own drafts", False),
    "entry.view": ("View daily entries in scope", False),
    "entry.review": ("Review, return and comment on entries", False),
    "entry.lock": ("Lock reviewed entries", False),
    "entry.unlock": ("Return Reviewed or Locked entries", True),
    "followup.create": ("Create failed-test follow-ups", False),
    "followup.update": ("Update failed-test follow-ups", False),
    "followup.review": ("Resolve or close follow-ups", False),
    "project.view": ("View projects", False),
    "project.onboard": ("Onboard and edit projects", False),
    "project.create": ("Create projects directly", True),
    "project.request_create": ("Submit project creation requests", False),
    "project.request_archive": ("Submit project archive requests", False),
    "project.approve_request": ("Approve or reject project requests", True),
    "project.archive": ("Archive or restore projects", True),
    "assignment.manage": ("Manage project assignments", False),
    "plan.manage": ("Manage phases and deliverables", False),
    "progress.update": ("Record progress snapshots", False),
    "progress.configure": ("Configure progress method and weights", False),
    "progress.override": ("Override project progress", True),
    "health.update": ("Recalculate project health", False),
    "health.override": ("Override project health", True),
    "raid.create": ("Create risks, blockers, dependencies and actions", False),
    "raid.manage": ("Edit and close risks, blockers, dependencies and actions", False),
    "capacity.manage": ("Manage per-user standard hours", False),
    "dashboard.personal": ("Personal dashboard", False),
    "dashboard.team": ("Lead and manager dashboard", False),
    "report.view": ("View reports and project progress", False),
    "report.export": ("Export filtered data to CSV", False),
    "audit.view": ("View audit history", False),
    "comment.create": ("Comment on entries, tasks, projects, follow-ups, and risks/actions", False),
    "role.request": ("Request new roles for Admin approval", False),
    "admin.users": ("Manage users and role membership", True),
    "admin.roles": ("Manage role permission grants", True),
    "admin.lookups": ("Manage lookup values", True),
    "admin.settings": ("Manage application settings", True),
    "admin.backup": ("Create database backups", True),
}

SCOPE_RANK = {"own": 0, "project": 1, "team": 2, "all": 3}

_ENGINEER: dict[str, str] = {
    "entry.create": "own",
    "entry.edit": "own",
    "entry.submit": "own",
    "entry.discard": "own",
    "entry.view": "own",
    "followup.create": "all",
    "followup.update": "own",
    "project.view": "project",
    "raid.create": "project",
    "raid.manage": "own",
    "comment.create": "all",
    "dashboard.personal": "own",
    "report.view": "own",
    "report.export": "own",
}

_LEAD: dict[str, str] = {
    **_ENGINEER,
    "entry.view": "team",
    "entry.edit": "team",
    "entry.review": "team",
    "entry.lock": "team",
    "followup.create": "team",
    "followup.update": "team",
    "followup.review": "team",
    "project.view": "all",
    "project.onboard": "project",
    "assignment.manage": "project",
    "plan.manage": "project",
    "progress.update": "project",
    "progress.configure": "project",
    "health.update": "project",
    "raid.create": "project",
    "raid.manage": "project",
    "project.request_create": "all",
    "dashboard.team": "team",
    "report.view": "team",
    "report.export": "team",
}

_MANAGER: dict[str, str] = {
    **_LEAD,
    "project.onboard": "all",
    "assignment.manage": "all",
    "plan.manage": "all",
    "progress.update": "all",
    "progress.configure": "all",
    "health.update": "all",
    "raid.create": "all",
    "raid.manage": "all",
    "capacity.manage": "team",
    "audit.view": "team",
    "role.request": "all",
    "project.request_archive": "all",
}

ROLE_GRANTS: dict[str, dict[str, str]] = {
    "engineer": _ENGINEER,
    "lead": _LEAD,
    "manager": _MANAGER,
    "admin": {code: "all" for code in PERMISSIONS},
}

# Only the Admin role holds admin-only permissions; it cannot be granted through the UI.
PRIVILEGED_ROLE = "admin"
DEFAULT_ROLE = "engineer"

ROLE_NAMES: dict[str, str] = {
    "engineer": "Automation Engineer",
    "lead": "Automation Lead",
    "manager": "Automation Manager",
    "admin": "Admin",
}
ROLE_DESCRIPTIONS: dict[str, str] = {
    "engineer": "Records own daily activity, test metrics and follow-ups.",
    "lead": "Reviews the team's entries and manages project plans, progress and risks.",
    "manager": "Oversees team capacity, dashboards, audit history and all projects.",
    "admin": "Manages users, roles, settings and backups, and performs overrides.",
}
ASSIGNABLE_ROLES = ("engineer", "lead", "manager")


def roles_granting(code: str) -> list[str]:
    """Display names of the roles whose default grants include `code`, lowest first."""
    return [ROLE_NAMES[role] for role, grants in ROLE_GRANTS.items() if code in grants]


ROLE_ACCESS_HELP = "Ask the Admin to change your role if your work needs this feature."
SCOPE_ACCESS_HELP = (
    "This record is outside your projects. Ask its owner, your Automation Lead or the "
    "Admin to make the change, or ask the Admin to add you to the project."
)
ADMIN_ACCESS_HELP = "Only the Admin can do this. Ask the Admin to do it for you."

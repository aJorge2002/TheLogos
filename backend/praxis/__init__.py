"""Praxis — automation and execution.

Every action a model takes follows one path:
tool registry → permission policy → (user approval) → execution → audit log.

Stage 2 ships read-only tools; tools that change things arrive in stage 3 on the same path.
"""

from backend.praxis.approvals import ApprovalBroker, PendingApproval
from backend.praxis.builtin import default_tools
from backend.praxis.files import FileSandbox, is_protected
from backend.praxis.policy import (
    DEFAULT_MODES,
    Decision,
    Permissions,
    decide,
    load_permissions,
    mode_for,
    offered_tools,
    save_permissions,
)
from backend.praxis.tools import Tool, ToolContext, ToolError, ToolResult, validate_arguments

__all__ = [
    "DEFAULT_MODES",
    "ApprovalBroker",
    "Decision",
    "FileSandbox",
    "PendingApproval",
    "Permissions",
    "Tool",
    "ToolContext",
    "ToolError",
    "ToolResult",
    "decide",
    "default_tools",
    "is_protected",
    "load_permissions",
    "mode_for",
    "offered_tools",
    "save_permissions",
    "validate_arguments",
]

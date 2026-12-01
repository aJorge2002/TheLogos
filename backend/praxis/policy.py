"""Permission policy: for each tool call, allow it, ask the user, or deny it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

Mode = Literal["allow", "ask", "deny"]

# Defaults by risk. Reading inside folders the user allowed is allowed; anything that can
# change something or reach the network asks first.
DEFAULT_MODES: dict[str, Mode] = {"read": "allow", "create": "allow", "write": "ask", "execute": "ask", "network": "ask"}
# Risks that stay automatic after untrusted content: they cannot change, delete or send anything.
_SAFE_AFTER_UNTRUSTED = {"read", "create"}
SETTINGS_KEY = "permissions"


class Permissions(BaseModel):
    tools_enabled: bool = True
    roots: list[str] = Field(default_factory=list, max_length=20)
    tool_modes: dict[str, Mode] = Field(default_factory=dict)


class _ToolLike(Protocol):
    name: str
    risk: str


@dataclass(frozen=True)
class Decision:
    mode: Mode
    reason: str
    kind: str = "rule"  # why it asks: rule (your setting), danger (safeguard), untrusted (after reading)
    by: str = "policy"  # who allowed it: policy (your setting) or conversation (allowed for this conversation)


def mode_for(tool: _ToolLike, permissions: Permissions) -> Mode:
    return permissions.tool_modes.get(tool.name) or DEFAULT_MODES.get(tool.risk, "ask")


def decide(
    tool: _ToolLike,
    permissions: Permissions,
    *,
    tainted: bool,
    danger: str | None = None,
    granted: bool = False,
) -> Decision:
    """Allow, ask or deny one tool call.

    Order matters: "never" always wins; then the safeguards — a destructive action, or any
    non-read action after the model has read outside content — always ask, whatever the
    setting and even if allowed for this conversation; then the setting itself.
    """
    mode = mode_for(tool, permissions)
    if mode == "deny":
        return Decision("deny", "Denied by your permission settings")
    if danger:
        return Decision("ask", f"Safeguard: this {danger}", kind="danger")
    if tainted and tool.risk not in _SAFE_AFTER_UNTRUSTED:
        # Outside content (a file, a web page) could be steering the model.
        return Decision("ask", "Safeguard: this follows untrusted content the model has read", kind="untrusted")
    if mode == "allow":
        return Decision("allow", "Allowed by your permission settings")
    if granted:
        return Decision("allow", "You allowed this tool for this conversation", by="conversation")
    return Decision("ask", "Your permission settings ask first")


def offered_tools(
    tools: list[Any], permissions: Permissions, *, images_ready: bool = False, available: frozenset[str] = frozenset()
) -> list[Any]:
    """The tools the model is told about. Denied tools are not offered at all, and neither are
    tools that could not do anything yet (no folder, no image model, nothing indexed, no vault):
    small models choose better from a shorter list."""
    if not permissions.tools_enabled:
        return []
    return [
        tool
        for tool in tools
        if mode_for(tool, permissions) != "deny"
        and (not tool.needs_roots or permissions.roots)
        and (not getattr(tool, "needs_images", False) or images_ready)
        and (getattr(tool, "needs", None) is None or tool.needs in available)
    ]


def load_permissions(store: Any) -> Permissions:
    stored = store.get_settings().get(SETTINGS_KEY) or {}
    try:
        return Permissions.model_validate(stored)
    except ValueError:
        return Permissions()


def save_permissions(store: Any, permissions: Permissions) -> None:
    store.save_settings({SETTINGS_KEY: permissions.model_dump()})

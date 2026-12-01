"""Tool definitions: what a tool is, how its arguments are checked, what it may touch."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from backend.nous import ToolSpec
from backend.praxis.files import FileSandbox

Risk = Literal["read", "write", "execute", "network"]


class ToolError(Exception):
    """A tool could not do what was asked. The message is shown to the model and the user."""


@dataclass
class ToolResult:
    """A tool's answer, plus any library items it produced (shown in the chat)."""

    text: str
    attachments: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ToolContext:
    sandbox: FileSandbox
    workspace: Path | None = None  # working folder for run_python / run_command
    library: Any = None  # the Library of Alexandria (backend.mnemosyne.library.Library)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    risk: Risk
    run: Callable[[dict[str, Any], ToolContext], Awaitable["str | ToolResult"]]
    needs_roots: bool = False  # only offered once the user has allowed a folder
    untrusted_output: bool = False  # output is outside content (e.g. a file the model did not write)

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.parameters)


_JSON_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list}


def validate_arguments(tool: Tool, arguments: dict[str, Any]) -> None:
    """Check arguments against the tool's (flat) JSON schema before anything runs."""
    if not isinstance(arguments, dict):
        raise ToolError("Arguments must be an object")
    properties: dict[str, Any] = tool.parameters.get("properties", {})
    for name in tool.parameters.get("required", []):
        if name not in arguments:
            raise ToolError(f"Missing required argument '{name}'")
    for name, value in arguments.items():
        if name not in properties:
            raise ToolError(f"Unexpected argument '{name}'")
        expected = properties[name].get("type")
        python_type = _JSON_TYPES.get(expected)
        if python_type and (not isinstance(value, python_type) or (expected != "boolean" and isinstance(value, bool))):
            raise ToolError(f"Argument '{name}' must be a {expected}")

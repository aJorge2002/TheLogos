"""Tool definitions: what a tool is, how its arguments are checked, what it may touch."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from backend.nous import ToolSpec
from backend.praxis.files import FileSandbox

# create: makes something new in the Library (e.g. an image) — never changes or deletes anything.
Risk = Literal["read", "create", "write", "execute", "network"]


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
    images: Any = None  # the image engine (backend.poiesis.engine.ImageEngine)
    knowledge: Any = None  # indexed Library and vault notes, memories (backend.mnemosyne.knowledge)
    citations: list[dict[str, Any]] | None = None  # passages cited in this turn (shown under the reply)
    plans: Any = None  # plans the model can propose (backend.praxis.planner.Plans)
    conversation_id: int | None = None  # the conversation the tool was called from
    prospects: Any = None  # the prospect and customer tracker (backend.agora.prospects)
    company: Any = None  # Agora's departments and their work orders (backend.agora.company)
    add_area: Callable[[str], list[str]] | None = None  # describe more tools to the model (backend.praxis.selection)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    risk: Risk
    run: Callable[[dict[str, Any], ToolContext], Awaitable["str | ToolResult"]]
    needs_roots: bool = False  # only offered once the user has allowed a folder
    untrusted_output: bool = False  # output is outside content (e.g. a file the model did not write)
    needs_images: bool = False  # only offered when an image model is installed
    needs: str | None = None  # only offered when this is available: "knowledge", "vault" or "vault_write"
    hands_off: bool = False  # starts background work: once it succeeds, the model answers without more tools
    volatile: bool = False  # a read whose answer changes by itself (the time, work in the background): never reused
    timeout_s: float = 30.0

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.parameters)


def read_on(text: str, offset: Any) -> str:
    """The rest of a text from ``offset``: long results are shortened for the model, which can ask for more."""
    start = max(0, int(offset or 0))
    if start and start >= len(text):
        raise ToolError(f"There is nothing after character {start:,}: it has {len(text):,}")
    return text[start:]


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

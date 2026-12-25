"""What one reply has done so far: finds repeats, notices when nothing new comes in, and can say
truthfully what was done when the model cannot."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from backend.nous import ToolCall
from backend.praxis.limits import AgentLimits
from backend.praxis.tools import Tool

FOUND_SHOWN = 6  # results quoted in the fallback summary
FOUND_CHARS = 400
BROKEN_AFTER = 3  # unexpected failures or timeouts of one tool in one reply


def call_key(call: ToolCall) -> str:
    return f"{call.name} {json.dumps(call.arguments, sort_keys=True, ensure_ascii=False)}"


@dataclass
class Entry:
    call: ToolCall
    outcome: str  # ok | error | denied
    result: str


@dataclass
class Repeat:
    """Why a call is not run (again), and what the model is told instead."""

    result: str
    outcome: str
    note: str  # for the audit log
    decision: str = "allowed"


class Ledger:
    def __init__(self, limits: AgentLimits) -> None:
        self.limits = limits
        self.entries: list[Entry] = []
        self.idle = 0  # steps in a row without anything new
        self.failing = 0  # steps in a row in which nothing worked
        self._reads: dict[str, tuple[str, str]] = {}  # call → (call id, result), while nothing has changed since
        self._failed: dict[str, str] = {}  # calls that cannot work, while nothing has changed since
        self._denied: dict[str, str] = {}
        self._breakdowns: dict[str, int] = {}  # tool → times it broke, whatever it was asked
        self._seen: set[tuple[str, str]] = set()
        self._step: list[bool | None] = []  # this step's calls: brought something new / nothing new / failed (None)

    def repeat(self, call: ToolCall, shortened: set[str]) -> Repeat | None:
        """The answer to a call that need not run. ``shortened``: calls whose results the model no
        longer sees in full (those are given again, from memory)."""
        key = call_key(call)
        if key in self._denied:
            return Repeat(f"{self._denied[key]} Do not ask for it again; answer without it.", "denied", "repeat of a denied call", "denied")
        if key in self._failed:
            return Repeat(
                f"{self._failed[key]}\nThis exact call already failed; it was not tried again. Try something different, or answer with what you have.",
                "error", "repeat of a failed call", "blocked",
            )
        if self._breakdowns.get(call.name, 0) >= BROKEN_AFTER:
            return Repeat(
                f"Error: '{call.name}' keeps failing, so it was not tried again. Do without it in this reply, and tell the user.",
                "error", "the tool keeps failing", "blocked",
            )
        if key in self._reads:
            call_id, result = self._reads[key]
            if call_id in shortened:
                self._reads[key] = (call.id, result)
                return Repeat(result, "ok", "repeat: the earlier result was given again")
            return Repeat(
                "You already have this result, unchanged: it is above. Use it, or answer now.",
                "ok", "repeat: the earlier result still applies",
            )
        return None

    def record(self, call: ToolCall, tool: Tool | None, outcome: str, result: str, *, final: bool) -> None:
        """A call was run, refused or failed. ``final``: trying the same again cannot help."""
        key = call_key(call)
        self.entries.append(Entry(call, outcome, result))
        if outcome == "error" and not final:
            self._breakdowns[call.name] = self._breakdowns.get(call.name, 0) + 1
        if outcome == "denied":
            self._denied[key] = result
        elif tool is not None and tool.risk != "read":
            # Something may have changed: what was read before may no longer be true.
            self._reads.clear()
            self._failed.clear()
        elif outcome == "ok" and tool is not None and not tool.volatile:
            self._reads[key] = (call.id, result)
        elif outcome == "error" and final:
            self._failed[key] = result
        if outcome == "ok":
            self._step.append((key, result) not in self._seen)
            self._seen.add((key, result))
        else:
            self._step.append(None)

    def repeated(self) -> None:
        self._step.append(False)

    def end_step(self) -> None:
        if any(self._step):
            self.idle = self.failing = 0
        elif False in self._step:
            self.idle += 1
        else:
            self.failing += 1
        self._step = []

    @property
    def stuck(self) -> bool:
        return self.idle >= self.limits.repeat_steps or self.idle + self.failing >= self.limits.failed_steps

    def summary(self, why: str) -> str:
        """What was done, found and not possible, from the record alone: used when the model cannot
        write the answer itself."""
        done = [e for e in self.entries if e.outcome == "ok"]
        failed = [e for e in self.entries if e.outcome != "ok"]
        parts = [f"I could not write a complete answer: {why}. This is what I have so far."]
        if done:
            parts.append(f"**Done** ({len(done)})\n" + "\n".join(f"- {_describe(e.call)}" for e in done[-20:]))
            parts.append("**Found**\n" + "\n\n".join(f"{_describe(e.call)}:\n{_quote(e.result)}" for e in done[-FOUND_SHOWN:]))
        if failed:
            parts.append("**Did not work**\n" + "\n".join(f"- {_describe(e.call)}: {_first_line(e.result)}" for e in failed[-10:]))
        parts.append("Send “continue” and I will carry on from here.")
        return "\n\n".join(parts)


def _describe(call: ToolCall) -> str:
    details = ", ".join(str(v) for v in call.arguments.values() if isinstance(v, (str, int, float)))
    details = " ".join(details.replace("`", "'").split())
    name = call.name.replace("_", " ")
    return f"{name} `{details[:80]}{'…' if len(details) > 80 else ''}`" if details else name


def _first_line(text: str) -> str:
    return re.sub(r"^Error: ", "", text.strip().splitlines()[0])[:200] if text.strip() else "no result"


def _quote(text: str) -> str:
    text = text.strip()
    shown = text[:FOUND_CHARS] + ("…" if len(text) > FOUND_CHARS else "")
    return "\n".join(f"> {line}" for line in shown.splitlines() if line.strip()) or "> (empty)"

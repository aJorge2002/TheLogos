"""Which tools the model is told about in a chat.

Describing every tool takes about 4,000 tokens, which a model on this computer needs 15 seconds or more to
read before its first word, even for "hi". So a chat starts with what the messages call for, found with
plain word matching (no extra model call), and one small tool, ``more_tools``, with which the model can
add any other area itself. Nothing is taken away: every permitted tool stays one call away, and calling a
permitted tool that was not described simply works.

Areas only ever get added during a chat, and are derived from its messages: the tool list, and with it the
beginning of the prompt, stays the same from reply to reply and the model does not read it again.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from backend.praxis.tools import Tool, ToolContext, ToolError

MORE_TOOLS = "more_tools"

AREAS: dict[str, tuple[str, tuple[str, ...]]] = {
    "knowledge": ("search the user's own notes and documents, remember a fact", ("search_knowledge", "remember")),
    "notes": ("list, read and write notes in the user's Obsidian vault", ("search_knowledge", "list_notes", "read_note", "write_note")),
    "files": ("list, read and write files in the user's folders, see the Library's files", ("list_directory", "read_file", "write_file", "library_catalog")),
    "code": ("run Python or a PowerShell command, analyse data", ("run_python", "run_command", "library_catalog", "read_file")),
    "images": ("create or edit images, compose marketing images", ("generate_image", "compose_marketing", "library_catalog")),
    "business": (
        "websites, outreach emails, prospects and customers, what the departments are doing",
        ("assign_work", "company_status", "find_prospects", "add_prospect", "update_prospect"),
    ),
    "plans": ("propose work in several steps or on a schedule", ("propose_plan",)),
    "time": ("the current time", ("current_time",)),
}
_KNOWN = {name for _, names in AREAS.values() for name in names}

_WORDS: dict[str, str] = {
    "knowledge": (
        r"remember|forget|my|our|ours|mine|we|did i|have i|do i|i (?:said|told|wrote|decided|mentioned)|knowledge|"
        r"look (?:it |this |that )?up|search|decided|decision|last (?:time|week|month|year)"
    ),
    "notes": r"notes?|obsidian|vault|second brain|journal",
    "files": r"files?|folders?|director(?:y|ies)|documents?|docs?|library|pdfs?|uploads?|uploaded|downloads?|desktop|save (?:it|this|that|them)|read (?:the|this|that)|attached|attachment",
    "code": (
        r"python|powershell|scripts?|terminal|command line|run (?:this|the|a|my)|execute|csv|excel|xlsx|spreadsheets?|data ?sets?|dataframe|"
        r"plot|chart|graph|disk|processes|installed|(?:my|this) (?:pc|computer|laptop|machine)|analy[sz]e"
    ),
    "images": r"images?|pictures?|photos?|photographs?|illustrations?|logos?|draw|drawing|paint|banner|posters?|flyers?|instagram|wallpaper|marketing",
    "business": (
        r"web ?sites?|web ?pages?|landing pages?|web studio|prospects?|leads?|customers?|clients?|business(?:es)?|outreach|departments?|director|"
        r"sales|follow[- ]?ups?|pipeline|agora|(?:draft|write|send) (?:an? |the )?(?:cold |outreach )?e-?mails?|work orders?|site"
    ),
    "plans": r"plans?|schedule|scheduled|every (?:day|morning|evening|week|month|weekday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d+ hours?)|daily|weekly|weekdays|remind(?:er)?s?|briefing|step by step|automate|automatically",
    "time": r"what time|time is it|current time|right now|what day|today|tonight|tomorrow|clock",
}
_PATTERNS = {area: re.compile(rf"(?<!\w)(?:{words})(?!\w)", re.I) for area, words in _WORDS.items()}
_PATH = re.compile(r"[a-z]:[\\/]|(?<!\w)[\w-]+\.(?:txt|md|csv|tsv|json|pdf|docx?|xlsx?|py|ps1|log|html?|ya?ml|ini|png|jpe?g|webp)(?!\w)", re.I)


def areas_for(history: Iterable[dict[str, Any]]) -> set[str]:
    """The areas a chat's messages call for: by their words, attachments, and tools used before."""
    found: set[str] = set()
    for message in history:
        if message["role"] == "user":
            text = message["content"]
            found.update(area for area, pattern in _PATTERNS.items() if pattern.search(text))
            if _PATH.search(text):
                found.add("files")
            for attachment in message.get("attachments") or []:
                found.update({"images"} if attachment.get("kind") == "image" else {"files", "code"})
        for call in message.get("tool_calls") or []:
            if call["name"] == MORE_TOOLS:
                area = (call.get("arguments") or {}).get("area")
                found.update({area} & AREAS.keys())
            else:
                found.update(area_of(call["name"]))
    return found


_SMALL_TALK = re.compile(
    r"(?:hi|hello|hey|yo|good (?:morning|afternoon|evening|night)|how are you|thanks?|thank you|thx|ok|okay|yes|no|yep|nope|sure|"
    r"great|perfect|nice|cool|awesome|bye|goodbye|see you|there|logos|the logos|very much|so much|a lot|that'?s all|[\s,.!?:;()'’-])+",
    re.I,
)
# Asking for these is asking for thought.
_NEEDS_THOUGHT = re.compile(
    r"(?<!\w)(?:prove|proof|calculate|compute|solve|compare|versus|vs|trade-?offs?|pros and cons|analy[sz]e|design|debug|refactor|"
    r"code|function|bug|algorithm|optimi[sz]e|strategy|strategic|plan|puzzle|riddle|logic|reason(?:ing)?|step by step|carefully|"
    r"how (?:many|much)|evaluate|critique|estimate|probability|derive)(?!\w)|\d\s*[-+*/×÷^%=]\s*\d",
    re.I,
)
SIMPLE_CHARS = 240


def small_talk(text: str) -> bool:
    return bool(_SMALL_TALK.fullmatch(text.strip()))


_PLACE = re.compile(r"(?<!\w)(?:folders?|director(?:y|ies)|desktop|downloads?)(?!\w)", re.I)


def names_a_place(text: str) -> bool:
    """The message points at a folder or a file by name: the answer is there, not in similar notes."""
    return bool(_PLACE.search(text) or _PATH.search(text))


def simple(text: str) -> bool:
    """A short message that asks for no working out: the model answers, or picks its tools, straight away.
    Measured on the owner's laptop: reasoning took 69 to 175 s to choose the tool for a website request
    that was chosen in 4 s without it. Longer messages, and those that name a problem to work out, keep it."""
    return len(text) <= SIMPLE_CHARS and "\n" not in text.strip() and not _NEEDS_THOUGHT.search(text)


def area_of(tool: str) -> set[str]:
    """The first area with this tool (a set, empty for tools outside the areas)."""
    return {next(area for area, (_, names) in AREAS.items() if tool in names)} if tool in _KNOWN else set()


def described(tools: list[Tool], areas: set[str]) -> list[Tool]:
    """The offered tools to describe to the model. Without ``more_tools`` (the owner denied it) all of them."""
    if not any(tool.name == MORE_TOOLS for tool in tools):
        return tools
    wanted = {name for area in areas for name in AREAS[area][1]}
    missing = missing_areas(tools, areas)
    return [t for t in tools if t.name in wanted or t.name not in _KNOWN and (t.name != MORE_TOOLS or missing)]


HAND_OVER = (
    "Websites and outreach emails for businesses are made by the user's own departments, not by you. When the user wants "
    "one made or changed, call assign_work straight away, without looking anything up first, with everything they told you about each business in 'businesses', then say it has started. Do not design "
    "it, write its code or make its pictures here, unless the user asks for exactly that."
)


def guidance(described_tools: Iterable[str]) -> str:
    """What the model must know about the tools it has, beyond their descriptions."""
    return HAND_OVER if "assign_work" in described_tools else ""


def missing_areas(tools: list[Tool], areas: set[str]) -> dict[str, str]:
    """Areas that would add at least one offered tool, with what they are for."""
    offered = {tool.name for tool in tools}
    have = {name for area in areas for name in AREAS[area][1]}
    return {area: about for area, (about, names) in AREAS.items() if area not in areas and (set(names) & offered) - have}


async def more_tools(arguments: dict[str, Any], context: ToolContext) -> str:
    if context.add_area is None:
        raise ToolError("Every tool is available already")
    added = context.add_area(str(arguments["area"]))
    return f"You can now use: {', '.join(added)}. Call the one you need."


def selection_tools() -> list[Tool]:
    return [
        Tool(
            name=MORE_TOOLS,
            description="Get tools you do not have yet. Only when the request needs one; most messages need no tool.",
            parameters={
                "type": "object",
                "properties": {"area": {"type": "string", "enum": list(AREAS), "description": "What for"}},
                "required": ["area"],
            },
            risk="read",
            run=more_tools,
        )
    ]

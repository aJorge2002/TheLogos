"""Business tools for the model: find, add and update prospects; and the daily briefing plan.

Finding is a read. Adding and updating change records, so they ask the user first (risk "write"),
as the owner chose: the agent prepares, the user approves.
"""

from __future__ import annotations

from typing import Any

from backend.agora.prospects import STAGE_LABELS, STAGES, ProspectError
from backend.praxis.tools import Tool, ToolContext, ToolError

BRIEFING_TITLE = "Daily briefing"
BRIEFING_SCHEDULE = "weekdays 08:00"
BRIEFING_STEPS = [
    {
        "title": "Follow-ups due",
        "instruction": (
            "Use find_prospects with due set to true to list the prospects whose follow-up is due today or overdue, "
            "then find_prospects with stage 'replied' for anyone waiting on an answer. For each give name, stage, next "
            "action and follow-up date. If there are none, say so."
        ),
    },
    {
        "title": "Open tasks in my notes",
        "instruction": (
            "Use search_knowledge (scope: notes) to find open tasks, priorities and deadlines for this week in the "
            "user's notes. List the most important ones with their source numbers. If nothing relevant turns up, say so."
        ),
    },
    {
        "title": "Write the briefing",
        "instruction": (
            "Write today's briefing for the user from the results above, in Markdown: a one-line headline, '## Top 3', "
            "'## Follow-ups', '## Suggested next actions' (at most 5, concrete). Under 250 words. Use only facts from "
            "the results above; do not invent any."
        ),
    },
]


def _prospects(context: ToolContext) -> Any:
    if context.prospects is None:
        raise ToolError("The prospect tracker is not available")
    return context.prospects


def _line(p: dict[str, Any]) -> str:
    parts = [f"#{p['id']} {p['name']}", STAGE_LABELS[p["stage"]]]
    if p["category"]:
        parts.append(p["category"])
    if p["location"]:
        parts.append(p["location"])
    parts.append(f"website: {p['website']}" if p["website"] else "no website")
    if p["contact"] or p["email"] or p["phone"]:
        parts.append("contact: " + ", ".join(x for x in (p["contact"], p["email"], p["phone"]) if x))
    if p["next_action"]:
        parts.append(f"next: {p['next_action']}")
    if p["follow_up_on"]:
        parts.append(f"follow up {p['follow_up_on']}{' (due)' if p['due'] else ''}")
    return " · ".join(parts)


async def find_prospects(arguments: dict[str, Any], context: ToolContext) -> str:
    prospects = _prospects(context)
    try:
        found = prospects.list(
            query=str(arguments.get("query") or ""),
            stage=arguments.get("stage") or None,
            due=bool(arguments.get("due")),
            without_website=bool(arguments.get("without_website")),
            limit=max(1, min(int(arguments.get("limit", 25)), 100)),
        )
    except ProspectError as exc:
        raise ToolError(str(exc)) from None
    if not found:
        return "No prospects match."
    pipeline = ", ".join(f"{STAGE_LABELS[s]} {n}" for s, n in prospects.pipeline().items() if n)
    return f"{len(found)} prospect(s) (pipeline: {pipeline}):\n" + "\n".join(_line(p) for p in found)


async def add_prospect(arguments: dict[str, Any], context: ToolContext) -> str:
    try:
        prospect = _prospects(context).create(arguments, origin="agent", source="agent")
    except ProspectError as exc:
        raise ToolError(str(exc)) from None
    return f"Added {_line(prospect)}"


async def update_prospect(arguments: dict[str, Any], context: ToolContext) -> str:
    prospects = _prospects(context)
    changes = {k: v for k, v in arguments.items() if k not in ("id", "note")}
    try:
        prospect = prospects.update(int(arguments["id"]), changes, origin="agent", note=str(arguments.get("note") or ""))
    except KeyError:
        raise ToolError(f"No prospect #{arguments['id']}; use find_prospects") from None
    except ProspectError as exc:
        raise ToolError(str(exc)) from None
    return f"Updated {_line(prospect)}"


_FIELDS = {
    "category": {"type": "string", "description": "e.g. bakery, plumber"},
    "location": {"type": "string", "description": "Address or town"},
    "contact": {"type": "string", "description": "The person to talk to"},
    "email": {"type": "string"},
    "phone": {"type": "string"},
    "website": {"type": "string", "description": "Their website; leave empty if they have none"},
    "next_action": {"type": "string", "description": "What happens next, e.g. 'Send site preview'"},
    "follow_up_on": {"type": "string", "description": "Date to follow up, YYYY-MM-DD"},
}


def business_tools() -> list[Tool]:
    return [
        Tool(
            name="find_prospects",
            description=(
                "Look up the user's prospects and customers (local businesses they may build websites for): by words, "
                "stage, follow-ups that are due, or businesses without a website. Stages: " + ", ".join(STAGES) + "."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Words in the name, category, location, contact or notes"},
                    "stage": {"type": "string", "enum": list(STAGES)},
                    "due": {"type": "boolean", "description": "Only those whose follow-up is today or overdue"},
                    "without_website": {"type": "boolean", "description": "Only businesses without a website"},
                    "limit": {"type": "integer", "description": "At most this many (default 25)"},
                },
            },
            risk="read",
            run=find_prospects,
            needs="prospects",
        ),
        Tool(
            name="add_prospect",
            description="Add a business to the user's prospect tracker (the user approves each one).",
            parameters={
                "type": "object",
                "properties": {"name": {"type": "string", "description": "Business name"}, **_FIELDS, "notes": {"type": "string"}},
                "required": ["name"],
            },
            risk="write",
            run=add_prospect,
        ),
        Tool(
            name="update_prospect",
            description=(
                "Update a prospect (the user approves each change): move it to another stage, set the next action or "
                "follow-up date, fill in contact details, or add a note to its history."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "id": {"type": "integer", "description": "The prospect's number (from find_prospects)"},
                    "stage": {"type": "string", "enum": list(STAGES)},
                    **_FIELDS,
                    "note": {"type": "string", "description": "A note to add to its history"},
                },
                "required": ["id"],
            },
            risk="write",
            run=update_prospect,
            needs="prospects",
        ),
    ]

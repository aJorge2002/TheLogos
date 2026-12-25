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
        "title": "Department status",
        "instruction": (
            "Use company_status to see what each department (Director, Sales, Web Studio, Outreach) is doing: work "
            "queued, in progress, waiting for the user, failed or stuck, and outreach drafts waiting for review. List "
            "what needs the user's attention. If nothing does, say so."
        ),
    },
    {
        "title": "Write the briefing",
        "instruction": (
            "Write today's briefing for the user from the results above, in Markdown: a one-line headline, '## Top 3', "
            "'## Follow-ups', '## Departments', '## Suggested next actions' (at most 5, concrete). Under 250 words. Use only facts from "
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


def _company(context: ToolContext) -> Any:
    if context.company is None:
        raise ToolError("The departments are not available")
    return context.company


async def assign_work(arguments: dict[str, Any], context: ToolContext) -> str:
    from backend.agora.orders import DEPARTMENT_LABELS, KINDS, OrderError

    company = _company(context)
    department = arguments["department"]
    if department not in KINDS or department == "director":
        raise ToolError("department must be one of: sales, web_studio, outreach")
    kind = arguments.get("kind") or next(iter(KINDS[department]))
    if kind not in KINDS[department]:
        raise ToolError(f"{DEPARTMENT_LABELS[department]} does: {', '.join(KINDS[department])}")
    ids = arguments.get("prospect_ids") or []
    names = [str(n) for n in arguments.get("business_names") or [] if str(n).strip()]
    businesses = [b for b in arguments.get("businesses") or [] if isinstance(b, dict) and str(b.get("name") or "").strip()][:50]
    which = arguments.get("which")
    if not ids and not names and not businesses and which != "found_without_website":
        raise ToolError("Say which businesses: businesses (with details), business_names, prospect_ids, or which='found_without_website'")
    change = str(arguments.get("change") or "").strip()[:1000]
    if kind == "revise_site" and not change:
        raise ToolError("Say what to change on the website, in the user's words ('change')")
    if not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        raise ToolError("prospect_ids must be whole numbers (from find_prospects)")
    try:
        order = company.orders.create(
            "director",
            "assign",
            input={"department": department, "kind": kind, "prospect_ids": ids, "business_names": names[:50], "businesses": businesses, "which": which, "change": change},
            created_by="agent",
        )
    except OrderError as exc:
        raise ToolError(str(exc)) from None
    company.wake("director")
    return (
        f"The Director opened order #{order['id']}: {KINDS[department][kind].lower()} by {DEPARTMENT_LABELS[department]} "
        f"for {_who(names, businesses, ids)}. "
        "The departments work on it in the background and hand off to each other; the user follows it under Business → Floor, "
        "and anything to send waits for their approval in Outreach. Nothing is ready to check yet: tell the user it has started."
    )


def _who(names: list[str], businesses: list[dict[str, Any]], ids: list[int]) -> str:
    parts = []
    if businesses:
        parts.append(f"{len(businesses)} business(es) with their details ({', '.join(str(b['name']) for b in businesses[:5])}{'…' if len(businesses) > 5 else ''})")
    if names:
        parts.append(", ".join(names))
    if ids:
        parts.append(f"{len(ids)} prospect(s)")
    return "; ".join(parts) or "every found prospect without a website"


async def company_status(arguments: dict[str, Any], context: ToolContext) -> str:
    return _company(context).summary() or "No work orders yet."


_BRAND = {
    "brand_colors": {"type": "string", "description": "The business's own colours, e.g. 'blue and orange like their vans'"},
    "personality": {"type": "string", "description": "How the business comes across, e.g. 'family-owned, friendly, old-school'"},
    "facts": {"type": "string", "description": "Facts the user vouches for, which the website may state, e.g. 'Serving Jupiter since 1990'"},
}

_FIELDS = {
    "category": {"type": "string", "description": "e.g. bakery, plumber"},
    "location": {"type": "string", "description": "Address or town"},
    "contact": {"type": "string", "description": "The person to talk to"},
    "email": {"type": "string"},
    "phone": {"type": "string"},
    "website": {"type": "string", "description": "Their website; leave empty if they have none"},
    "next_action": {"type": "string", "description": "What happens next, e.g. 'Send site preview'"},
    "follow_up_on": {"type": "string", "description": "Date to follow up, YYYY-MM-DD"},
    **_BRAND,
}


def business_tools() -> list[Tool]:
    return [
        Tool(
            name="assign_work",
            description=(
                "The way to get a website built or changed, or an outreach email drafted: call this first, and do not make "
                "the website, its pictures or its text yourself. The agency's departments do the work in the background "
                "and hand it on: web_studio builds a business a website, photos included (then outreach drafts the email); outreach drafts an outreach email; sales "
                "qualifies a business. Nothing is sent: drafts wait for the user. When the user pastes a list or table of "
                "businesses, pass every row in 'businesses' with all its details (name, location/area, phone, category, "
                "email, and any colours, personality or facts the user gave); otherwise name them, give prospect ids, or "
                "use which='found_without_website'."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "department": {"type": "string", "enum": ["web_studio", "outreach", "sales"]},
                    "kind": {"type": "string", "enum": ["build_site", "revise_site", "draft_email", "qualify"], "description": "Optional; the department's main job by default"},
                    "businesses": {
                        "type": "array",
                        "description": "Businesses with their details, e.g. from a pasted list (new ones are added as prospects)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "category": {"type": "string"},
                                "location": {"type": "string", "description": "Town, area or address"},
                                "phone": {"type": "string"},
                                "email": {"type": "string"},
                                "notes": {"type": "string", "description": "Anything else, e.g. the listing link it came from"},
                                **_BRAND,
                            },
                            "required": ["name"],
                        },
                    },
                    "business_names": {"type": "array", "items": {"type": "string"}, "description": "Just names (new ones are added as prospects)"},
                    "prospect_ids": {"type": "array", "items": {"type": "integer"}, "description": "Prospect numbers from find_prospects"},
                    "change": {"type": "string", "description": "For revise_site: what the user wants changed on the finished website, in their words"},
                    "which": {"type": "string", "enum": ["found_without_website"], "description": "Every prospect at stage 'found' with no website"},
                },
                "required": ["department"],
            },
            risk="create",  # it only queues work; anything sent or published waits for the user
            run=assign_work,
            needs="company",
            hands_off=True,
        ),
        Tool(
            name="company_status",
            description="What the agency's departments (Director, Sales, Web Studio, Outreach) are working on, what waits for the user, and what failed.",
            parameters={"type": "object", "properties": {}},
            risk="read",
            run=company_status,
            needs="company",
            volatile=True,
        ),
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
                "follow-up date, fill in contact details, record its colours, personality or facts the user knows (Web "
                "Studio uses them on the website), or add a note to its history."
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

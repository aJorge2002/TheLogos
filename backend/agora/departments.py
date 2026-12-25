"""What each department does with each kind of work order (Web Studio and Outreach have their own
modules; Sales and the Director are small)."""

from __future__ import annotations

from typing import Any

from backend.agora.company import Company, DepartmentError, Outcome, today_line
from backend.agora.orders import DEPARTMENTS, KINDS


# --- Sales -----------------------------------------------------------------------------------------


def _validate_qualification(data: dict[str, Any]) -> dict[str, Any]:
    category = " ".join(str(data.get("category") or "").split()).lower()[:80]
    if not category:
        raise ValueError("'category' is missing")
    return {"category": category, "reason": " ".join(str(data.get("reason") or "").split())[:300]}


async def qualify(company: Company, order: dict[str, Any]) -> Outcome:
    """A business with only a name: work out its trade, then hand it to Web Studio if it has no website."""
    prospect = company.prospects.get(order["prospect_id"]) if order["prospect_id"] else None
    if prospect is None:
        raise DepartmentError("This order has no business to qualify")
    if not prospect["category"]:
        company.progress(order, f"Qualifying {prospect['name']}")
        prompt = "\n".join(
            [
                today_line(),
                "You work in Sales at a small web-design agency. Qualify this local business from its name.",
                f"Business name: {prospect['name']}",
                f"Location: {prospect['location'] or 'unknown'}",
                'Reply with JSON only: {"category": "<likeliest trade in 1-3 words>", "reason": "<one short sentence>"}',
            ]
        )
        found, _ = await company.ask_json(order, prompt, _validate_qualification)
        company.prospects.update(prospect["id"], {"category": found["category"]}, origin="agent", note=f"Sales assumed the trade: {found['category']}. {found['reason']}")
        prospect = company.prospects.get(prospect["id"])
    if prospect["website"]:
        return Outcome("done", f"{prospect['name']} already has a website", qualified=True, has_website=True)
    company.handoff(order, "web_studio", "build_site", {"category": prospect["category"]})
    return Outcome("done", f"Qualified: {prospect['category']}, no website", qualified=True, has_website=False)


async def find_contact(company: Company, order: dict[str, Any]) -> Outcome:
    """Sent back by Outreach. Without web access (a later connection), this asks the owner."""
    prospect = company.prospects.get(order["prospect_id"]) if order["prospect_id"] else None
    if prospect is None:
        raise DepartmentError("This order has no business")
    if prospect["email"] or prospect["phone"]:
        return Outcome("done", "Contact details are on file")
    return Outcome("waiting_owner", f"Add an email or phone number for {prospect['name']} in Prospects, then press Done")


async def follow_up(company: Company, order: dict[str, Any]) -> Outcome:
    """Due on its date: if they have not replied, Outreach drafts a short follow-up."""
    prospect = company.prospects.get(order["prospect_id"]) if order["prospect_id"] else None
    if prospect is None:
        raise DepartmentError("This order has no business")
    if prospect["stage"] != "contacted":
        return Outcome("done", f"No follow-up needed ({prospect['stage'].replace('_', ' ')})")
    company.handoff(order, "outreach", "draft_follow_up", {"draft_id": order["input"].get("draft_id")}, always=True)
    return Outcome("done", "Follow-up due — Outreach is drafting it")


# --- Director --------------------------------------------------------------------------------------


async def assign(company: Company, order: dict[str, Any]) -> Outcome:
    """Open orders for another department, for a set of businesses the owner described."""
    spec = order["input"]
    department, kind = spec.get("department"), spec.get("kind")
    if department not in DEPARTMENTS or department == "director" or kind not in KINDS.get(department, {}):
        raise DepartmentError("The Director was not told which department and kind of work to assign")
    ids = [int(i) for i in spec.get("prospect_ids") or []]
    if spec.get("which") == "found_without_website":
        ids += [p["id"] for p in company.prospects.list(stage="found", without_website=True, limit=200)]
    names = [str(n) for n in spec.get("business_names") or []]
    for name in names:
        ids.append(company.prospect_for_name(name, origin="agent")["id"])
    for details in spec.get("businesses") or []:  # a pasted list: names with their details
        if isinstance(details, dict) and str(details.get("name") or "").strip():
            ids.append(company.upsert_business(details, origin="agent")["id"])
    ids = list(dict.fromkeys(ids))
    if not ids:
        return Outcome("done", "No businesses matched; nothing assigned", created=[])
    created = []
    for prospect_id in ids:
        company.progress(order, f"Assigning {len(created) + 1} of {len(ids)}")
        child = company.handoff({**order, "prospect_id": prospect_id}, department, kind, {"reason": spec["change"]} if spec.get("change") else {}, always=True)
        if child:
            created.append(child["id"])
    return Outcome("done", f"Opened {len(created)} order(s) for {department.replace('_', ' ').title()}", created=created)


def handlers() -> dict[tuple[str, str], Any]:
    from backend.agora import outreach, webstudio

    return {
        ("director", "assign"): assign,
        ("sales", "qualify"): qualify,
        ("sales", "find_contact"): find_contact,
        ("sales", "follow_up"): follow_up,
        ("web_studio", "build_site"): webstudio.build_site,
        ("web_studio", "revise_site"): webstudio.build_site,
        ("outreach", "draft_email"): outreach.draft_email,
        ("outreach", "draft_follow_up"): outreach.draft_email,
    }

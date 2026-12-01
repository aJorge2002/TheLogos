"""Outreach: a personal email draft per business, approved and sent by the owner.

The Logos never sends anything. Outreach writes the draft in the owner's own style (the vault
note on human-written outreach emails is found automatically), adds the compliance footer
(name, agency, postal address, opt-out) itself rather than trusting the model with it, saves it
and waits. The owner edits, approves, copies it into their mail program, sends it, and marks it
sent: then the prospect becomes *Contacted* and Sales schedules the follow-up.
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from backend.agora.company import Company, DepartmentError, Outcome, today_line
from backend.agora.orders import OrderError

log = logging.getLogger("logos.agora.outreach")

MAX_SUBJECT = 60
MAX_WORDS = 150
MAX_FOLLOW_UP_WORDS = 100
OPT_OUT = "Reply 'no thanks' and I won't contact you again."
STYLE_QUERY = "Human-written outreach emails for PB Automations"
_PRESSURE = re.compile(r"\b(act now|limited time|only today|last chance|don't miss|hurry|expires?|guarantee[ds]?|before it's too late)\b", re.I)
# "urgent" can be a service's name ("Urgent electrical support") in the body, but never in a subject line.
_PRESSURE_SUBJECT = re.compile(r"\b(urgent|important|final notice|re:|fwd?:)", re.I)
_PLACEHOLDER = re.compile(r"\[Add [^\]]+\]")


def words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def footer(profile: dict[str, Any]) -> str:
    lines = [
        "--",
        profile["owner_name"] or "[Add your name]",
        profile["agency_name"] or "[Add your agency name]",
        profile["postal_address"] or "[Add your postal address]",
    ]
    if profile["reply_email"]:
        lines.append(profile["reply_email"])
    lines.append(OPT_OUT)
    return "\n".join(lines)


def make_validator(name: str, limit: int):
    def validate(data: dict[str, Any]) -> dict[str, Any]:
        subject = " ".join(str(data.get("subject") or "").split())
        body = str(data.get("body") or "").strip()
        if not subject or not body:
            raise ValueError("both 'subject' and 'body' are needed")
        if len(subject) > MAX_SUBJECT:
            raise ValueError(f"the subject must be at most {MAX_SUBJECT} characters (it is {len(subject)})")
        if words(body) > limit:
            raise ValueError(f"the body must be at most {limit} words (it has {words(body)})")
        if re.search(r"\[[^\]]{1,40}\]", subject + " " + body):  # seen live: "Hi [First Name],"
            raise ValueError("no [placeholders]: if the contact's name is unknown, greet them generally (e.g. 'Hi there,')")
        pressure = [m.group(0) for m in _PRESSURE.finditer(subject + " " + body)] + [m.group(0) for m in _PRESSURE_SUBJECT.finditer(subject)]
        if pressure:
            raise ValueError(
                "no pressure, false urgency or misleading subject — remove: " + ", ".join(f"'{w}'" for w in dict.fromkeys(pressure))
            )
        if re.search(r"\b(directory|directories|walked past|drove past|google maps|yelp)\b", body, re.I):
            raise ValueError("do not say how or where you found them; say only that you could not find a website for them")
        if OPT_OUT.lower()[:20] in body.lower() or "postal address" in body.lower():
            raise ValueError("leave the signature and footer out; they are added automatically")
        first = name.split()[0].lower().strip("&,.")
        if first not in (subject + " " + body).lower():
            raise ValueError(f"mention the business by name ({name})")
        return {"subject": subject, "body": body}

    return validate


async def style_notes(company: Company) -> str:
    """The owner's own outreach style, from their vault note (if knowledge is set up)."""
    knowledge = getattr(company.app.state, "knowledge", None)
    if knowledge is None or "knowledge" not in knowledge.available():
        return ""
    try:
        found = await knowledge.search(STYLE_QUERY, k=8)
    except Exception as exc:
        log.info("Style search failed: %s", exc)
        return ""
    mine = [p for p in found if "outreach" in (p["title"] or "").lower() or "outreach" in (p["ref"] or "").lower()]
    return "\n\n".join(" ".join(p["text"].split())[:900] for p in mine[:3])


def email_prompt(prospect: dict[str, Any], site: dict[str, Any] | None, profile: dict[str, Any], style: str, handoff: dict[str, Any]) -> str:
    content = (site or {}).get("content") or {}
    services = ", ".join(handoff.get("services") or [s["title"] for s in content.get("services", [])])
    lines = [
        today_line(),
        "You work in Outreach at a small web-design agency. Write a first email to a local business that has no website,",
        "telling them we already built one for them. The owner of the agency will read, edit and send it themselves.",
        "",
        f"Business: {prospect['name']}" + (f" ({prospect['category']})" if prospect["category"] else ""),
        f"Location: {prospect['location'] or 'unknown'}",
        f"Contact person: {prospect['contact'] or 'unknown (use a friendly general greeting)'}",
        f"The site we built: headline \"{handoff.get('headline') or content.get('hero_headline', '')}\"; sections on {services}.",
        "A screenshot of the site will be attached to the email.",
        f"Our offer: {profile['offer']}",
        f"Signed by: {profile['owner_name'] or 'the agency owner'}" + (f", {profile['agency_name']}" if profile["agency_name"] else ""),
    ]
    if style:
        lines += ["", "How the owner writes outreach emails (match this style and tone; do not copy it word for word):", style]
    lines += [
        "",
        "Rules:",
        f"- Subject: at most {MAX_SUBJECT} characters, honest and specific (it must not pretend to be a reply or an order).",
        f"- Body: at most {MAX_WORDS} words. Short, human, plain, no hype, no false urgency.",
        "- Mention one specific thing about their business or trade, say the site is already built and the preview is attached,",
        "  state the offer, and end with one clear call to action (e.g. reply to see it live).",
        "- Open with the one fact we can stand behind: we could not find a website for them. Do not say how or where you",
        "  found them (no 'local directories', 'I walked past'), and do not invent facts about them (reviews, years, awards).",
        "- No promises about results. End with a short closing such as 'Thanks,' and NO name or signature: the signature,",
        "  address and unsubscribe line are added automatically.",
        "",
        'Reply with JSON only: {"subject": "...", "body": "..."}',
    ]
    return "\n".join(lines)


def follow_up_prompt(prospect: dict[str, Any], previous: dict[str, Any] | None, profile: dict[str, Any], style: str) -> str:
    lines = [
        today_line(),
        "You work in Outreach at a small web-design agency. Write a short, friendly follow-up to an email sent earlier",
        "to a local business about a website we built for them. They have not replied.",
        "",
        f"Business: {prospect['name']}" + (f" ({prospect['category']})" if prospect["category"] else ""),
        f"Contact person: {prospect['contact'] or 'unknown (use a friendly general greeting)'}",
        f"Earlier email subject: {(previous or {}).get('subject') or 'about their new website'}",
        f"Our offer: {profile['offer']}",
        f"Signed by: {profile['owner_name'] or 'the agency owner'}",
    ]
    if style:
        lines += ["", "How the owner writes (match the tone):", style]
    lines += [
        "",
        "Rules:",
        f"- Subject at most {MAX_SUBJECT} characters (e.g. 'Re:' is not allowed: be honest). Body at most {MAX_FOLLOW_UP_WORDS} words.",
        "- Polite, no pressure, no false urgency; one easy call to action. End with 'Thanks,' and no name: the signature and",
        "  unsubscribe line are added automatically.",
        "",
        'Reply with JSON only: {"subject": "...", "body": "..."}',
    ]
    return "\n".join(lines)


def save_markdown(site: dict[str, Any] | None, draft: dict[str, Any], root: Path) -> str | None:
    if not site:
        return None
    folder = Path(site["folder"]).resolve()
    if folder.parent != root.resolve():
        return None
    target = folder / "outreach" / f"{date.today().isoformat()}{'-follow-up' if draft['kind'] == 'follow_up' else ''}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# {draft['subject']}\n\n{draft['body']}\n", encoding="utf-8")
    return str(target)


async def draft_email(company: Company, order: dict[str, Any]) -> Outcome:
    prospect = company.prospects.get(order["prospect_id"]) if order["prospect_id"] else None
    if prospect is None:
        raise DepartmentError("This order has no business to write to")
    follow_up = order["kind"] == "draft_follow_up"
    site = company.sites.for_prospect(prospect["id"])
    if not follow_up:
        if site is None or site["status"] != "ready":
            company.handoff(order, "web_studio", "build_site", {"reason": "Outreach needs a finished site first"}, back=True, always=True)
            return Outcome("done", "No finished site yet — sent back to Web Studio", sent_back="web_studio")
        services = (site["content"] or {}).get("services") or []
        if len(services) < 3 and not order["input"].get("sent_back"):
            company.handoff(order, "web_studio", "revise_site", {"reason": "The site needs a services section with at least three services"}, back=True, always=True)
            return Outcome("done", "The site lacks a services section — sent back to Web Studio", sent_back="web_studio")
    existing = company.drafts.for_order(order["id"])
    if existing is None:
        company.progress(order, "Reading the owner's style notes")
        profile = company.profile()
        style = await style_notes(company)
        company.progress(order, "Writing the follow-up" if follow_up else "Writing the email")
        if follow_up:
            sent = [d for d in company.drafts.list(status="sent") if d["prospect_id"] == prospect["id"]]
            prompt = follow_up_prompt(prospect, sent[0] if sent else None, profile, style)
            limit = MAX_FOLLOW_UP_WORDS
        else:
            prompt = email_prompt(prospect, site, profile, style, order["input"])
            limit = MAX_WORDS
        written, model = await company.ask_json(order, prompt, make_validator(prospect["name"], limit))
        body = written["body"].rstrip() + "\n\n" + footer(profile)
        existing = company.drafts.create(
            prospect["id"], site_id=site["id"] if site else None, order_id=order["id"], kind="follow_up" if follow_up else "first",
            subject=written["subject"], body=body,
        )
        saved = save_markdown(site, existing, company.sites_root)
        company.progress(order, "Draft ready", draft_id=existing["id"], model=model, markdown=saved, style_used=bool(style))
        if not prospect["email"] and not prospect["phone"]:
            company.handoff(order, "sales", "find_contact", {"reason": f"No email address or phone number for {prospect['name']}"}, back=True)
    return Outcome("waiting_owner", f"Draft waiting for your review: {existing['subject']}", draft_id=existing["id"])


# --- the owner's actions on drafts -----------------------------------------------------------------


def _draft(company: Company, draft_id: int) -> dict[str, Any]:
    draft = company.drafts.get(draft_id)
    if draft is None:
        raise KeyError(draft_id)
    return draft


def edit(company: Company, draft_id: int, subject: str | None, body: str | None) -> dict[str, Any]:
    draft = _draft(company, draft_id)
    if draft["status"] not in ("draft", "approved"):
        raise OrderError("Only a draft that has not been sent can be changed")
    changes: dict[str, Any] = {}
    if subject is not None:
        subject = " ".join(subject.split())
        if not subject or len(subject) > 120:
            raise OrderError("The subject needs 1–120 characters")
        changes["subject"] = subject
    if body is not None:
        if not body.strip():
            raise OrderError("The email needs a body")
        changes["body"] = body.strip()[:10000]
    if changes:
        changes["status"] = "draft"  # a changed email is approved again
        draft = company.drafts.update(draft_id, **changes)
    return draft


def approve(company: Company, draft_id: int) -> dict[str, Any]:
    draft = _draft(company, draft_id)
    if draft["status"] != "draft":
        raise OrderError(f"A {draft['status']} draft cannot be approved")
    missing = _PLACEHOLDER.findall(draft["subject"] + "\n" + draft["body"])
    if missing:
        raise OrderError("Fill in the placeholders first: " + ", ".join(dict.fromkeys(missing)) + " (your details go in Business → Settings)")
    if OPT_OUT not in draft["body"]:
        raise OrderError(f"Keep the opt-out line in the email: \"{OPT_OUT}\"")
    return company.drafts.update(draft_id, status="approved")


def mark_sent(company: Company, draft_id: int) -> dict[str, Any]:
    """The owner sent it. The prospect becomes Contacted and Sales schedules the follow-up."""
    from backend.mnemosyne.store import utcnow

    draft = _draft(company, draft_id)
    if draft["status"] != "approved":
        raise OrderError("Approve the draft before marking it sent")
    draft = company.drafts.update(draft_id, status="sent", sent_at=utcnow())
    profile = company.profile()
    follow_up_on = (date.today() + timedelta(days=profile["follow_up_days"])).isoformat()
    prospect = company.prospects.get(draft["prospect_id"])
    changes: dict[str, Any] = {"follow_up_on": follow_up_on, "next_action": f"Follow up on {follow_up_on}"}
    if prospect and prospect["stage"] in ("found", "site_built"):
        changes["stage"] = "contacted"
    what = "Follow-up" if draft["kind"] == "follow_up" else "Outreach email"
    company.prospects.update(draft["prospect_id"], changes, origin="user", note=f"{what} sent: {draft['subject']}")
    order = company.orders.get(draft["order_id"]) if draft["order_id"] else None
    if order and order["status"] in ("waiting_owner", "queued", "running"):
        company.orders.set(order["id"], "done", progress="Sent by you", finished_at=utcnow())
    if draft["kind"] == "first":
        parent = order or {"id": None, "department": "outreach", "prospect_id": draft["prospect_id"]}
        company.handoff(parent, "sales", "follow_up", {"draft_id": draft_id, "due": follow_up_on}, not_before=follow_up_on, always=True)
    return draft


def discard(company: Company, draft_id: int) -> dict[str, Any]:
    from backend.mnemosyne.store import utcnow

    draft = _draft(company, draft_id)
    if draft["status"] == "sent":
        raise OrderError("A sent email cannot be discarded")
    draft = company.drafts.update(draft_id, status="discarded")
    order = company.orders.get(draft["order_id"]) if draft["order_id"] else None
    if order and order["status"] in ("waiting_owner", "queued", "running"):
        company.orders.set(order["id"], "cancelled", progress="Draft discarded by you", finished_at=utcnow())
    return draft

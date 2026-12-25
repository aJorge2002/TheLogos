"""Web Studio: business name in → finished one-page website out.

Phases (each is stored in the order's result as it finishes, so a restart resumes at the next):

    understand → brief → copy → photos (one at a time) → build + checks → preview → publish

Everything is made in a staging folder (``.staging``) and moved into place at the end, so the site
that is live keeps working while the next version is built, and stays if that build fails.

The owner gives only the business name. The design brief is automatic: the design lectures in
the Library are searched for principles and patterns, and the trade picks a theme encoded from
the reference screenshots (backend/agora/sitebuilder.py). The copy never invents facts; unknown
contact details become visible placeholders and are listed in the handoff as missing.

Files are written only inside the websites folder (LOGOS_SITES_DIR), one subfolder per business.
Rebuilding keeps the previous version in ``versions/<timestamp>/``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from html import escape as html_escape
from pathlib import Path
from typing import Any

import anyio

from backend.agora.company import Company, DepartmentError, Outcome, today_line
from backend.agora.sitebuilder import THEMES, accent_from_colors, choose_theme, on_accent, render_site
from backend.agora.sitecheck import check_page
from backend.mnemosyne.store import utcnow

log = logging.getLogger("logos.agora.web_studio")

PHOTO_SLOTS = ("hero", "service1", "service2", "service3")
# The copy has many checks, and seen live an 8B model's single repair fixed one problem and made
# another ("Experts", then "emergencies"). A few more tries cost a minute; a failed build costs a retry.
COPY_REPAIRS = 3
PHOTO_MAX_WIDTH = 1600
PHOTO_NEGATIVE = (
    "text, letters, words, logo, signage, website, web page, user interface, screenshot, banner, menu bar, watermark, "
    "blurry, low quality, distorted, deformed, extra fingers, bad anatomy, "
    "stock photo, posed, smiling at camera, glossy, oversaturated, HDR, dramatic lighting, studio lighting, cinematic, "
    "phone, smartphone, holding a phone, mobile phone"
)
SITE_FILES = ("index.html", "images", "preview.png", "preview-mobile.png", "site.json", "README.txt")
STAGING = ".staging"
# A revision keeps the photos unless the owner's request is about them: new ones cost most of a build.
_ABOUT_PHOTOS = re.compile(r"\b(photos?|pictures?|images?|hero shot)\b", re.I)
_ABOUT_COLOUR = re.compile(r"\b(colou?rs?|accent|buttons?|palette|shade)\b", re.I)
EDGE_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
DESIGN_QUERIES = (
    "design principles hierarchy contrast alignment proximity repetition",
    "design patterns navigation call to action layout",
)

# Claims the copy must not make up (we know only the name, and maybe a town and contacts).
_INVENTED = [
    (re.compile(r"\b(since|est\.?|established|founded)\s+(in\s+)?(19|20)\d{2}\b", re.I), "a founding year"),
    (re.compile(r"\b(\d+\+?\s+years?|generations)\b", re.I), "years in business"),
    (re.compile(r"\b(award|awards|award-winning|winner of)\b", re.I), "awards"),
    (re.compile(r"\b(testimonial|review|rated|stars?|★)\b", re.I), "reviews or ratings"),
    (re.compile(r"[$£€]\s?\d|\b\d+(\.\d\d)?\s?(dollars|pounds|euros)\b", re.I), "prices"),
    (re.compile(r"\b(licen[cs]ed|certified|accredited|insured|registered|qualified|trained)\b", re.I), "licences or certifications"),
    (re.compile(r"\+?\d[\d\s().-]{7,}\d"), "a phone number"),
    (re.compile(r"\b(guarantee[sd]?|24/7|same[- ]day|free (quote|estimate|delivery|consultation)s?)\b", re.I), "promises about service terms"),
    (re.compile(r"\b((free|home|local|same[- ]day|next[- ]day) delivery|delivery (service|area|options?|available)|offer delivery|we deliver|deliver(ed|s)? (to|right to|straight to) (you|your)|opening hours|open (daily|every|from|until)|family[- ](run|owned)|our (team|staff) of|permanent home|new location|locally[- ]sourced|local (ingredients|producers|suppliers|farms?)|organic|eco[- ]friendly|sustainab(le|ly|ility)|emergenc(y|ies)|call[- ]outs?|responds? (promptly|quickly|fast)|(residential|commercial)( \w+){0,2} only|only (residential|commercial))\b", re.I), "details about how they operate"),
    # Seen live: "How long does bathroom remodeling take? A few days."
    (re.compile(r"\b(a few|several|a couple of|\d+|one|two|three|four|five|six|seven|ten)\s+(hours?|days?|weeks?|months?)\b", re.I), "how long jobs take"),
    (re.compile(r"(#1\b|\bnumber one\b|\bbest in (town|the area|the city|the region)\b|\b(market|industry)[- ]leading\b)", re.I), "rankings"),
    # Seen live on the rebuilt sites (2026-12-03): "Fix leaks quickly", "Fix your roof fast", "Quick fixes".
    (re.compile(
        r"\b(quickly|promptly|right away|immediately|in no time|asap|anytime|any time|"
        r"(fast|quick) (service|repairs?|fix(es)?|response|turnaround|visits?)|(fix|repair|done|sorted|back)\w* (\w+ ){0,3}fast)\b", re.I),
     "promises about speed"),
    # Seen live: "Leak-free roofs", "Long-lasting results", "lasts years", "avoid summer power outages", "no surprises".
    (re.compile(
        r"\b(leak[- ]free|long[- ]lasting|lasts? (for )?(years|decades)|(worry|stress|trouble)[- ]free|no (more )?(surprises|worries|stress)|"
        r"never (leaks?|breaks?|fails?)|power outages?|long[- ]term (durability|protection|results|life)|ensures? (long|lasting|durab)\w*)\b", re.I),
     "promises about results"),
    # Seen live on HVAC Insights: "message through our website". The page is the website and has no form.
    (re.compile(
        r"\b((through|on|via|from) (our|the) (website|site|app|form|portal)|contact form|online (form|booking)|book online|"
        r"message us|text us|whatsapp|live chat|dm us)\b", re.I),
     "contact methods the page does not have (only the phone and email shown)"),
    # Seen live on Wavelength: "homes and businesses", "residential and commercial properties" — nobody said so.
    (re.compile(r"\b(commercial|businesses|offices|industrial)\b", re.I), "who they work for"),
]

# What the agency found out while researching the lead: never something to tell the customer, even
# when it is in the facts (seen live: "high-value projects", "our published email", "our updated listing").
_RESEARCH = re.compile(
    r"\b(listings?|high[- ](value|ticket)|published (e-?mail|phone|number)|verified (e-?mail|phone|listing)|"
    r"independent website|no website|review footprint|search results?|director(y|ies)|licen[cs]e records?|"
    # What others say about them online (seen live on Sandoval: "Neighbors say our work looks good. Photos show real projects").
    r"(neighbou?rs|customers|clients|locals|people) (\w+ )?(say|said|recommend|praise|love|rave)\w*|recommended by|word[- ]of[- ]mouth|"
    r"(photos|posts|pictures|images) (\w+ ){0,2}(show|showcase|feature)\w*|showcases?)\b",
    re.I,
)

# Phrases that would fit any business: the clearest sign of AI-written copy (seen live on every site:
# "expert care", "tailored to your needs", "seamless integration", "attention to detail").
_STOCK = re.compile(
    r"\b(tailored|seamless(ly)?|solutions|experts?|expertise|top[- ]notch|comprehensive|peace of mind|attention to detail|"
    r"quality craftsmanship|dedicated to|committed to|commitment to|pride ourselves|hassle[- ]free|one[- ]stop|"
    r"state[- ]of[- ]the[- ]art|cutting[- ]edge|unparalleled|second to none|look no further|elevate|robust|"
    r"above and beyond|exceed(s|ing)? (your )?expectations|all (of )?your [\w -]{0,25}needs|"
    # Seen live on Aqua-Tec: "trusted care", "real work for real customers", "Why choose local service?"
    r"trusted (care|service|partner|team)|real (work|results|customers)|why choose|your ([\w'-]+ ){1,3}needs|"
    # Seen live on the rebuilt sites: "done right, no extra steps", "local pros", "No fancy terms", "Fix your day".
    r"(no|without) extra steps|no (rush|fuss|fancy terms)|local pros?|done right|fix your day|honest work|simple fixes|just fixes|"
    # Seen live on Aqua-Tec's rebuild: "Our team knows local problems."
    r"our (team|crew)s? knows?|"
    # Seen live on Wavelength: "Let us help with your electrical projects."
    r"let us help|(we're|we are) here to help|happy to help|help (you )?with (all )?your|your [\w-]+ projects|"
    # Seen live on the second review: "discuss your needs", "Local Electricians", "Reliable service".
    r"your needs|local (electricians?|roofers?|plumbers?|contractors?|technicians?|experts?|team)|reliable|dependable)\b",
    re.I,
)

# Not kinds of work (seen live: "Spanish-Speaking Support" listed as a service).
_NOT_A_SERVICE = re.compile(r"\b(spanish|espa[nñ]ol|bilingual|speaking|languages?|family[- ](owned|run)|customer service|local team)\b", re.I)

# --- validation of the model's answers ------------------------------------------------------------


# Words that make a headline fit any business (seen live: "HVAC system help available",
# "Fix your pool's problems", "Fix your roof fast").
_BLAND_HEADLINE = re.compile(
    r"\b(help|available|problems?|issues?|needs|solutions?|quality|reliable|professional|trusted|count on|"
    r"fix your|welcome|we('| a)re here|look no further|you can trust|done right)\b",
    re.I,
)
# Too general to make a headline specific on their own.
_GENERIC_WORDS = {
    "repair", "repairs", "service", "services", "system", "systems", "installation", "installations", "maintenance",
    "work", "care", "cleaning", "replacement", "your", "with", "from", "that", "this", "home", "homes", "local", "family",
    "owned", "hour", "hours", "inspection", "inspections", "detection", "upgrades", "support",
}


_SMALL_WORDS = {"a", "an", "and", "the", "in", "on", "of", "for", "to", "at", "by", "or", "with", "from", "&"}


def sentence_case(headline: str, keep: str) -> str:
    """'Fresh Bread Baked In Riviera Beach' → 'Fresh bread baked in Riviera Beach': Title Case reads as
    a template. Words in ``keep`` (the town, the business's name), acronyms and the first word stay."""
    words = headline.split()
    # Title Case leaves small words lowercase ("Roof Repair and Leak Fix in West Palm"): judge by the rest.
    content = [w for w in words if w.lower().strip(".,:;!?") not in _SMALL_WORDS]
    capitalised = [w for w in content if w[:1].isupper()]
    if len(words) < 3 or len(capitalised) < len(content) - 1:
        return headline  # already sentence case (or near enough)
    kept = {w.strip(".,:;!?'’").lower() for w in re.findall(r"[A-Z][\w'’-]*", keep)}
    out = []
    for i, word in enumerate(words):
        bare = word.strip(".,:;!?")
        if i == 0 or (bare.isupper() and len(bare) > 1) or bare.lower().strip("'’") in kept:
            out.append(word)
        else:
            out.append(word[:1].lower() + word[1:])
    return " ".join(out)


def check_headline(headline: str, vocabulary: str) -> None:
    """The headline names the actual work, a known fact or the town, in words a competitor could not reuse."""
    bland = list(dict.fromkeys(m.group(0) for m in _BLAND_HEADLINE.finditer(headline)))
    concrete = {w for w in re.findall(r"[a-z]{4,}", vocabulary.lower()) if w not in _GENERIC_WORDS}
    named = [w for w in re.findall(r"[a-z]{4,}", headline.lower()) if w in concrete or w.rstrip("s") in concrete]
    if bland or not named:
        raise ValueError(
            "hero_headline is bland" + (" (" + ", ".join(f"'{w}'" for w in bland) + ")" if bland else "") + ": it must name the "
            "actual work (a service), the town, or a fact we were given, in at most 8 words, the way a sign on the van would "
            "(for example '<main service> and <second service> in <town>'). No 'help', 'problems', 'needs', 'reliable', 'fix your'"
        )


def titled(seo_title: str, name: str, limit: int = 70) -> str:
    """The page title with the business's name in it (seen live: "Roof Repair & Paver Services")."""
    if not name or name.lower() in seo_title.lower():
        return seo_title
    for candidate in (f"{seo_title} | {name}", f"{name} | {seo_title}"):
        if len(candidate) <= limit:
            return candidate
    return name[:limit]


def _text(value: Any, field: str, limit: int, *, required: bool = True) -> str:
    text = " ".join(str(value or "").split())
    if required and not text:
        raise ValueError(f"'{field}' is missing")
    return text[:limit]


def validate_understanding(data: dict[str, Any]) -> dict[str, Any]:
    category = _text(data.get("category"), "category", 80).lower()
    return {
        "category": category,
        "certain": bool(data.get("certain")),
        "reason": _text(data.get("reason"), "reason", 300, required=False),
    }


def invented_facts(text: str, allowed: str = "") -> list[str]:
    """What the copy claims without being told, quoting the words (seen live: a small model
    repeats the same claim when only told the category). A claim the owner stated in ``allowed``
    (their facts and personality notes for this business) is not invented."""
    allowed = " ".join(allowed.lower().split())
    if re.search(r"24 hours|24/7|around the clock", allowed):
        # Seen live: "Open 24 hours" in the facts, and the model said "emergency" four times running.
        allowed += " emergency emergencies 24/7 anytime any time"
    if re.search(r"commercial|business clients|offices", allowed):
        allowed += " commercial businesses offices"
    found = []
    for pattern, label in _INVENTED:
        matches = list(dict.fromkeys(m.group(0).strip() for m in pattern.finditer(text) if " ".join(m.group(0).lower().split()) not in allowed))
        if matches:
            found.append(f"{label}: " + ", ".join(f"'{m}'" for m in matches[:4]))
    return found


SERVICE_MIN_WORDS = 16
ABOUT_MIN_WORDS = 28
_COMMON = {"with", "from", "that", "this", "your", "their", "them", "into", "around", "about", "each", "every", "make", "keep"}


def same_work(services: list[dict[str, str]]) -> tuple[str, str] | None:
    """Two services whose descriptions share most of their words (seen live: 'Pool Repair' and 'Tile & Coping'
    both 'fix cracked tiles and damaged coping around pools')."""
    def words(text: str) -> set[str]:
        return {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _COMMON}

    for i, first in enumerate(services):
        for second in services[i + 1:]:
            a, b = words(first["description"]), words(second["description"])
            if a and b and len(a & b) / len(a | b) >= 0.45:
                return first["title"], second["title"]
    return None


def research_notes(text: str) -> list[str]:
    """Words from our lead research that the copy repeats (refused, whatever the facts say)."""
    return list(dict.fromkeys(m.group(0) for m in _RESEARCH.finditer(text)))[:4]


def stock_phrases(text: str) -> list[str]:
    """Phrases that would fit any business, the clearest sign of AI-written copy (refused)."""
    return list(dict.fromkeys(m.group(0) for m in _STOCK.finditer(text)))[:5]


def copy_fields(content: dict[str, Any]) -> list[tuple[str, str]]:
    """Every text the customer reads, with the name the model knows it by."""
    fields = [(k, v) for k, v in content.items() if isinstance(v, str)]
    fields += [(f"services[{i}].{k}", s[k]) for i, s in enumerate(content.get("services", [])) for k in ("title", "description")]
    fields += [(f"highlights[{i}]", h) for i, h in enumerate(content.get("highlights", []))]
    fields += [(f"faqs[{i}].{k}", f[k]) for i, f in enumerate(content.get("faqs", [])) for k in ("question", "answer")]
    return fields


def where(content: dict[str, Any], phrases: list[str]) -> str:
    """Where each phrase is, with its sentence (seen live: told only "'your needs'", the model left
    "Call to discuss your needs" in an FAQ answer four times running)."""
    found = []
    for phrase in phrases:
        for name, text in copy_fields(content):
            at = text.lower().find(phrase.lower())
            if at < 0:
                continue
            start = max(text.rfind(".", 0, at), text.rfind("!", 0, at), text.rfind("?", 0, at)) + 1
            ends = [i for i in (text.find(".", at), text.find("!", at), text.find("?", at)) if i >= 0]
            sentence = text[start:(min(ends) + 1 if ends else len(text))].strip()
            found.append(f'{name}: "{sentence}"')
    return "; ".join(dict.fromkeys(found))


def towns(location: str) -> list[str]:
    """The places in a prospect's location ("Palm Beach Gardens / Lake Park" → both)."""
    return [t.strip() for t in re.split(r"[/;,]| and | & ", location or "") if len(t.strip()) > 2]


def make_copy_validator(allowed: str = "", location: str = ""):
    """``validate_copy`` that accepts the claims the owner stated about this business, and asks
    for the town by name when it is known."""

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        return validate_copy(data, allowed, location)

    return validate


def content_problems(content: dict[str, Any], allowed: str, location: str, places: list[str]) -> list[str]:
    """Everything wrong with what the copy says, so one repair round can fix all of it."""
    problems = []
    same = same_work(content["services"])
    if same:
        problems.append(
            f"'{same[0]}' and '{same[1]}' describe the same work: give each service its own jobs (what goes wrong, what you do "
            "about it) so no two descriptions repeat each other"
        )
    try:
        check_headline(
            content["hero_headline"],
            " ".join([*(s["title"] for s in content["services"]), *content["highlights"], allowed, location]),
        )
    except ValueError as error:
        problems.append(str(error))
    words = json.dumps({k: v for k, v in content.items() if k != "image_prompts"}, ensure_ascii=False)
    stock = stock_phrases(words)
    if stock:
        problems.append(
            "the copy uses stock phrases that would fit any business (" + ", ".join(f"'{w}'" for w in stock) + "), in "
            + where(content, stock) + ". Rewrite those sentences the way the owner would say them to a neighbour: name the "
            "actual things this business works on (from the facts and the services) and the town instead"
        )
    top = " ".join([content["hero_headline"], content["hero_subheadline"], content["local_note"]]).lower()
    if places and not any(place.lower() in top for place in places):
        problems.append(f"name the town ({' or '.join(places)}) in the hero_subheadline or the local_note")
    # Seen live on HVAC Insights: "...in Riviera Beach homes" at the end of every service reads as keyword stuffing.
    stuffed = [s["title"] for s in content["services"] if any(place.lower() in s["description"].lower() for place in places)]
    if len(stuffed) > 1:
        problems.append(
            "the town is repeated in the descriptions of " + ", ".join(f"'{t}'" for t in stuffed) + ": the headline and the "
            "local note already say where they work, so leave the town out of the service descriptions"
        )
    leaked = research_notes(words)
    if leaked:
        problems.append(
            "the copy repeats our research notes about the lead (" + ", ".join(f"'{w}'" for w in leaked) + "). Those are for "
            "the agency, not the customer: rewrite every sentence that mentions listings, how valuable the work is, a "
            "published email, websites or search results so it talks about the work and the customer instead"
        )
    found = invented_facts(words, allowed)
    if found:
        problems.append(
            "the copy states facts nobody gave you — " + "; ".join(found) + ", in "
            + where(content, re.findall(r"'([^']+)'", "; ".join(found))) + ". Rewrite every sentence (headline, services, "
            "FAQs included) that contains those words so it no longer says them; no years, awards, reviews, prices, "
            "licences, phone numbers, guarantees, rankings, delivery, hours, promises about speed or results, or other "
            "details about how they operate"
        )
    # Seen live: the model writes just over whatever the minimum is (11-word services, an 18-word about),
    # so the minimums sit close to what the prompt asks for. Every short one is named.
    short = [f"'{s['title']}' ({len(s['description'].split())} words)" for s in content["services"]
             if len(s["description"].split()) < SERVICE_MIN_WORDS]
    if short:
        problems.append(
            "these service descriptions are too short: " + ", ".join(short) + ". Rewrite each of them as 2 sentences, "
            "20-35 words, about that work — what goes wrong and what you do about it"
        )
    if len(content["about"].split()) < ABOUT_MIN_WORDS:
        problems.append(
            f"about is too short ({len(content['about'].split())} words): write 3-4 sentences, 40-70 words, about the work they "
            "do, the homes they do it in and where"
        )
    return problems


def validate_copy(data: dict[str, Any], allowed: str = "", location: str = "") -> dict[str, Any]:
    content: dict[str, Any] = {
        "business_name": _text(data.get("business_name"), "business_name", 120),
        "tagline": _text(data.get("tagline"), "tagline", 120),
        "hero_headline": _text(data.get("hero_headline"), "hero_headline", 90),
        "hero_subheadline": _text(data.get("hero_subheadline"), "hero_subheadline", 240),
        "about": _text(data.get("about"), "about", 900),
        "area_served": _text(data.get("area_served"), "area_served", 120, required=False),
        "cta_primary": _text(data.get("cta_primary"), "cta_primary", 30),
        "cta_secondary": _text(data.get("cta_secondary"), "cta_secondary", 30),
        "seo_title": _text(data.get("seo_title"), "seo_title", 70),
        "seo_description": _text(data.get("seo_description"), "seo_description", 170),
    }
    content["seo_title"] = titled(content["seo_title"], content["business_name"])
    if len(content["hero_subheadline"].split()) < 6:
        raise ValueError("hero_subheadline must be a full sentence of at least 6 words")  # seen live: "Pool repair and maintenance"
    # The town counts as one word and symbols as none (seen live, refused four times: "Asphalt Shingle & Tile
    # Repair in West Palm Beach" — a fine headline the model could not shorten, since the town alone is three words).
    counted = content["hero_headline"]
    for place in sorted(towns(location), key=len, reverse=True):
        counted = re.sub(re.escape(place), "Town", counted, flags=re.I)
    if len(re.findall(r"\w[\w'’-]*", counted)) > 8:
        raise ValueError("hero_headline must be at most 8 words")
    if content["tagline"].strip(" .!").lower() == content["hero_headline"].strip(" .!").lower():
        # Seen live: the same line twice, and an 8B model repeats it after being told. The tagline is
        # only a small line in the footer, so the subheadline stands in rather than failing the build.
        content["tagline"] = content["hero_subheadline"][:120]
    elif content["tagline"].strip(" .!").lower() == content["hero_subheadline"].strip(" .!").lower():
        content["tagline"] = ""  # seen live on HVAC Insights; the highlights stand in once they are read
    keep = f"{location} {content['business_name']}"
    for key in ("hero_subheadline", "cta_primary", "cta_secondary"):
        content[key] = sentence_case(content[key], keep)  # seen live: "Get in Touch", "Pool Repairs, Tile Work, and ..."
    services = data.get("services")
    if not isinstance(services, list) or not 3 <= len(services) <= 4:
        raise ValueError("services must be a list of 3 or 4 items")
    if not all(isinstance(s, dict) for s in services):
        raise ValueError("each service needs a title, a description and an image_prompt")
    content["services"] = [
        {"title": _text(s.get("title"), "services.title", 60), "description": _text(s.get("description"), "services.description", 320)}
        for s in services
    ]
    for service in content["services"]:
        if _NOT_A_SERVICE.search(service["title"]):
            # Seen live: "Spanish-Speaking Support" as a service, with a photo of a roof.
            raise ValueError(
                f"'{service['title']}' is not a service: each service is a kind of work they do. A language they speak or "
                "'family-owned' goes in the highlights instead"
            )
    # Each photo is described next to its own service, so the photos follow the services (seen live:
    # four prompts in a separate list came in another order, and "Roof leak repairs" showed pavers).
    prompts = [_text(data.get("hero_image_prompt"), "hero_image_prompt", 600)]
    # Seen live: an 8B model sometimes leaves a service's image_prompt out, twice in a row. The
    # service's own words describe its photo well enough, and keep it on the right card.
    prompts += [
        _text(s.get("image_prompt"), "services.image_prompt", 600, required=False)
        or _text(f"{s.get('title')}: {s.get('description')}", "services.image_prompt", 600)
        for s in services
    ]
    # Seen live: a "Why choose" row of three reasons was the most template-like part of the page.
    # Instead: a few short facts for the strip under the hero, and a note about the work in this area.
    highlights = data.get("highlights")
    if not isinstance(highlights, list) or not 2 <= len(highlights) <= 4:
        raise ValueError("highlights must be a list of 2 to 4 short items")
    content["highlights"] = [_text(h, "highlights", 40) for h in highlights]
    if any(len(h.split()) > 6 for h in content["highlights"]):
        raise ValueError("each highlight is at most 6 words")
    if not content["tagline"]:
        content["tagline"] = " · ".join(content["highlights"][:3])[:120]
    content["local_note"] = _text(data.get("local_note"), "local_note", 420)
    # Seen live: "HVAC System Help Available". Title Case is fixed here; a bland headline is refused below.
    content["hero_headline"] = sentence_case(content["hero_headline"], f"{location} {content['business_name']}")
    faqs = data.get("faqs")
    if not isinstance(faqs, list) or len(faqs) != 3:
        raise ValueError("faqs must be a list of exactly 3 items")
    content["faqs"] = [
        {"question": _text(f.get("question"), "faqs.question", 140), "answer": _text(f.get("answer"), "faqs.answer", 400)}
        for f in faqs
        if isinstance(f, dict)
    ]
    if len(content["faqs"]) != 3:
        raise ValueError("each FAQ needs a question and an answer")
    content["image_prompts"] = prompts  # hero, then one per service in order
    if any(len(p.split()) < 6 for p in content["image_prompts"]):
        # Seen live: the model copied the template's labels ("hero", "installation").
        raise ValueError("each image prompt must be a full photographic description of 10-25 words, not a label")

    places = towns(location)
    rest = content["hero_subheadline"].lower()
    for place in places:
        rest = rest.replace(place.lower(), " ")
    if len([w for w in re.findall(r"[a-z]{2,}", rest) if w not in {"and", "in", "too", "the", "of", "around"}]) < 3:
        # Seen live: "Palm Beach Gardens & Lake Park", four times in a row after being told. The services say
        # what they do, so they lead the line and the towns follow, rather than failing the build.
        work = [s["title"] if s["title"][:2].isupper() else s["title"][:1].lower() + s["title"][1:] for s in content["services"][:3]]
        listed = ", ".join(work[:-1]) + " and " + work[-1] if len(work) > 1 else work[0]
        content["hero_subheadline"] = f"{listed[:1].upper()}{listed[1:]} in {content['hero_subheadline'].strip(' .')}."

    # What the copy says, all at once: told one problem per answer, an 8B model fixes that one and the rest
    # only come up after the tries run out (seen live: 'your roofing needs' twice, then the length of the about).
    problems = content_problems(content, allowed, location, places)
    if problems:
        if len(problems) == 1:
            raise ValueError(problems[0])
        raise ValueError(
            f"{len(problems)} problems, fix all of them in one answer: " + " ".join(f"({i}) {p}." for i, p in enumerate(problems, 1))
        )
    return content


# --- prompts ---------------------------------------------------------------------------------------


def understanding_prompt(prospect: dict[str, Any]) -> str:
    return "\n".join(
        [
            today_line(),
            "You work in Web Studio, the website department of a small web-design agency.",
            f"Business name: {prospect['name']}",
            f"Location: {prospect['location'] or 'unknown'}",
            "What kind of business is this most likely to be? Pick the single likeliest trade from the name.",
            'Reply with JSON only: {"category": "<trade in 1-3 words, e.g. bakery, HVAC contractor, electrician>", '
            '"certain": <true if the name makes it clear, false if you are guessing>, "reason": "<one short sentence>"}',
        ]
    )


# Lead-research clauses in the facts ("2026 listing refresh", "Name-and-town search found ...", "president identified").
_RESEARCH_CLAUSE = re.compile(
    r"\b(search|listing|listed|identified|recorded|checked|refresh(ed)?|namesakes?|website|directory|high(er)?[- ](value|ticket)|named|reviews?|recommend\w*|posts?|showcase\w*|praised?|reputation|months? old)\b", re.I
)


def customer_facts(facts: str) -> list[str]:
    """The facts a customer may read, without our research notes (seen live: the model repeats them however often it is told not to)."""
    pieces = (p.strip(" ,") for p in re.split(r"[.;\n]+(?:\s|$)|[;\n]", facts or ""))
    return [p for p in pieces if p and not _RESEARCH_CLAUSE.search(p) and not _RESEARCH.search(p)]


def current_copy(content: dict[str, Any]) -> dict[str, Any]:
    """A finished site's copy in the shape the model answers in, for a revision."""
    prompts = content.get("image_prompts") or []
    copy = {k: content.get(k, "") for k in (
        "business_name", "tagline", "hero_headline", "hero_subheadline", "highlights", "local_note", "about", "area_served", "faqs",
        "cta_primary", "cta_secondary", "seo_title", "seo_description")}
    copy["hero_image_prompt"] = prompts[0] if prompts else ""
    copy["services"] = [{**s, "image_prompt": prompts[i] if i < len(prompts) else ""} for i, s in enumerate(content.get("services") or [], start=1)]
    return copy


def make_revision_validator(validate: Any, request: str, previous: dict[str, Any]) -> Any:
    """Checks a revision like any copy, and that it did what was asked: an answer identical to the page is
    refused. Photo descriptions stay as they were unless the request is about photos, so photos can be kept."""
    about_looks = bool(_ABOUT_PHOTOS.search(request) or _ABOUT_COLOUR.search(request))

    def check(data: dict[str, Any]) -> dict[str, Any]:
        content = validate(data)
        before = current_copy(previous)
        if not _ABOUT_PHOTOS.search(request):
            by_title = {s["title"].lower(): s["image_prompt"] for s in before["services"]}
            kept = [before["hero_image_prompt"], *(by_title.get(s["title"].lower()) for s in content["services"])]
            content["image_prompts"] = [old or new for old, new in zip(kept, content["image_prompts"])]
        words = lambda c: {k: v for k, v in current_copy(c).items() if k != "hero_image_prompt"}  # noqa: E731
        if not about_looks and words(content) == words(previous):
            raise ValueError(f"nothing changed: the answer is the page as it is now. Make the change the owner asked for: {request}")
        return content

    return check


def copy_prompt(
    prospect: dict[str, Any], category: str, theme_label: str, design_notes: list[str], revision: str = "", previous: dict[str, Any] | None = None
) -> str:
    known = [f"Name: {prospect['name']}", f"Trade: {category}"]
    known.append(f"Location: {prospect['location']}" if prospect["location"] else "Location: unknown")
    # The personality line is research too ("Neighbors recommend its workmanship"): keep how they describe themselves.
    personality = ". ".join(customer_facts(prospect.get("personality") or ""))
    facts = customer_facts(prospect.get("facts") or "")
    if personality:
        known.append(f"Personality (write in this voice): {personality}")
    if facts:
        known += ["You may use these facts the owner of the agency checked (and only these):", *[f"- {fact}" for fact in facts]]
    lines = [
        today_line(),
        "You write the copy for a one-page website that Web Studio (a small web-design agency) is building for a local business.",
        "",
        "What we know about the business (nothing else is known):",
        *known,
        "",
        # Seen live: "Short, scannable copy" won over the length rules, and an about stayed at 23 words four times.
        f"Design direction: {theme_label}. Plain, specific copy in short sentences, saying enough that a customer knows what "
        "the work involves; a clear visual hierarchy from headline to call to action.",
    ]
    if design_notes:
        lines += ["Notes from our design lectures to apply:", *[f"- {n}" for n in design_notes], ""]
    if revision and previous:
        lines += [
            "The page is finished and this is a revision. This is its copy now:",
            json.dumps(current_copy(previous), ensure_ascii=False),
            "",
            f"The owner asks for this change: {revision}",
            "Make that change and nothing else: every value it does not concern stays exactly as it is above, word for word.",
            "",
        ]
    elif revision:
        lines += [f"This is a revision. Fix this: {revision}", ""]
    lines += [
        "Rules:",
        "- Write the way the owner would talk to a neighbour: short sentences, concrete nouns (the actual things this business",
        "  works on, and the town's name), no stacked adjectives. If a sentence would still make sense on a competitor's site, rewrite it.",
        "- Never use stock phrases: tailored, seamless, solutions, expert/expertise, top-notch, comprehensive, peace of mind,",
        "  attention to detail, quality craftsmanship, dedicated to, we pride ourselves, hassle-free, one-stop, 'all your ... needs'.",
        "- Headlines in sentence case (not Title Case). At most one dash in the whole page.",
        "- NEVER invent facts beyond the ones listed above: no founding year or years in business, no awards, reviews, ratings or testimonials, no prices,",
        "  no licences/certifications/insurance claims, no phone numbers, no guarantees, no '24/7' or 'same-day', no rankings,",
        "  and no businesses, offices or commercial work unless the facts say so (write about homes).",
        "- No sign-off filler such as 'Let us help with your projects' or 'We're here to help': end on the work itself.",
        "- The facts may include our research notes about the lead (listings, how valuable the job is, published emails, licence",
        "  records, reviews' age, websites or search results). Those are for us: never mention them on the page.",
        "- Do not describe their history, team, premises, opening hours, delivery, ordering or booking methods: nobody told you.",
        "- No promises about speed or results: not 'quickly', 'fast', 'right away', 'leak-free', 'long-lasting', 'no surprises'.",
        "  Say what the work is, not how well or how fast it turns out. No filler like 'done right', 'no extra steps', 'local pros'.",
        "- Describe services this trade typically offers, without promising specifics. Each service is a kind of work (never a",
        "  language they speak or 'family-owned': those go in highlights), with only work that makes sense where they are",
        "  (no furnaces in South Florida). Each description: 2 sentences, 20-35 words, about that service only.",
        "- The hero headline is what a sign on their van would say: it names the actual work (one or two of the services) and,",
        "  if known, the town, in at most 8 words (e.g. '<main service> and <second service> in <town>'). Never vague words",
        "  like 'help', 'available', 'problems', 'needs', 'reliable', 'quality', 'fix your'. The tagline is different from it.",
        "- Calls to action invite contact (e.g. 'Get in touch', 'Ask about a cake'), never 'Order now', 'Book now' or 'Visit us'.",
        "- hero_subheadline: one sentence of 8-16 words that says what they do and, if known, where (e.g. 'Drywall patches,",
        "  roof leaks and door repairs around <town>') — never only the town names.",
        "- If the location is known, the hero_subheadline names the town. If it is unknown, area_served is an empty string and",
        "  you do not name a town anywhere.",
        "- highlights: 2-4 short facts for a strip under the headline (max 6 words each), taken from what we know: the services,",
        "  the town, a language they speak, family-owned. Never anything we were not told.",
        "- local_note: 2-3 sentences about doing this work where they are (the climate, the kind of homes, what tends to go",
        "  wrong) — general knowledge about the trade and the area, not claims about this business.",
        "- FAQs: general questions about the work itself (what it involves, how to start). NOT about delivery, opening hours,",
        "  prices, booking, payment or location; answers stay general and invite them to get in touch.",
        "- People get in touch only by phone or email: never mention a website, form, app, text messages or online booking.",
        "- Write what they do, never what they do not do: these rules are for you, not the page (seen: 'No forms or online",
        "  booking required', 'No commercial work unless specified').",
        "- If few facts are known, fill the about with the work itself: what goes wrong with the roofs, pools or trees here,",
        "  and what they do about it.",
        "- Each service describes different jobs from the others: no two descriptions repeat the same work.",
        "- Photos: hero_image_prompt for the top of the page, and each service's own image_prompt showing that service.",
        "  Plain, candid photos of the actual work: ordinary daylight, real",
        "  materials, no posed people, no faces in close-up, and NO text, signs, letters or logos in the image.",
        "  They show what the business's name says it works on (palm trees for a palm tree service).",
        "",
        "Reply with JSON only, exactly these keys:",
        '{"business_name": "", "tagline": "<max 8 words>", "hero_headline": "<max 8 words>", "hero_subheadline": "<1 sentence, 8-16 words: the work and the town>",',
        ' "hero_image_prompt": "<hero photo: 10-25 words describing the scene>",',
        ' "services": [{"title": "", "description": "<2 sentences>", "image_prompt": "<photo of this service: 10-25 words>"}, ... 3 or 4 items],',
        ' "highlights": ["<max 6 words>", ... 2 to 4 items], "local_note": "<2-3 sentences>",',
        ' "about": "<one paragraph, 3-4 sentences (40-70 words), no invented facts>", "area_served": "",',
        ' "faqs": [{"question": "", "answer": ""}, ... exactly 3],',
        ' "cta_primary": "<2-4 words>", "cta_secondary": "<2-4 words>",',
        ' "seo_title": "<max 60 characters>", "seo_description": "<max 155 characters>"}',
    ]
    return "\n".join(lines)


# --- files -----------------------------------------------------------------------------------------


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower().replace("&", " and ")).strip("-")
    return slug[:60].strip("-") or "business"


def site_folder(root: Path, slug: str) -> Path:
    """The business's folder, refusing anything that would land outside the websites folder."""
    root = root.resolve()
    folder = (root / slug).resolve()
    if folder.parent != root or not re.fullmatch(r"[a-z0-9-]+", slug):
        raise DepartmentError(f"Refusing to write outside the websites folder: {slug}")
    return folder


MOVE_TRIES, MOVE_WAIT_S = 12, 0.5


def _rename(source: Path, target: Path) -> None:
    """Rename in one step, waiting for a program that has a file open (a browser, Explorer, a virus
    scanner). Never copy-and-delete: a copy that fails halfway loses files."""
    for attempt in range(MOVE_TRIES):
        try:
            os.rename(source, target)
            return
        except PermissionError:
            if attempt == MOVE_TRIES - 1:
                raise
            time.sleep(MOVE_WAIT_S)


def plan_swap(folder: Path, staging: Path) -> dict[str, Any]:
    """What a swap will do, stored with the order before it starts so that an interrupted one can go on."""
    stamp, n = datetime.now().strftime("%Y%m%d-%H%M%S"), 2
    version = stamp
    while (folder / "versions" / version).exists():  # two versions within a second
        version, n = f"{stamp}-{n}", n + 1
    return {"version": version, "new": [name for name in SITE_FILES if (staging / name).exists()]}


def swap_in(folder: Path, staging: Path, plan: dict[str, Any]) -> Path | None:
    """Put the staged version in place of the live one, which moves to versions/<version>/.

    All or nothing: if a file stays locked, everything done so far is undone and the live site is as it
    was. After an interruption (the computer went off), calling it again with the same plan finishes it."""
    old = folder / "versions" / plan["version"]
    done: list[tuple[Path, Path]] = []

    def move(source: Path, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        _rename(source, target)
        done.append((source, target))

    try:
        for name in SITE_FILES:
            if name in plan["new"] and not (staging / name).exists():
                continue  # moved in before the interruption
            if (folder / name).exists():
                move(folder / name, old / name)
            if name in plan["new"]:
                move(staging / name, folder / name)
    except OSError as exc:
        for source, target in reversed(done):
            _rename(target, source)
        if old.is_dir() and not any(old.iterdir()):
            old.rmdir()
        raise DepartmentError(
            f"The new version is ready but could not be put in place because a file is in use ({exc.filename}). "
            "Close what has it open, then try again; only this last step is left."
        ) from None
    shutil.rmtree(staging, ignore_errors=True)
    return old if old.is_dir() else None


def colour_request(request: str) -> str:
    """The colour a request asks for, without the one it wants gone ("navy instead of green" → "navy")."""
    return re.sub(r"\b(from|instead of|rather than|not|no more|replace)\s+(the\s+)?[\w#]+", " ", request, flags=re.I) if _ABOUT_COLOUR.search(request) else ""


def save_photo(image: Any, path: Path) -> None:
    image = image.convert("RGB")
    if image.width > PHOTO_MAX_WIDTH:
        image = image.resize((PHOTO_MAX_WIDTH, round(image.height * PHOTO_MAX_WIDTH / image.width)))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "JPEG", quality=84, optimize=True, progressive=True)


def find_edge(configured: str | None) -> str | None:
    for candidate in ([configured] if configured else []) + list(EDGE_CANDIDATES):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def _kill_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if sys.platform == "win32":  # Edge starts helper processes; end them all
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        process.kill()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _screenshot(edge: str, page: Path, target: Path, width: int, height: int, timeout_s: float = 60) -> bool:
    """Seen live: headless Edge writes the screenshot but can linger afterwards. So: no pipes (they
    keep a waiting caller hanging), watch for the file, then end Edge's whole process tree."""
    target.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="logos-edge-", ignore_cleanup_errors=True) as profile:
        # A separate profile: otherwise Edge hands the job to a running Edge window.
        command = [
            edge, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
            "--disable-extensions", "--mute-audio", "--virtual-time-budget=4000", f"--user-data-dir={profile}", f"--window-size={width},{height}",
            f"--screenshot={target}", page.as_uri(),
        ]
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            log.info("Preview screenshot failed: %s", exc)
            return False
        deadline = time.monotonic() + timeout_s
        last_size = -1
        try:
            while time.monotonic() < deadline and process.poll() is None:
                size = target.stat().st_size if target.is_file() else -1
                if size > 0 and size == last_size:
                    break  # written and no longer growing
                last_size = size
                time.sleep(0.5)
        finally:
            _kill_tree(process)
    return target.is_file() and target.stat().st_size > 0


EDGE_MIN_WIDTH = 640  # seen live: headless Edge lays pages out at 518px however narrow its window


def phone_frame(page: Path, width: int, height: int) -> str:
    """A page showing ``page`` in a phone-width frame: the way to lay it out narrower than Edge allows."""
    return (
        '<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;background:#fff;overflow:hidden}'
        f'iframe{{display:block;border:0;width:{width}px;height:{height}px}}</style></head>'
        f'<body><iframe src="{html_escape(page.as_uri())}" scrolling="no"></iframe></body></html>'
    )


def _phone_screenshot(edge: str, page: Path, target: Path, width: int, height: int) -> bool:
    from PIL import Image

    with tempfile.TemporaryDirectory(prefix="logos-phone-", ignore_cleanup_errors=True) as tmp:
        frame = Path(tmp) / "phone.html"
        frame.write_text(phone_frame(page, width, height), encoding="utf-8")
        if not _screenshot(edge, frame, target, max(width, EDGE_MIN_WIDTH), height):
            return False
    with Image.open(target) as shot:
        phone = shot.crop((0, 0, width, height))
    phone.save(target)
    return True


async def take_previews(edge_path: str | None, folder: Path) -> dict[str, str | None]:
    edge = find_edge(edge_path)
    if edge is None:
        return {"desktop": None, "mobile": None, "note": "Microsoft Edge was not found, so no preview images were made."}
    page = folder / "index.html"
    desktop = await anyio.to_thread.run_sync(_screenshot, edge, page, folder / "preview.png", 1440, 2200)
    mobile = await anyio.to_thread.run_sync(_phone_screenshot, edge, page, folder / "preview-mobile.png", 390, 1800)
    return {"desktop": "preview.png" if desktop else None, "mobile": "preview-mobile.png" if mobile else None}


README = """{name} — website made by Web Studio (The Logos) on {date}

Open index.html in any browser to see the site. Everything it needs is in this folder:
index.html (the page, with its styles inside), images/ (the photos) and nothing else.

To publish it, upload this folder's index.html and images/ to any static web host (for example
Netlify Drop, Cloudflare Pages, GitHub Pages, or your own hosting) — no server code is needed.

Before publishing, fill in what is still missing (look for the yellow placeholders on the page):
{missing}

site.json records the copy, theme, model, image prompts and the assumptions that were made.
Earlier versions are kept in versions/.
"""


# --- the department --------------------------------------------------------------------------------


async def design_notes(company: Company) -> tuple[list[str], list[str]]:
    """Principles and patterns from the design lectures in the Library (found automatically)."""
    knowledge = getattr(company.app.state, "knowledge", None)
    if knowledge is None or "knowledge" not in knowledge.available():
        return [], []
    notes, sources = [], []
    for query in DESIGN_QUERIES:
        try:
            found = await knowledge.search(query, k=4)
        except Exception as exc:  # design notes help; they are not required
            log.info("Design search failed: %s", exc)
            continue
        for passage in found:
            if passage["kind"] != "library" or "design" not in (passage["title"] or "").lower():
                continue
            text = " ".join(passage["text"].split())[:360]
            if len(text) < 100 or text in notes or len(notes) >= 4:  # skip title slides and repeats
                continue
            notes.append(text)
            if passage["where"] not in sources:
                sources.append(passage["where"])
    return notes, sources


def _phases(company: Company, order: dict[str, Any]) -> tuple[Any, Any]:
    """Progress the owner can follow: what each phase is doing, and when it started and finished
    (measured, and kept with the order so the build log survives a restart)."""

    def begin(key: str, text: str, **result: Any) -> None:
        timings = {**(order["result"].get("timings") or {}), key: {"started_at": utcnow()}}
        company.progress(order, text, timings=timings, **result)

    def finish(key: str, text: str, **result: Any) -> None:
        timings = dict(order["result"].get("timings") or {})
        timings[key] = {**timings.get(key, {}), "finished_at": utcnow()}
        company.progress(order, text, timings=timings, **result)

    return begin, finish


async def build_site(company: Company, order: dict[str, Any]) -> Outcome:
    prospect = company.prospects.get(order["prospect_id"]) if order["prospect_id"] else None
    if prospect is None:
        raise DepartmentError("This order has no business to build a site for")
    name = prospect["name"]
    begin, finish = _phases(company, order)
    existing = company.sites.for_prospect(prospect["id"])
    revising = order["kind"] == "revise_site"
    revision = str(order["input"].get("reason") or "") if revising else ""
    previous = existing["content"] if revising and existing and existing["status"] == "ready" else None
    # Orders from before staging existed worked in the live folder; their finished files are there.
    in_place = bool(order["result"].get("folder")) and "timings" not in order["result"]
    if order["result"].get("photos") and not in_place and not order["result"].get("swap") and not (site_folder(company.sites_root, order["result"]["slug"]) / STAGING).is_dir():
        # Its unfinished version was cleared away (another order for this site ran in between): the live
        # files belong to that one, so make the photos and the page again.
        kept = {k: v for k, v in order["result"].items() if k not in ("photos", "photos_kept", "built", "checks", "previews")}
        order["result"] = company.orders.set(order["id"], result=kept)["result"]

    # 1. Understand the business.
    if "understand" not in order["result"]:
        begin("understand", f"Understanding {name}")
        notes: list[str] = []
        category, certain = prospect["category"], True
        if not category:
            understood, _ = await company.ask_json(order, understanding_prompt(prospect), validate_understanding)
            category, certain = understood["category"], understood["certain"]
            notes.append(
                f"The trade was not given; assumed '{category}' from the name"
                + ("" if certain else " (a guess — correct the category in Prospects and rebuild)")
                + (f": {understood['reason']}" if understood["reason"] else ".")
            )
            company.prospects.update(prospect["id"], {"category": category}, origin="agent", note=f"Web Studio assumed the trade: {category}")
        finish("understand", f"Understood {name}: {category}", understand={"category": category, "certain": certain, "notes": notes})
    understand = order["result"]["understand"]
    category = understand["category"]

    # 2. Design brief (automatic).
    if "brief" not in order["result"]:
        begin("brief", "Design brief")
        theme, accent, schema = choose_theme(category, name)
        own = accent_from_colors(prospect.get("brand_colors") or "", THEMES[theme])  # the business's own colours win
        asked = accent_from_colors(colour_request(revision), THEMES[theme]) if revision else None
        kept = (previous or {}).get("accent")  # a colour chosen in an earlier revision stays
        notes, sources = await design_notes(company)
        finish(
            "brief", "Design brief ready",
            brief={"theme": theme, "theme_label": THEMES[theme].label, "accent": asked or kept or own or accent,
                   "accent_from": "your request" if asked else (previous or {}).get("accent_from", "trade") if kept else (prospect.get("brand_colors") or "") if own else "trade",
                   "schema": schema, "design_notes": notes, "sources": sources},
        )
    brief = order["result"]["brief"]
    theme = THEMES[brief["theme"]]

    # 3. Copy.
    if "copy" not in order["result"]:
        begin("copy", "Writing the copy", copy_checks=[])
        allowed = f"{prospect.get('facts') or ''} {prospect.get('personality') or ''}"
        validate = make_copy_validator(allowed, prospect["location"] or "")

        def refused(attempt: int, problem: str) -> None:
            checks = [*(order["result"].get("copy_checks") or []), problem[:900]]
            again = f": try {attempt + 1} of {COPY_REPAIRS + 1}" if attempt <= COPY_REPAIRS else ""
            company.progress(order, f"Rewriting the copy after a failed check{again}", copy_checks=checks)

        content, model = await company.ask_json(
            order,
            copy_prompt(prospect, category, theme.label, brief["design_notes"], revision, previous),
            make_revision_validator(validate, revision, previous) if previous else validate,
            repairs=COPY_REPAIRS,
            on_problem=refused,
        )
        finish("copy", "Copy written", copy=content, model=model)
    content = order["result"]["copy"]

    # Where the files go (decided once). A site that is live is left alone until the new version is ready.
    if "folder" not in order["result"]:
        slug = existing["slug"] if existing else slugify(name)
        n = 2
        while company.sites.slug_taken(slug, prospect["id"]):
            slug = f"{slugify(name)}-{n}"
            n += 1
        folder = site_folder(company.sites_root, slug)
        folder.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(folder / STAGING, ignore_errors=True)  # left by an order that was cancelled or failed
        if existing is None or existing["status"] != "ready":
            company.sites.save(prospect["id"], slug=slug, folder=str(folder), status="building", theme=brief["theme"], model=order["result"].get("model"), content=content)
        company.progress(order, "Folder ready", folder=str(folder), slug=slug)
    folder = site_folder(company.sites_root, order["result"]["slug"])
    staging = folder / STAGING

    # 4. Photos, one at a time (each one is kept as soon as it is saved).
    engine = company.app.state.images
    photos: dict[str, str] = dict(order["result"].get("photos") or {})
    photo_note = None
    ready = engine if engine is not None and getattr(engine, "installed", False) else None
    if "built" not in order["result"] and (ready is not None or previous):  # a revision keeps its photos without an image model
        await _make_photos(company, order, content, category, ready, folder, staging, photos, previous, in_place, begin, finish)
    if not photos:
        photo_note = "No image model is installed, so the site has no photos yet."

    # 5. Build the page, and check it.
    missing = []
    if not prospect["phone"]:
        missing.append("phone number")
    if not prospect["email"]:
        missing.append("email address")
    if not prospect["location"]:
        missing.append("address or area served")
    if photo_note:
        missing.append("photos")
    if "built" not in order["result"]:
        begin("page", "Building the page")
        staging.mkdir(parents=True, exist_ok=True)
        profile = company.profile()
        credit = f"Site by {profile['agency_name']}" if profile["agency_name"] else ""
        facts = {"name": name, "location": prospect["location"], "phone": prospect["phone"], "email": prospect["email"]}
        page = render_site(
            content, facts, theme_key=brief["theme"], accent=brief["accent"], schema_type=brief["schema"], images=photos, credit=credit, trade=category
        )
        (staging / "index.html").write_text(page, encoding="utf-8")
        company.audit(order, "write_site", {"folder": str(folder), "file": "index.html"}, result=f"{len(page):,} characters")
        checks = check_page(page, staging, accent=brief["accent"], ink=on_accent(theme), facts=facts)
        failed = [c for c in checks if c["status"] == "fail"]
        if failed:  # the owner sees them with the site; the log helps fix the page builder
            log.warning("Site for %s has failed checks: %s", name, "; ".join(f"{c['label']}: {c['detail']}" for c in failed))
        finish("page", "Page built and checked", built=True, checks=checks)
    checks = order["result"].get("checks") or []

    # 6. Preview.
    if "previews" not in order["result"]:
        begin("previews", "Taking preview screenshots")
        previews = await company.take_previews(staging if staging.is_dir() else folder)
        finish("previews", "Previews taken", previews=previews)
    previews = order["result"]["previews"]

    # 7. Save the record of what was made, and put the new version in place of the old one.
    notes = list(understand["notes"]) + ([photo_note] if photo_note else []) + ([previews["note"]] if previews.get("note") else [])
    if revision:
        notes.append(f"Revised: {revision}")
    record = {
        "business": name,
        "category": category,
        "theme": brief["theme"],
        "accent": brief["accent"],
        "model": order["result"].get("model"),
        "content": content,
        "image_prompts": content["image_prompts"],
        "photos": photos,
        "assumptions": notes,
        "checks": checks,
        "from_the_owner": {k: prospect.get(k) or "" for k in ("brand_colors", "personality", "facts")},
        "accent_from": brief.get("accent_from", "trade"),
        "missing": missing,
        "design_sources": brief["sources"],
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    target = staging if staging.is_dir() else folder
    if target is staging:
        begin("publish", "Putting the new version in place")
    if staging.is_dir() or in_place:
        (target / "site.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "README.txt").write_text(
            README.format(name=name, date=datetime.now().date().isoformat(), missing="\n".join(f"- {m}" for m in missing) or "- nothing"),
            encoding="utf-8",
        )
    if target is staging:
        with anyio.CancelScope(shield=True):  # it finishes or is undone, but never stops halfway
            plan = order["result"].get("swap") or plan_swap(folder, staging)
            company.progress(order, "Putting the new version in place", swap=plan)
            await anyio.to_thread.run_sync(swap_in, folder, staging, plan)
        finish("publish", "In place")
    site = company.sites.save(
        prospect["id"],
        slug=order["result"]["slug"],
        folder=str(folder),
        status="ready",
        theme=brief["theme"],
        model=order["result"].get("model"),
        content={**content, "notes": notes, "missing": missing, "photos": photos, "previews": previews, "category": category,
                 "checks": checks, "accent": brief["accent"], "accent_from": brief.get("accent_from", "trade")},
    )

    # 8. Finish: the prospect moves to "Site built" (only forward), then Outreach takes over.
    if prospect["stage"] == "found":
        company.prospects.update(
            prospect["id"], {"stage": "site_built", "next_action": "Review the site and the outreach draft"}, origin="agent", note=f"Web Studio built the site: {folder}"
        )
        company.audit(order, "update_prospect", {"prospect": prospect["id"], "stage": "site_built"}, risk="write", result="Site built")
    handoff = {
        "site_id": site["id"],
        "folder": str(folder),
        "preview": str(folder / previews["desktop"]) if previews.get("desktop") else None,
        "headline": content["hero_headline"],
        "services": [s["title"] for s in content["services"]],
        "missing": missing,
    }
    # A change the owner asked for does not need a second email when one is already written.
    written = any(d["prospect_id"] == prospect["id"] and d["status"] != "discarded" for d in company.drafts.list())
    if not (previous and written):
        company.handoff(order, "outreach", "draft_email", handoff)
    return Outcome("done", f"Site ready: {folder.name}", site_id=site["id"], handoff=handoff)


def _kept_photo(slot: str, index: int, content: dict[str, Any], previous: dict[str, Any] | None, folder: Path) -> Path | None:
    """In a revision: the live site's photo for the same description, if there is one."""
    if not previous:
        return None
    if slot == "hero":
        candidates = [0]
    else:
        candidates = range(1, len(PHOTO_SLOTS))
    prompts, photos = previous.get("image_prompts") or [], previous.get("photos") or {}
    for j in candidates:
        path = photos.get(PHOTO_SLOTS[j])
        if path and j < len(prompts) and prompts[j] == content["image_prompts"][index] and (folder / path).is_file():
            return folder / path
    return None


async def _make_photos(
    company: Company, order: dict[str, Any], content: dict[str, Any], category: str, engine: Any, folder: Path, staging: Path,
    photos: dict[str, str], previous: dict[str, Any] | None, in_place: bool, begin: Any, finish: Any,
) -> None:
    from backend.poiesis.engine import GenerationStopped, ImageRequest

    total, released, kept = len(PHOTO_SLOTS), False, 0
    begin("photos", f"Photos 1 of {total}")
    for i, slot in enumerate(PHOTO_SLOTS):
        relative = f"images/{slot}.jpg"
        target = staging / relative
        if slot in photos and target.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        # Kept from the live site (a revision), or made by this order before staging existed.
        reuse = _kept_photo(slot, i, content, previous, folder) or (folder / photos[slot] if in_place and slot in photos else None)
        if reuse is not None and reuse.is_file():
            await anyio.to_thread.run_sync(shutil.copyfile, reuse, target)
            photos[slot] = relative
            kept += 1
            company.progress(order, f"Photos {i + 1} of {total} kept", photos=photos, photos_kept=kept)
            continue
        if engine is None:
            continue
        if not released:
            # The chat model and the image model share the graphics memory (seen live:
            # CL_OUT_OF_RESOURCES with the copywriter's model still loaded).
            await company.release_model(order["department"])
            released = True
        company.progress(order, f"Photos {i + 1} of {total}")
        # Seen live: "Roofing & handyman: paver replacement" put the pavers and a bathroom sink on a roof.
        subject = category if slot == "hero" else content["services"][i - 1]["title"].lower()
        # Seen live: "a photograph for a website" makes the model paint a web page with fake text.
        # Seen live: "taken on a phone" put a phone in every worker's hand.
        # Seen live: "Spa with visible jets and filters" became a man bathing in the spa. This model ignores
        # negative prompts, so the prompt itself says who is in the picture and what they are doing.
        prompt = (f"Candid documentary photo of a real job, {subject}. A tradesperson in work clothes, using tools, does the work. "
                  f"{content['image_prompts'][i]}. Nobody swimming, bathing or relaxing. Ordinary daylight, unposed, true-to-life colours")
        request = ImageRequest(prompt=prompt, negative_prompt=PHOTO_NEGATIVE, size="banner" if slot == "hero" else "landscape", quality="standard")
        failure = None
        try:
            generated = await engine.generate(request)
        except GenerationStopped:
            raise
        except Exception as exc:
            failure = str(exc)
        if failure is not None:
            # Once more, with the graphics memory freed. Outside the except block: the live traceback
            # holds the failed run's pipelines, and the memory cannot be freed while it exists (seen live:
            # CL_OUT_OF_RESOURCES on every retry).
            log.warning("Photo %d failed (%s); freeing graphics memory and trying again", i + 1, failure)
            if hasattr(engine, "unload"):
                await anyio.to_thread.run_sync(engine.unload)
            await company.release_model(order["department"])
            try:
                generated = await engine.generate(request)
            except GenerationStopped:
                raise
            except Exception as exc:
                raise DepartmentError(f"Photo {i + 1} could not be made: {exc}") from None
        await anyio.to_thread.run_sync(save_photo, generated.image, target)
        photos[slot] = relative
        company.progress(order, f"Photos {i + 1} of {total} done", photos=photos)
    finish("photos", "Photos ready", photos=photos)

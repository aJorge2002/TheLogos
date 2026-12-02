"""Web Studio: business name in → finished one-page website out.

Phases (each is stored in the order's result as it finishes, so a restart resumes at the next):

    understand → brief → copy → photos (one at a time) → build → preview → finish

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
from backend.agora.sitebuilder import THEMES, accent_from_colors, choose_theme, render_site

log = logging.getLogger("logos.agora.web_studio")

PHOTO_SLOTS = ("hero", "service1", "service2", "service3")
PHOTO_MAX_WIDTH = 1600
PHOTO_NEGATIVE = (
    "text, letters, words, logo, signage, website, web page, user interface, screenshot, banner, menu bar, watermark, "
    "blurry, low quality, distorted, deformed, extra fingers, bad anatomy"
)
SITE_FILES = ("index.html", "images", "preview.png", "preview-mobile.png", "site.json", "README.txt")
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
    (re.compile(r"\b(guarantee|guaranteed|24/7|same[- ]day|free (quote|estimate|delivery|consultation)s?)\b", re.I), "promises about service terms"),
    (re.compile(r"\b((free|home|local|same[- ]day|next[- ]day) delivery|delivery (service|area|options?|available)|offer delivery|we deliver|deliver(ed|s)? (to|right to|straight to) (you|your)|opening hours|open (daily|every|from|until)|family[- ](run|owned)|our (team|staff) of|permanent home|new location|locally[- ]sourced|local (ingredients|producers|suppliers|farms?)|organic|eco[- ]friendly|sustainab(le|ly|ility)|emergenc(y|ies)|call[- ]outs?|responds? (promptly|quickly|fast))\b", re.I), "details about how they operate"),
    (re.compile(r"(#1\b|\bnumber one\b|\bbest in (town|the area|the city|the region)\b|\b(market|industry)[- ]leading\b)", re.I), "rankings"),
]

# What the agency found out while researching the lead: never something to tell the customer, even
# when it is in the facts (seen live: "high-value projects", "our published email", "our updated listing").
_RESEARCH = re.compile(
    r"\b(listings?|high[- ](value|ticket)|published (e-?mail|phone|number)|verified (e-?mail|phone|listing)|"
    r"independent website|no website|review footprint|search results?|director(y|ies)|licen[cs]e records?)\b",
    re.I,
)


# --- validation of the model's answers ------------------------------------------------------------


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
    found = []
    for pattern, label in _INVENTED:
        matches = list(dict.fromkeys(m.group(0).strip() for m in pattern.finditer(text) if " ".join(m.group(0).lower().split()) not in allowed))
        if matches:
            found.append(f"{label}: " + ", ".join(f"'{m}'" for m in matches[:4]))
    return found


def research_notes(text: str) -> list[str]:
    """Words from our lead research that the copy repeats (refused, whatever the facts say)."""
    return list(dict.fromkeys(m.group(0) for m in _RESEARCH.finditer(text)))[:4]


def make_copy_validator(allowed: str = ""):
    """``validate_copy`` that accepts the claims the owner stated about this business."""

    def validate(data: dict[str, Any]) -> dict[str, Any]:
        return validate_copy(data, allowed)

    return validate


def validate_copy(data: dict[str, Any], allowed: str = "") -> dict[str, Any]:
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
    if len(content["hero_headline"].split()) > 8:
        raise ValueError("hero_headline must be at most 8 words")
    if content["tagline"].strip(" .!").lower() == content["hero_headline"].strip(" .!").lower():
        raise ValueError("the tagline must say something different from the hero_headline")  # seen live: the same line twice
    services = data.get("services")
    if not isinstance(services, list) or not 3 <= len(services) <= 4:
        raise ValueError("services must be a list of 3 or 4 items")
    if not all(isinstance(s, dict) for s in services):
        raise ValueError("each service needs a title, a description and an image_prompt")
    content["services"] = [
        {"title": _text(s.get("title"), "services.title", 60), "description": _text(s.get("description"), "services.description", 320)}
        for s in services
    ]
    # Each photo is described next to its own service, so the photos follow the services (seen live:
    # four prompts in a separate list came in another order, and "Roof leak repairs" showed pavers).
    prompts = [_text(data.get("hero_image_prompt"), "hero_image_prompt", 600)]
    prompts += [_text(s.get("image_prompt"), "services.image_prompt", 600) for s in services]
    reasons = data.get("reasons")
    if not isinstance(reasons, list) or len(reasons) != 3:
        raise ValueError("reasons must be a list of exactly 3 items")
    content["reasons"] = []
    for r in reasons:
        if isinstance(r, str):
            r = {"title": r.split(".")[0][:60], "text": r}
        if not isinstance(r, dict):
            raise ValueError("each reason needs a title and a text")
        content["reasons"].append({"title": _text(r.get("title"), "reasons.title", 60), "text": _text(r.get("text"), "reasons.text", 240)})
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

    words = json.dumps({k: v for k, v in content.items() if k != "image_prompts"}, ensure_ascii=False)
    leaked = research_notes(words)
    if leaked:
        raise ValueError(
            "the copy repeats our research notes about the lead (" + ", ".join(f"'{w}'" for w in leaked) + "). Those are for "
            "the agency, not the customer: rewrite every sentence that mentions listings, how valuable the work is, a "
            "published email, websites or search results so it talks about the work and the customer instead"
        )
    found = invented_facts(words, allowed)
    if found:
        raise ValueError(
            "the copy states facts nobody gave you — " + "; ".join(found) + ". Rewrite every sentence (headline, services, "
            "FAQs included) that contains those words so it no longer says them; no years, awards, reviews, prices, "
            "licences, phone numbers, guarantees, rankings, delivery, hours or other details about how they operate"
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


def copy_prompt(prospect: dict[str, Any], category: str, theme_label: str, design_notes: list[str], revision: str = "") -> str:
    known = [f"Name: {prospect['name']}", f"Trade: {category}"]
    known.append(f"Location: {prospect['location']}" if prospect["location"] else "Location: unknown")
    personality = (prospect.get("personality") or "").strip()
    facts = (prospect.get("facts") or "").strip()
    if personality:
        known.append(f"Personality (write in this voice): {personality}")
    if facts:
        known += [
            "You may use these facts the owner of the agency checked (and only these):",
            *[f"- {line.strip()}" for line in facts.splitlines() if line.strip()],
        ]
    lines = [
        today_line(),
        "You write the copy for a one-page website that Web Studio (a small web-design agency) is building for a local business.",
        "",
        "What we know about the business (nothing else is known):",
        *known,
        "",
        f"Design direction: {theme_label}. Short, scannable copy; a clear visual hierarchy from headline to call to action.",
    ]
    if design_notes:
        lines += ["Notes from our design lectures to apply:", *[f"- {n}" for n in design_notes], ""]
    if revision:
        lines += [f"This is a revision. Fix this: {revision}", ""]
    lines += [
        "Rules:",
        "- Write warmly and concretely for this trade; plain English, no hype.",
        "- NEVER invent facts beyond the ones listed above: no founding year or years in business, no awards, reviews, ratings or testimonials, no prices,",
        "  no licences/certifications/insurance claims, no phone numbers, no guarantees, no '24/7' or 'same-day', no rankings.",
        "- The facts may include our research notes about the lead (listings, how valuable the job is, published emails, licence",
        "  records, reviews' age, websites or search results). Those are for us: never mention them on the page.",
        "- Do not describe their history, team, premises, opening hours, delivery, ordering or booking methods: nobody told you.",
        "- Describe services this trade typically offers, without promising specifics.",
        "- The hero headline names a benefit for the customer (not 'Welcome to ...'); the tagline is different from it.",
        "- Calls to action invite contact (e.g. 'Get in touch', 'Ask about a cake'), never 'Order now', 'Book now' or 'Visit us'.",
        "- If the location is unknown, area_served is an empty string and you do not name a town anywhere.",
        "- FAQs: general questions about the work itself (what it involves, how to start). NOT about delivery, opening hours,",
        "  prices, booking, payment or location; answers stay general and invite them to get in touch.",
        "- Photos: hero_image_prompt for the top of the page, and each service's own image_prompt showing that service.",
        "  Realistic photos of the work or the place, natural light, no people's faces in close-up, and NO text, signs, letters",
        "  or logos in the image. They show what the business's name says it works on (palm trees for a palm tree service).",
        "",
        "Reply with JSON only, exactly these keys:",
        '{"business_name": "", "tagline": "<max 8 words>", "hero_headline": "<max 8 words>", "hero_subheadline": "<1 sentence>",',
        ' "hero_image_prompt": "<hero photo: 10-25 words describing the scene>",',
        ' "services": [{"title": "", "description": "<2 sentences>", "image_prompt": "<photo of this service: 10-25 words>"}, ... 3 or 4 items],',
        ' "reasons": [{"title": "", "text": "<1 sentence>"}, ... exactly 3],',
        ' "about": "<one paragraph, 3-4 sentences, no invented facts>", "area_served": "",',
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


def archive_previous(folder: Path) -> Path | None:
    """Move the current version into versions/<timestamp>/ before rebuilding."""
    present = [folder / name for name in SITE_FILES if (folder / name).exists()]
    if not present:
        return None
    target = folder / "versions" / datetime.now().strftime("%Y%m%d-%H%M%S")
    target.mkdir(parents=True, exist_ok=True)
    for path in present:
        shutil.move(str(path), str(target / path.name))
    return target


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
            "--disable-extensions", "--mute-audio", f"--user-data-dir={profile}", f"--window-size={width},{height}",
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


async def build_site(company: Company, order: dict[str, Any]) -> Outcome:
    prospect = company.prospects.get(order["prospect_id"]) if order["prospect_id"] else None
    if prospect is None:
        raise DepartmentError("This order has no business to build a site for")
    done = order["result"]
    name = prospect["name"]
    revision = str(order["input"].get("reason") or "") if order["kind"] == "revise_site" else ""

    # 1. Understand the business.
    if "understand" not in done:
        company.progress(order, f"Understanding {name}")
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
        company.progress(order, f"Understood {name}: {category}", understand={"category": category, "certain": certain, "notes": notes})
    understand = order["result"]["understand"]
    category = understand["category"]

    # 2. Design brief (automatic).
    if "brief" not in order["result"]:
        company.progress(order, "Design brief")
        theme, accent, schema = choose_theme(category, name)
        own = accent_from_colors(prospect.get("brand_colors") or "", THEMES[theme])  # the business's own colours win
        notes, sources = await design_notes(company)
        company.progress(
            order, "Design brief ready",
            brief={"theme": theme, "accent": own or accent, "accent_from": (prospect.get("brand_colors") or "") if own else "trade",
                   "schema": schema, "design_notes": notes, "sources": sources},
        )
    brief = order["result"]["brief"]
    theme = THEMES[brief["theme"]]

    # 3. Copy.
    if "copy" not in order["result"]:
        company.progress(order, "Writing the copy")
        allowed = f"{prospect.get('facts') or ''} {prospect.get('personality') or ''}"
        content, model = await company.ask_json(
            order, copy_prompt(prospect, category, theme.label, brief["design_notes"], revision), make_copy_validator(allowed)
        )
        company.progress(order, "Copy written", copy=content, model=model)
    content = order["result"]["copy"]

    # Where the files go (decided once; a rebuild archives the previous version first).
    if "folder" not in order["result"]:
        existing = company.sites.for_prospect(prospect["id"])
        slug = existing["slug"] if existing else slugify(name)
        n = 2
        while company.sites.slug_taken(slug, prospect["id"]):
            slug = f"{slugify(name)}-{n}"
            n += 1
        folder = site_folder(company.sites_root, slug)
        folder.mkdir(parents=True, exist_ok=True)
        archived = archive_previous(folder)
        company.sites.save(prospect["id"], slug=slug, folder=str(folder), status="building", theme=brief["theme"], model=order["result"].get("model"), content=content)
        company.progress(order, "Folder ready", folder=str(folder), slug=slug, archived=str(archived) if archived else None)
    folder = site_folder(company.sites_root, order["result"]["slug"])

    # 4. Photos, one at a time (each one is kept as soon as it is saved).
    engine = company.app.state.images
    photos: dict[str, str] = dict(order["result"].get("photos") or {})
    if engine is not None and getattr(engine, "installed", False):
        from backend.poiesis.engine import GenerationStopped, ImageRequest

        released = False
        for i, slot in enumerate(PHOTO_SLOTS):
            if slot in photos and (folder / photos[slot]).is_file():
                continue
            if not released:
                # The chat model and the image model share the graphics memory (seen live:
                # CL_OUT_OF_RESOURCES with the copywriter's model still loaded).
                await company.release_model(order["department"])
                released = True
            company.progress(order, f"Photos {i + 1} of {len(PHOTO_SLOTS)}")
            subject = category if slot == "hero" else f"{category}: {content['services'][i - 1]['title'].lower()}"
            # Seen live: "a photograph for a website" makes the model paint a web page with fake text.
            prompt = f"Realistic photograph, {subject}. {content['image_prompts'][i]}. Natural light, high detail, real-world scene"
            request = ImageRequest(prompt=prompt, negative_prompt=PHOTO_NEGATIVE, size="banner" if slot == "hero" else "landscape", quality="standard")
            try:
                try:
                    generated = await engine.generate(request)
                except GenerationStopped:
                    raise
                except Exception as exc:  # once more, with the graphics memory freed
                    log.warning("Photo %d failed (%s); freeing graphics memory and trying again", i + 1, exc)
                    if hasattr(engine, "unload"):
                        await anyio.to_thread.run_sync(engine.unload)
                    await company.release_model(order["department"])
                    generated = await engine.generate(request)
            except Exception as exc:
                raise DepartmentError(f"Photo {i + 1} could not be made: {exc}") from None
            relative = f"images/{slot}.jpg"
            await anyio.to_thread.run_sync(save_photo, generated.image, folder / relative)
            photos[slot] = relative
            company.progress(order, f"Photos {i + 1} of {len(PHOTO_SLOTS)} done", photos=photos)
        photo_note = None
    else:
        photo_note = "No image model is installed, so the site has no photos yet."

    # 5. Build.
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
        company.progress(order, "Building the page")
        profile = company.profile()
        credit = f"Site by {profile['agency_name']}" if profile["agency_name"] else ""
        facts = {"name": name, "location": prospect["location"], "phone": prospect["phone"], "email": prospect["email"]}
        page = render_site(content, facts, theme_key=brief["theme"], accent=brief["accent"], schema_type=brief["schema"], images=photos, credit=credit)
        (folder / "index.html").write_text(page, encoding="utf-8")
        company.audit(order, "write_site", {"folder": str(folder), "file": "index.html"}, result=f"{len(page):,} characters")
        company.progress(order, "Page built", built=True)

    # 6. Preview.
    if "previews" not in order["result"]:
        company.progress(order, "Taking preview screenshots")
        previews = await company.take_previews(folder)
        company.progress(order, "Previews taken", previews=previews)
    previews = order["result"]["previews"]

    # 7. Save the record of what was made.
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
        "from_the_owner": {k: prospect.get(k) or "" for k in ("brand_colors", "personality", "facts")},
        "accent_from": brief.get("accent_from", "trade"),
        "missing": missing,
        "design_sources": brief["sources"],
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    (folder / "site.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    (folder / "README.txt").write_text(
        README.format(name=name, date=datetime.now().date().isoformat(), missing="\n".join(f"- {m}" for m in missing) or "- nothing"),
        encoding="utf-8",
    )
    site = company.sites.save(
        prospect["id"],
        slug=order["result"]["slug"],
        folder=str(folder),
        status="ready",
        theme=brief["theme"],
        model=order["result"].get("model"),
        content={**content, "notes": notes, "missing": missing, "photos": photos, "previews": previews, "category": category},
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
    company.handoff(order, "outreach", "draft_email", handoff)
    return Outcome("done", f"Site ready: {folder.name}", site_id=site["id"], handoff=handoff)

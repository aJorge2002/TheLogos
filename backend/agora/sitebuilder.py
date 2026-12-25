"""Web Studio's page builder: content + theme → one self-contained, accessible index.html.

One layout, after the owner's reference trade sites (2026-12-03): a dark top bar with the area,
a monogram beside the name, a dark hero split on a diagonal with a photo (an accent pill with
the trade and town, a two-tone headline, a checklist of known facts, the phone as the main
button), a quote card over the hero's edge (what to tell them and how to call — no form, a
static page cannot send one), numbered photo cards for services, a dark "How it works" band,
"About us" with the areas served and a note on the work there, questions, and a dark contact
band. Motion is CSS only (entrance and scroll reveals), off under prefers-reduced-motion.
Nothing on the page claims what the owner did not tell us: no badges, brands, stars or hours.

Three themes set colour and type:
- ``editorial`` (warm, serif headings) — food, hospitality, retail and beauty.
- ``premium`` (bold trade: white, near-black bands, condensed uppercase headings, a bright accent
  as a colour block) — trades and technical services.
- ``minimal`` (clean sans) — professional and health services.

Pages make no external requests: CSS is inline, fonts are system stacks, images are local files,
the favicon is a data URI.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

PHONE_PLACEHOLDER = "[Add phone number]"
EMAIL_PLACEHOLDER = "[Add email address]"
ADDRESS_PLACEHOLDER = "[Add address or area]"


@dataclass(frozen=True)
class Theme:
    key: str
    label: str
    bg: str
    surface: str
    text: str
    muted: str
    line: str
    footer_bg: str
    footer_text: str
    bright_accents: bool  # bright accent with near-black text on it (else a deep accent with white text)
    font_head: str
    font_body: str
    radius: str
    upper_heads: bool = False


SANS = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
SERIF = 'Georgia, "Iowan Old Style", "Palatino Linotype", "Book Antiqua", serif'
# Condensed bold sans, the usual voice of trade sites: present on Windows (Bahnschrift), macOS/iOS
# (Avenir Next Condensed) and Android (sans-serif-condensed); used with font-stretch: condensed.
CONDENSED = '"Bahnschrift", "Avenir Next Condensed", "Roboto Condensed", "Arial Narrow", sans-serif-condensed, ' + SANS

THEMES = {
    "editorial": Theme("editorial", "Warm editorial", "#faf8f4", "#f1ece3", "#1c1a17", "#57514a", "#e2dbcf", "#1c1a17", "#ece6dc", False, SERIF, SANS, "6px"),
    "premium": Theme("premium", "Bold trade", "#ffffff", "#f2f3f5", "#111318", "#4b5160", "#dcdfe5", "#111318", "#d9dce3", True, CONDENSED, SANS, "4px", True),
    "minimal": Theme("minimal", "Clean minimal", "#ffffff", "#f4f6f9", "#111827", "#4b5563", "#e5e7eb", "#111827", "#e5e7eb", False, SANS, SANS, "8px"),
}

# Accent colours, used as colour blocks (buttons, the facts strip, bars), never as text on the page.
# Deep accents carry white text; bright ones near-black text. Every pair keeps a contrast of at least 4.5:1 (tested).
LIGHT_ACCENTS = {
    "rust": "#9a3412",
    "blue": "#1d4ed8",
    "green": "#166534",
    "plum": "#7e22ce",
    "teal": "#0f766e",
    "rose": "#be123c",
    "ink": "#1e3a5f",
}
DARK_ACCENTS = {
    "cyan": "#38bdf8",
    "amber": "#fbbf24",
    "lime": "#a3e635",
    "coral": "#fb923c",
    "mint": "#34d399",
    "violet": "#c4b5fd",
}

# Trade words → (theme, accent, schema.org type)
_TRADES: list[tuple[tuple[str, ...], str, str, str]] = [
    (("bakery", "bake", "patisserie", "cake", "bread", "crumb"), "editorial", "rust", "Bakery"),
    (("cafe", "café", "coffee", "tea room", "espresso"), "editorial", "rust", "CafeOrCoffeeShop"),
    (("restaurant", "bistro", "kitchen", "pizza", "grill", "diner", "takeaway", "catering"), "editorial", "rose", "Restaurant"),
    (("florist", "flower", "garden centre"), "editorial", "green", "Florist"),
    (("salon", "hair", "barber", "beauty", "nail", "spa ", "lashes", "brow"), "editorial", "plum", "BeautySalon"),
    (("butcher", "deli", "grocer", "farm shop", "boutique", "gift", "shop", "store"), "editorial", "teal", "Store"),
    (("hvac", "heating", "cooling", "air con", "boiler", "furnace", "ventilation"), "premium", "cyan", "HVACBusiness"),
    (("electric", "spark", "electrician", "wiring", "ev charger"), "premium", "amber", "Electrician"),
    (("plumb", "drain", "pipe"), "premium", "cyan", "Plumber"),
    (("pool",), "premium", "cyan", "HomeAndConstructionBusiness"),
    (("roof", "builder", "construction", "building", "joiner", "carpent", "decorat", "painter", "plaster"), "premium", "coral", "HomeAndConstructionBusiness"),
    (("landscap", "gardener", "garden", "tree", "arborist", "lawn"), "premium", "lime", "HomeAndConstructionBusiness"),
    (("mechanic", "garage", "auto", "car ", "tyre", "tire", "mot "), "premium", "coral", "AutoRepair"),
    (("locksmith", "security", "alarm"), "premium", "violet", "Locksmith"),
    (("cleaning", "cleaner", "solar", "repair", "handyman", "it support", "computer"), "premium", "mint", "HomeAndConstructionBusiness"),
    (("dentist", "dental"), "minimal", "teal", "Dentist"),
    (("physio", "clinic", "therapy", "therapist", "chiropract", "osteopath", "massage", "health"), "minimal", "teal", "MedicalBusiness"),
    (("accountant", "accounting", "bookkeep", "tax "), "minimal", "ink", "AccountingService"),
    (("lawyer", "solicitor", "legal", "law firm"), "minimal", "ink", "LegalService"),
    (("consult", "agency", "insurance", "estate agent", "tutor", "coach", "photograph", "studio", "design"), "minimal", "blue", "ProfessionalService"),
]


def choose_theme(category: str, name: str = "") -> tuple[str, str, str]:
    """(theme key, accent hex, schema.org type) for a trade."""
    text = f" {category} {name} ".lower()
    for words, theme, accent, schema in _TRADES:
        if any(re.search(r"\b" + re.escape(word), text) for word in words):  # word starts: "spa" is not "spark"
            palette = DARK_ACCENTS if THEMES[theme].bright_accents else LIGHT_ACCENTS
            return theme, palette[accent], schema
    digest = int(hashlib.sha256(text.encode()).hexdigest(), 16)
    accents = list(LIGHT_ACCENTS.values())
    return "editorial", accents[digest % len(accents)], "LocalBusiness"


# --- colour helpers (contrast is tested) -----------------------------------------------------------


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def on_accent(theme: Theme) -> str:
    return "#0d0f14" if theme.bright_accents else "#ffffff"


# --- rendering -------------------------------------------------------------------------------------


def _e(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _placeholder(text: str) -> str:
    return f'<span class="placeholder">{_e(text)}</span>'


def _tel(phone: str) -> str:
    return "tel:" + re.sub(r"[^\d+]", "", phone)


def favicon(name: str, accent: str, ink: str) -> str:
    letter = html.escape((name.strip()[:1] or "•").upper())
    fg = ink
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="{accent}"/>'
        f'<text x="32" y="44" font-family="Arial, sans-serif" font-size="36" font-weight="700" text-anchor="middle" fill="{fg}">{letter}</text></svg>'
    )
    return "data:image/svg+xml," + quote(svg)


def json_ld(facts: dict[str, Any], schema_type: str, content: dict[str, Any], has_photo: bool = True) -> str:
    """LocalBusiness structured data with only what is known about the business."""
    data: dict[str, Any] = {"@context": "https://schema.org", "@type": schema_type, "name": facts["name"]}
    if content.get("seo_description"):
        data["description"] = content["seo_description"]
    if has_photo:
        data["image"] = "images/hero.jpg"
    if facts.get("location"):
        data["address"] = facts["location"]
        data["areaServed"] = facts["location"]
    if facts.get("phone"):
        data["telephone"] = facts["phone"]
    if facts.get("email"):
        data["email"] = facts["email"]
    return json.dumps(data, ensure_ascii=False, indent=2).replace("</", "<\\/")


def trade_label(category: str) -> str:
    """'roofing; handyman' → 'Roofing & handyman' (shown under the name and above the headline)."""
    parts = [p.strip() for p in re.split(r"[;/,]", category or "") if p.strip()]
    label = " & ".join(parts)
    return label[:1].upper() + label[1:]


def place_names(location: str) -> list[str]:
    """'Palm Beach Gardens / Lake Park' → both towns (the area list and the accent words)."""
    return [t.strip() for t in re.split(r"[/;,]| and | & ", location or "") if len(t.strip()) > 2]


def headline_html(headline: str, places: list[str]) -> str:
    """The headline with its key words in the accent colour, as on the reference trade sites: the
    town when the headline names it, otherwise the last two words."""
    for place in sorted(places, key=len, reverse=True):
        at = headline.lower().find(place.lower())
        if at >= 0:
            end = at + len(place)
            return f'{_e(headline[:at])}<span class="hl">{_e(headline[at:end])}</span>{_e(headline[end:])}'
    words = headline.split()
    if len(words) < 3:
        return _e(headline)
    return f'{_e(" ".join(words[:-2]))} <span class="hl">{_e(" ".join(words[-2:]))}</span>'


def monogram(name: str) -> str:
    """Up to two initials for the brand mark ('Maverick Roofing Repair' → 'MR')."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", name) if w.lower() not in {"the", "and", "of", "inc", "llc", "co", "ltd"}]
    return "".join(w[0] for w in words[:2]).upper() or "•"


# Three steps every trade has in common: nothing here is a claim about how this business works.
STEPS = (
    ("Call or email", "Tell us what the job is and where you are. A photo of the problem helps."),
    ("Talk it through", "We go over what needs doing and answer your questions before anything starts."),
    ("Get it done", "The work is done at a time agreed with you."),
)


def render_site(
    content: dict[str, Any],
    facts: dict[str, Any],
    *,
    theme_key: str,
    accent: str,
    schema_type: str,
    images: dict[str, str],
    credit: str = "",
    trade: str = "",
) -> str:
    """The finished page. ``facts``: name, location, phone, email (empty when unknown).
    ``images``: hero, service1..3 → relative paths (missing ones are skipped). ``trade``: the
    category, shown as a label."""
    theme = THEMES[theme_key]
    name = facts["name"]
    phone, email, location = facts.get("phone") or "", facts.get("email") or "", facts.get("location") or ""
    ink = on_accent(theme)
    services = content["services"]
    prompts = content.get("image_prompts") or []
    trade = trade_label(trade)
    area = content.get("area_served") or location
    places = place_names(location)
    first_town = places[0] if places else ""

    def alt(i: int, fallback: str) -> str:  # the photo's own description, not just the service name
        return prompts[i] if i < len(prompts) and prompts[i] else fallback

    tel = _e(_tel(phone)) if phone else ""
    primary_cta = _e(content.get("cta_primary") or "Get in touch")
    secondary_cta = _e(content.get("cta_secondary") or "Our services")
    if phone:
        header_cta = f'<a class="btn btn-primary btn-small header-call" href="{tel}">{ICON_PHONE}Call {_e(phone)}</a>'
        hero_actions = (
            f'<a class="btn btn-primary btn-big" href="{tel}">{ICON_PHONE}Call {_e(phone)}</a>'
            f'<a class="btn btn-ghost" href="#contact">{primary_cta}</a>'
        )
    else:
        header_cta = f'<a class="btn btn-primary btn-small" href="#contact">{primary_cta}</a>'
        hero_actions = f'<a class="btn btn-primary btn-big" href="#contact">{primary_cta}</a><a class="btn btn-ghost" href="#services">{secondary_cta}</a>'

    topbar_left = f"{ICON_PIN}<span>Serving {_e(area)}</span>" if area else f"<span>{_e(content.get('tagline'))}</span>"
    topbar_right = "".join(
        [f'<a class="topbar-link" href="mailto:{_e(email)}">{ICON_MAIL}{_e(email)}</a>' if email else "",
         f'<a class="topbar-link topbar-phone" href="{tel}">{ICON_PHONE}{_e(phone)}</a>' if phone else ""]
    )
    kicker = " · ".join(_e(x) for x in (trade, first_town or area) if x)  # seen live: two towns wrapped on phones

    hero_image = images.get("hero")
    hero_media = (
        f'<div class="hero-media"><img src="{_e(hero_image)}" alt="{_e(alt(0, trade or name))}" width="1600" height="900"></div>'
        if hero_image
        else ""
    )
    highlights = content.get("highlights") or [s["title"] for s in services][:4]
    checks = "".join(f"<li>{_e(h[:1].upper() + h[1:])}</li>" for h in highlights)  # seen live: "pool repairs"
    headline = content["hero_headline"]

    # The quote card: what to tell them and how to reach them. No form: a static page cannot send one.
    quote_action = (
        f'<a class="btn btn-primary btn-big" href="{tel}">{ICON_PHONE}Call {_e(phone)}</a>'
        if phone
        else (f'<a class="btn btn-primary btn-big" href="mailto:{_e(email)}">{ICON_MAIL}Email us</a>' if email else
              f'<a class="btn btn-primary btn-big" href="#contact">{primary_cta}</a>')
    )
    quote_items = "".join(f"<li><span>{n}</span>{_e(text)}</li>" for n, text in (
        ("1", "What the job is"), ("2", f"Where you are{' in ' + first_town if first_town else ''}"), ("3", "A photo, if you have one")))

    cards, more = [], []
    for i, service in enumerate(services, start=1):
        image = images.get(f"service{i}")
        # Seen live: two short sentences beside a large photo looked unfinished; each card ends with a way to ask.
        ask = f'<a class="service-link" href="{tel or "#contact"}">Ask about {_e(service["title"][:1].lower() + service["title"][1:])}</a>'
        text = f'<h3>{_e(service["title"])}</h3><p>{_e(service["description"])}</p>{ask}'
        if image:
            cards.append(
                f'<article class="service reveal"><div class="service-photo"><img src="{_e(image)}" alt="{_e(alt(i, service["title"]))}" '
                f'loading="lazy" width="800" height="600"><span class="num">{i:02d}</span></div><div class="service-text">{text}</div></article>'
            )
        else:  # seen live: a lone photo-less row after the photo rows looked unfinished
            more.append(f'<article class="service-more reveal"><span class="num">{i:02d}</span>{text}</article>')
    services_html = f'<div class="services">{"".join(cards)}</div>' + (f'<div class="services-more">{"".join(more)}</div>' if more else "")
    services_title = f"{trade} in {first_town}" if trade and first_town else (trade or "What we do")

    steps = "".join(
        f'<li class="step reveal"><span class="step-num">{n:02d}</span><div><h3>{_e(title)}</h3><p>{_e(text)}</p></div></li>'
        # Seen live: "Call or email" above a yellow "[Add email address]" placeholder.
        for n, (title, text) in enumerate(
            [(("Call or email" if email else "Call us") if phone else ("Email us" if email else "Get in touch"), STEPS[0][1]), *STEPS[1:]], start=1
        )
    )

    local_note = content.get("local_note") or ""
    local_block = (
        f'<div class="local reveal"><p class="eyebrow">Local knowledge</p><h3 id="local-title">{_e(f"Working in {first_town}" if first_town else "How we work")}</h3>'
        f'<p>{_e(local_note)}</p></div>'
        if local_note
        else ""
    )
    areas = (
        f'<div class="area-list"><p class="area-head">Areas we serve</p><ul class="areas">{"".join(f"<li>{_e(p)}</li>" for p in places)}</ul></div>'
        if places
        else (f'<p class="area"><strong>Area served:</strong> {_e(area)}</p>' if area else "")
    )

    faqs = "".join(f'<details class="reveal"><summary>{_e(f["question"])}</summary><p>{_e(f["answer"])}</p></details>' for f in content["faqs"])
    faq_aside = (
        f'<div class="faq-call"><p>Have a question that is not here?</p><a class="btn btn-primary" href="{tel}">{ICON_PHONE}Call {_e(phone)}</a></div>'
        if phone
        else ""
    )

    contact_rows = []
    if phone:
        contact_rows.append(f'<a class="btn btn-primary btn-big" href="{tel}">Call {_e(phone)}</a>')
    if email:
        kind = "btn-ghost" if phone else "btn-primary btn-big"  # the phone leads when there is one
        contact_rows.append(f'<a class="btn {kind}" href="mailto:{_e(email)}">Email {_e(email)}</a>')
    contact_lines = []
    if not email:
        contact_lines.append(f'<p class="contact-line">Email: {_placeholder(EMAIL_PLACEHOLDER)}</p>')
    if not phone:
        contact_lines.append(f'<p class="contact-line">Phone: {_placeholder(PHONE_PLACEHOLDER)}</p>')
    where = _e(location) if location else _placeholder(ADDRESS_PLACEHOLDER)

    call_bar = f'<a class="call-bar" href="{tel}">{ICON_PHONE}Call {_e(phone)}</a>' if phone else ""
    credit_line = f'<p class="credit">{_e(credit)}</p>' if credit else ""
    footer_contact = " · ".join(x for x in (_e(phone), _e(email), _e(location)) if x)
    nav = '<a href="#services">Services</a><a href="#how">How it works</a><a href="#about">About</a><a href="#faq">Questions</a><a href="#contact">Contact</a>'

    css = _css(theme, accent, ink)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(content.get("seo_title") or name)}</title>
<meta name="description" content="{_e(content.get("seo_description"))}">
<meta property="og:type" content="website">
<meta property="og:title" content="{_e(content.get("seo_title") or name)}">
<meta property="og:description" content="{_e(content.get("seo_description"))}">
{f'<meta property="og:image" content="{_e(hero_image)}">' if hero_image else ''}
<meta name="theme-color" content="{theme.footer_bg}">
<link rel="icon" href="{favicon(name, accent, ink)}">
<script type="application/ld+json">
{json_ld(facts, schema_type, content, bool(hero_image))}
</script>
<style>{css}</style>
</head>
<body class="theme-{theme.key}">
<a class="skip" href="#main">Skip to content</a>
<div class="topbar"><div class="wrap topbar-row"><span class="topbar-item">{topbar_left}</span><span class="topbar-right">{topbar_right}</span></div></div>
<header class="site-header">
  <div class="wrap header-row">
    <a class="brand" href="#top"><span class="brand-mark" aria-hidden="true">{_e(monogram(name))}</span><span class="brand-words"><span class="brand-name">{_e(name)}</span>{f'<span class="brand-trade">{_e(trade)}</span>' if trade else ''}</span></a>
    <nav aria-label="Main">{nav}</nav>
    {header_cta}
  </div>
</header>
<main id="main">
  <section class="hero{'' if hero_media else ' no-photo'}" id="top">
    {hero_media}
    <div class="wrap hero-inner">
      <div class="hero-text">
        {f'<p class="kicker">{kicker}</p>' if kicker else ''}
        <h1{' class="long"' if len(headline) > 36 else ''}>{headline_html(headline, places)}</h1>
        <p class="lede">{_e(content["hero_subheadline"])}</p>
        <ul class="checks">{checks}</ul>
        <div class="actions">{hero_actions}</div>
      </div>
    </div>
  </section>
  <div class="wrap quote-wrap">
    <div class="quote-card" role="group" aria-labelledby="quote-title">
      <h2 id="quote-title">Get a quote</h2>
      <ul class="quote-items" aria-label="What to tell us">{quote_items}</ul>
      {quote_action}
    </div>
  </div>

  <section class="section" id="services" aria-labelledby="services-title">
    <div class="wrap">
      <div class="section-head"><p class="eyebrow">What we do</p><h2 id="services-title">{_e(services_title)}</h2></div>
      {services_html}
    </div>
  </section>

  <section class="band" id="how" aria-labelledby="how-title">
    <div class="wrap band-grid">
      <div class="band-head reveal">
        <p class="eyebrow">How it works</p>
        <h2 id="how-title">From your first call to the finished job</h2>
        {f'<a class="btn btn-primary" href="{tel}">{ICON_PHONE}Call {_e(phone)}</a>' if phone else f'<a class="btn btn-primary" href="#contact">{primary_cta}</a>'}
      </div>
      <ol class="steps">{steps}</ol>
    </div>
  </section>

  <section class="section" id="about" aria-labelledby="about-title">
    <div class="wrap about-grid{' single' if not local_block else ''}">
      <div class="about reveal">
        <p class="eyebrow">About us</p>
        <h2 id="about-title">{_e(name)}</h2>
        <p>{_e(content["about"])}</p>
        {areas}
      </div>
      {local_block}
    </div>
  </section>

  <section class="section tinted faq" id="faq" aria-labelledby="faq-title">
    <div class="wrap faq-grid">
      <div class="faq-head"><p class="eyebrow">Questions</p><h2 id="faq-title">Common questions</h2>{faq_aside}</div>
      <div class="faq-list">{faqs}</div>
    </div>
  </section>

  <section class="contact" id="contact" aria-labelledby="contact-title">
    <div class="wrap contact-grid">
      <div>
        <h2 id="contact-title">{_e(content.get("contact_headline") or "Get in touch")}</h2>
        <p>{_e(content.get("contact_text") or "Tell us what the job is and where you are.")}</p>
      </div>
      <div class="contact-box">
        <div class="contact-actions">{''.join(contact_rows)}</div>
        {''.join(contact_lines)}
        <p class="contact-line">Where: {where}</p>
      </div>
    </div>
  </section>
</main>
<footer class="site-footer">
  <div class="wrap footer-row">
    <div><p class="brand-name">{_e(name)}</p><p>{_e(content.get("tagline"))}</p></div>
    <div><p>{footer_contact}</p>{credit_line}</div>
  </div>
</footer>
{call_bar}
</body>
</html>
"""


# Small inline icons (no external requests); they inherit the text colour.
_SVG = '<svg class="icon" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
ICON_PHONE = _SVG + '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z"/></svg>'
ICON_MAIL = _SVG + '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 6-10 7L2 6"/></svg>'
ICON_PIN = _SVG + '<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 0 1 16 0z"/><circle cx="12" cy="10" r="3"/></svg>'


def _css(t: Theme, accent: str, ink: str) -> str:
    head_case = "uppercase" if t.upper_heads else "none"
    head_stretch = "condensed" if t.font_head == CONDENSED else "normal"
    head_weight = "600" if t.font_head == SERIF else "700"
    head_spacing = ".01em" if t.upper_heads else "-.01em"
    head_leading = "1.02" if t.upper_heads else "1.12"
    # On the dark bands a bright accent reads as text; a deep one does not, so text there stays light
    # and the accent words are underlined in the accent instead.
    band_link = accent if t.bright_accents else t.footer_text
    hl_rule = "" if t.bright_accents else f"text-decoration:underline;text-decoration-color:{accent};text-decoration-thickness:.12em;text-underline-offset:.12em;"
    dark = t.footer_bg
    return f"""
*,*::before,*::after{{box-sizing:border-box}}
html{{scroll-behavior:smooth;-webkit-text-size-adjust:100%}}
body{{margin:0;background:{t.bg};color:{t.text};font:400 1.0625rem/1.6 {t.font_body};padding-bottom:4.75rem}}
@media (min-width:760px){{body{{padding-bottom:0}}}}
img{{max-width:100%;display:block}}
a{{color:inherit}}
.icon{{flex:none}}
h1,h2,h3,.brand-name{{font-family:{t.font_head};font-stretch:{head_stretch};font-weight:{head_weight};text-transform:{head_case};letter-spacing:{head_spacing};line-height:{head_leading};margin:0 0 .5em}}
h1{{font-size:clamp(2.5rem,5.4vw,4.4rem)}}
h2{{font-size:clamp(1.9rem,3.6vw,2.8rem)}}
h3{{font-size:clamp(1.25rem,1.8vw,1.45rem)}}
p{{margin:0 0 1em}}
.wrap{{width:min(1180px,100% - 2.5rem);margin-inline:auto}}
.skip{{position:absolute;left:-999px;top:0;background:{accent};color:{ink};padding:.5rem 1rem;z-index:10}}
.skip:focus{{left:1rem}}
:focus-visible{{outline:3px solid {accent};outline-offset:3px}}
.btn{{display:inline-flex;align-items:center;justify-content:center;gap:.55rem;min-height:48px;padding:.7rem 1.35rem;border-radius:{t.radius};font-weight:700;text-decoration:none;border:2px solid transparent;white-space:nowrap;transition:transform .2s ease,filter .2s ease,box-shadow .2s ease}}
.btn-primary{{background:{accent};color:{ink};box-shadow:0 6px 18px -8px {accent}}}
.btn-primary:hover{{filter:brightness(.95);transform:translateY(-2px)}}
.btn-ghost{{border-color:currentColor}}
.btn-ghost:hover{{transform:translateY(-2px)}}
.btn-big{{font-size:1.12rem;min-height:56px;padding:.8rem 1.6rem}}
.btn-small{{min-height:42px;padding:.45rem 1rem;font-size:.95rem}}
.placeholder{{background:#fff3c4;color:#5c4400;padding:.05rem .35rem;border-radius:4px;font-weight:600}}
.eyebrow{{display:inline-flex;align-items:center;gap:.5rem;font-size:.8rem;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:{t.muted};margin-bottom:.9rem}}
.eyebrow::before{{content:"";width:.5rem;height:.5rem;border-radius:50%;background:{accent}}}
/* top bar and header */
.topbar{{background:{dark};color:{t.footer_text};font-size:.88rem}}
.topbar-row{{display:flex;justify-content:space-between;align-items:center;gap:1rem;padding:.5rem 0}}
.topbar-item,.topbar-link{{display:inline-flex;align-items:center;gap:.45rem}}
.topbar-right{{display:none;gap:1.5rem}}
.topbar-link{{text-decoration:none;font-weight:600}}
.topbar-phone{{color:{band_link};font-weight:700}}
@media (min-width:760px){{.topbar-right{{display:flex}}}}
.site-header{{position:sticky;top:0;z-index:5;background:{t.bg};border-bottom:1px solid {t.line};box-shadow:0 8px 24px -18px rgba(0,0,0,.35)}}
.header-row{{display:flex;align-items:center;gap:1.5rem;min-height:72px}}
.brand{{display:flex;align-items:center;gap:.75rem;text-decoration:none}}
.brand-mark{{display:grid;place-items:center;width:44px;height:44px;flex:none;border-radius:{t.radius};background:{dark};color:{band_link};font-family:{t.font_head};font-stretch:{head_stretch};font-weight:700;font-size:1.25rem;box-shadow:inset 0 -4px 0 {accent}}}
.brand-words{{display:flex;flex-direction:column;line-height:1.1}}
.brand .brand-name{{font-size:1.3rem;margin:0}}
.brand-trade{{font-size:.8rem;color:{t.muted};letter-spacing:.04em}}
nav{{display:none;gap:1.4rem;margin-left:auto}}
nav a{{text-decoration:none;color:{t.muted};font-weight:600;position:relative}}
nav a::after{{content:"";position:absolute;left:0;right:0;bottom:-.3rem;height:2px;background:{accent};transform:scaleX(0);transition:transform .2s ease}}
nav a:hover{{color:{t.text}}}
nav a:hover::after{{transform:scaleX(1)}}
@media (min-width:980px){{nav{{display:flex}}}}
@media (max-width:759px){{.header-call{{display:none}}}}
.header-row .btn{{margin-left:auto}}
@media (min-width:980px){{.header-row .btn{{margin-left:0}}}}
/* hero: dark, split on a diagonal (the references) */
.hero{{position:relative;background:{dark};color:#ffffff;overflow:hidden}}
.hero-inner{{position:relative;z-index:1;padding:3.25rem 0 6.5rem}}
.kicker{{display:inline-flex;align-items:center;gap:.5rem;border:1.5px solid {accent};border-radius:999px;padding:.3rem .9rem;font-weight:700;color:{band_link};font-size:.85rem;letter-spacing:.06em;text-transform:uppercase;margin-bottom:1.25rem}}
.kicker::before{{content:"";width:.45rem;height:.45rem;border-radius:50%;background:{accent};flex:none}}
.hero h1{{color:#ffffff;max-width:15ch}}
.hero h1.long{{font-size:clamp(2.2rem,4.3vw,3.4rem);max-width:18ch}}
.hl{{color:{band_link};{hl_rule}}}
.lede{{font-size:1.18rem;max-width:46ch;color:{t.footer_text}}}
.checks{{list-style:none;margin:1.5rem 0 0;padding:0;display:grid;gap:.6rem 1.75rem;font-weight:700;color:#ffffff}}
@media (min-width:560px){{.checks{{grid-template-columns:repeat(2,max-content)}}}}
.checks li{{display:flex;align-items:center;gap:.65rem}}
.checks li::before{{content:"";width:.45rem;height:.8rem;border:solid {band_link};border-width:0 3px 3px 0;transform:rotate(45deg) translateY(-2px);flex:none;margin-right:.2rem}}
.actions{{display:flex;flex-wrap:wrap;gap:.75rem;margin-top:2rem}}
.hero .btn-ghost{{color:#ffffff}}
.hero-media{{position:relative;margin:0}}
.hero-media img{{width:100%;height:auto;aspect-ratio:4/3;object-fit:cover}}
@media (max-width:899px){{.hero-media{{order:2}}.hero{{display:flex;flex-direction:column}}.hero-inner{{padding-bottom:2.5rem}}.hero-media img{{aspect-ratio:16/10}}.hero:not(.no-photo) + .quote-wrap{{margin-top:-1.5rem}}}}
@media (min-width:900px){{
.hero-inner{{padding:5rem 0 8.5rem}}
.hero:not(.no-photo) .hero-text{{max-width:54%}}
.hero-media{{position:absolute;top:0;right:0;bottom:0;width:48%;background:{accent};clip-path:polygon(18% 0,100% 0,100% 100%,0 100%)}}
.hero-media img{{position:absolute;inset:0;width:100%;height:100%;aspect-ratio:auto;clip-path:polygon(calc(18% + 14px) 0,100% 0,100% 100%,14px 100%)}}
}}
/* the quote card over the hero's edge */
.quote-wrap{{position:relative;z-index:2;margin-top:-4rem}}
.quote-card{{display:grid;gap:1.25rem;align-items:center;background:{t.bg};color:{t.text};border:1px solid {t.line};border-radius:calc({t.radius} * 2);padding:1.5rem;box-shadow:0 24px 50px -24px rgba(0,0,0,.45)}}
.quote-card h2{{font-size:clamp(1.5rem,2.4vw,2rem);margin:0}}
.quote-items{{list-style:none;margin:0;padding:0;display:grid;gap:.6rem}}
.quote-items li{{display:flex;align-items:center;gap:.7rem;background:{t.surface};border:1px solid {t.line};border-radius:{t.radius};padding:.75rem .9rem;font-weight:600}}
.quote-items span{{display:grid;place-items:center;width:1.7rem;height:1.7rem;border-radius:50%;background:{dark};color:#ffffff;font-size:.85rem;font-weight:700;flex:none}}
@media (min-width:900px){{.quote-card{{grid-template-columns:auto 1fr auto;padding:1.5rem 1.75rem}}.quote-items{{grid-template-columns:repeat(3,1fr)}}}}
/* sections */
.section{{padding:5rem 0}}
.tinted{{background:{t.surface};border-block:1px solid {t.line}}}
.section-head{{max-width:720px;margin-bottom:2.5rem}}
.services{{display:grid;gap:1.5rem}}
@media (min-width:700px){{.services{{grid-template-columns:repeat(auto-fit,minmax(17rem,1fr))}}}}
.service{{display:flex;flex-direction:column;background:{t.bg};border:1px solid {t.line};border-radius:calc({t.radius} * 2);padding:.75rem;transition:transform .25s ease,box-shadow .25s ease,border-color .25s ease}}
.service:hover{{transform:translateY(-4px);box-shadow:0 20px 40px -24px rgba(0,0,0,.4);border-color:{accent}}}
.service-photo{{position:relative;overflow:hidden;border-radius:{t.radius}}}
.service-photo img{{width:100%;height:auto;aspect-ratio:4/3;object-fit:cover;transition:transform .5s ease}}
.service:hover .service-photo img{{transform:scale(1.04)}}
.num{{display:inline-grid;place-items:center;min-width:2.6rem;height:2.6rem;border-radius:50%;background:{accent};color:{ink};font-weight:700;font-size:.95rem}}
.service-photo .num{{position:absolute;left:.75rem;bottom:.75rem;box-shadow:0 0 0 4px {t.bg}}}
.service-text{{display:flex;flex-direction:column;flex:1;padding:1.1rem .5rem .5rem}}
.service-text p,.service-more p{{color:{t.muted};margin:0}}
.service-link{{align-self:flex-start;margin-top:auto;padding-top:1rem;font-weight:700;text-decoration:none;font-size:.92rem;letter-spacing:.03em;text-transform:uppercase}}
.service-link::after{{content:" →";display:inline-block;transition:transform .2s ease}}
.service-link:hover::after{{transform:translateX(4px)}}
.services-more{{display:grid;gap:1.5rem;margin-top:1.5rem}}
@media (min-width:700px){{.services-more{{grid-template-columns:repeat(auto-fit,minmax(16rem,1fr))}}}}
.service-more{{display:flex;flex-direction:column;gap:.6rem;border:1px solid {t.line};border-left:4px solid {accent};border-radius:{t.radius};padding:1.25rem 1.4rem}}
.service-more h3{{margin:.4rem 0 0}}
.service-more .num{{align-self:flex-start}}
/* how it works band */
.band{{background:{dark};color:{t.footer_text};padding:5rem 0}}
.band h2,.band h3{{color:#ffffff}}
.band .eyebrow{{color:{t.footer_text}}}
.band-grid{{display:grid;gap:2.5rem}}
@media (min-width:900px){{.band-grid{{grid-template-columns:.9fr 1.1fr;gap:4rem;align-items:start}}}}
.band-head .btn{{margin-top:.75rem}}
.steps{{list-style:none;margin:0;padding:0;display:grid;gap:1rem;counter-reset:step}}
.step{{display:flex;gap:1.1rem;align-items:flex-start;border:1px solid rgba(255,255,255,.14);border-radius:calc({t.radius} * 2);padding:1.25rem 1.4rem;background:rgba(255,255,255,.04)}}
.step h3{{margin:0 0 .3rem}}
.step p{{margin:0}}
.step-num{{display:grid;place-items:center;width:2.8rem;height:2.8rem;border-radius:50%;background:{accent};color:{ink};font-weight:700;flex:none}}
/* about and the local note */
.about-grid{{display:grid;gap:2.5rem}}
@media (min-width:900px){{.about-grid{{grid-template-columns:1.1fr .9fr;gap:4rem;align-items:start}}.about-grid.single{{grid-template-columns:1fr;max-width:780px}}}}
.local{{background:{t.surface};border:1px solid {t.line};border-top:5px solid {accent};border-radius:calc({t.radius} * 2);padding:1.75rem}}
.local p:last-child{{margin:0}}
.area-list{{margin-top:1.75rem}}
.area-head{{font-weight:700;margin-bottom:.6rem}}
.areas{{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:.6rem}}
.areas li{{display:inline-flex;align-items:center;gap:.5rem;border:1px solid {t.line};border-radius:999px;padding:.4rem .95rem;font-weight:600;background:{t.bg}}}
.areas li::before{{content:"";width:.6rem;height:.6rem;border-radius:50% 50% 50% 0;transform:rotate(-45deg);background:{accent}}}
.area{{color:{t.muted}}}
/* questions */
.faq-grid{{display:grid;gap:2rem}}
@media (min-width:900px){{.faq-grid{{grid-template-columns:.8fr 1.2fr;gap:4rem;align-items:start}}}}
.faq-call{{margin-top:1rem;color:{t.muted}}}
.faq details{{background:{t.bg};border:1px solid {t.line};border-radius:{t.radius};padding:1rem 1.2rem;margin-bottom:.75rem}}
.faq summary{{cursor:pointer;font-weight:700;font-size:1.08rem;list-style:none;display:flex;justify-content:space-between;gap:1rem}}
.faq summary::-webkit-details-marker{{display:none}}
.faq summary::after{{content:"+";color:{t.text};font-size:1.4rem;line-height:1;transition:transform .2s ease}}
.faq details[open] summary::after{{transform:rotate(45deg)}}
.faq details p{{color:{t.muted};margin:.75rem 0 0}}
/* contact and footer */
.contact{{background:{dark};color:{t.footer_text};padding:4.5rem 0;border-top:5px solid {accent}}}
.contact h2{{color:#ffffff}}
.contact-grid{{display:grid;gap:2rem}}
@media (min-width:860px){{.contact-grid{{grid-template-columns:1fr 1fr;align-items:center;gap:4rem}}}}
.contact-actions{{display:flex;flex-wrap:wrap;gap:.75rem;margin-bottom:1rem}}
.contact .btn-ghost{{color:{t.footer_text}}}
.contact-line{{margin:.35rem 0}}
.site-footer{{background:{dark};color:{t.footer_text};padding:2rem 0 2.5rem;border-top:1px solid rgba(255,255,255,.12)}}
.footer-row{{display:grid;gap:1rem}}
@media (min-width:760px){{.footer-row{{grid-template-columns:1fr auto;align-items:end}}}}
.site-footer p{{margin:.2rem 0}}
.site-footer .brand-name{{font-size:1.2rem;color:#ffffff}}
.credit{{font-size:.85rem;opacity:.85}}
.call-bar{{position:fixed;left:.75rem;right:.75rem;bottom:.75rem;z-index:6;display:flex;justify-content:center;align-items:center;gap:.55rem;min-height:54px;border-radius:{t.radius};background:{accent};color:{ink};font-weight:700;font-size:1.1rem;text-decoration:none;box-shadow:0 6px 20px rgba(0,0,0,.25)}}
@media (min-width:760px){{.call-bar{{display:none}}}}
/* motion: CSS only, and only for people who have not asked for less */
@keyframes rise{{from{{opacity:0;transform:translateY(22px)}}to{{opacity:1;transform:none}}}}
/* Below the fold things only move: hidden until scrolled to, they were blank in print and full-page captures. */
@keyframes lift{{from{{transform:translateY(22px)}}to{{transform:none}}}}
@keyframes wipe{{from{{opacity:0;transform:translateX(40px)}}to{{opacity:1;transform:none}}}}
@media (prefers-reduced-motion:no-preference){{
.hero-text>*{{animation:rise .7s cubic-bezier(.2,.7,.2,1) both}}
.hero-text>:nth-child(2){{animation-delay:.08s}}
.hero-text>:nth-child(3){{animation-delay:.16s}}
.hero-text>:nth-child(4){{animation-delay:.24s}}
.hero-text>:nth-child(5){{animation-delay:.32s}}
.hero-media{{animation:wipe .9s .1s cubic-bezier(.2,.7,.2,1) both}}
.quote-card{{animation:rise .7s .4s cubic-bezier(.2,.7,.2,1) both}}
@supports (animation-timeline:view()){{
.reveal{{animation:lift linear both;animation-timeline:view();animation-range:entry 0% entry 35%}}
}}
}}
@media (prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}}}
@media print{{
*,*::before,*::after{{animation:none!important}}
.site-header{{position:static}}
.call-bar,.skip{{display:none}}
.service,.step,.faq details{{break-inside:avoid}}
}}
"""


# --- the owner's colours ----------------------------------------------------------------------------

COLOR_NAMES = {
    "red": "#d62828", "crimson": "#b3122e", "maroon": "#7a1f2b", "burgundy": "#800020", "orange": "#f77f00", "amber": "#ffbf00",
    "yellow": "#f6c90e", "gold": "#d4a017", "lime": "#8bc34a", "green": "#2e9e4f", "olive": "#708238", "teal": "#118a8a",
    "turquoise": "#1fb5ad", "cyan": "#17b8d6", "aqua": "#17b8d6", "sky": "#4aa3df", "blue": "#1f6fd1", "navy": "#1b2f5e",
    "royal": "#2952cc", "indigo": "#4b3fb5", "purple": "#7b3fb5", "violet": "#8f5bd6", "lavender": "#a58fd8", "pink": "#e0559a",
    "magenta": "#c2185b", "brown": "#7b4a2a", "tan": "#b08a5a", "beige": "#c8b48a", "copper": "#b5651d", "bronze": "#a97142",
    "silver": "#8a8f98", "grey": "#6b7280", "gray": "#6b7280", "charcoal": "#36454f", "black": "#111111", "white": "#ffffff",
}
_NEUTRAL = {"black", "white", "grey", "gray", "silver", "charcoal"}


def _rgb(hex_colour: str) -> tuple[float, float, float]:
    h = hex_colour.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{round(max(0, min(1, c)) * 255):02x}" for c in rgb)


def accent_from_colors(text: str, theme: Theme) -> str | None:
    """An accent colour from the owner's words ("red and white", "#ffcc00"), made dark or light
    enough to keep its button text readable (contrast ≥ 4.5:1). None when no colour is named.
    A neutral (black, white, grey) is used only when it is the only colour given."""
    import colorsys

    words = (text or "").lower()
    found: list[tuple[int, str, bool]] = [(m.start(), m.group(0), False) for m in re.finditer(r"#[0-9a-f]{6}\b", words)]
    for name, value in COLOR_NAMES.items():
        for m in re.finditer(rf"\b{name}\b", words):
            found.append((m.start(), value, name in _NEUTRAL))
    if not found:
        return None
    found.sort()
    colourful = [f for f in found if not f[2] and len({round(c, 2) for c in _rgb(f[1])}) > 1]
    base = (colourful or found)[0][1]
    ink = on_accent(theme)
    h, lightness, s = colorsys.rgb_to_hls(*_rgb(base))
    step = -0.02 if ink == "#ffffff" else 0.02  # darker under white text, lighter under dark text
    candidate = base
    for _ in range(60):
        candidate = _hex(colorsys.hls_to_rgb(h, max(0.0, min(1.0, lightness)), s))
        if contrast(candidate, ink) >= 4.5:
            return candidate
        lightness += step
    return "#1f2937" if ink == "#ffffff" else "#e5e7eb"

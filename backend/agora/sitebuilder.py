"""Web Studio's page builder: content + theme → one self-contained, accessible index.html.

One layout, the way real local businesses' sites are built (market research, 2026-12-02: the
earlier dark template with glowing equal cards and a "Why choose" icon row read as AI-made):
a top bar with the area, the name as a wordmark, a split hero (the trade and town, the headline,
the phone number as the main button, a photo beside it), a strip of known facts, services as
numbered rows with photos on alternating sides, a note about the work in this area next to
"About us", questions, and a dark contact band with the number large.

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


def json_ld(facts: dict[str, Any], schema_type: str, content: dict[str, Any]) -> str:
    """LocalBusiness structured data with only what is known about the business."""
    data: dict[str, Any] = {"@context": "https://schema.org", "@type": schema_type, "name": facts["name"]}
    if content.get("seo_description"):
        data["description"] = content["seo_description"]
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
    first_town = re.split(r"[/;,]", location)[0].strip() if location else ""

    def alt(i: int, fallback: str) -> str:  # the photo's own description, not just the service name
        return prompts[i] if i < len(prompts) and prompts[i] else fallback

    primary_cta = _e(content.get("cta_primary") or "Get in touch")
    secondary_cta = _e(content.get("cta_secondary") or "Our services")
    if phone:
        header_cta = f'<a class="btn btn-primary btn-small header-call" href="{_e(_tel(phone))}">Call {_e(phone)}</a>'
        hero_actions = (
            f'<a class="btn btn-primary btn-big" href="{_e(_tel(phone))}">Call {_e(phone)}</a>'
            f'<a class="btn btn-ghost" href="#contact">{primary_cta}</a>'
        )
    else:
        header_cta = f'<a class="btn btn-primary btn-small" href="#contact">{primary_cta}</a>'
        hero_actions = f'<a class="btn btn-primary btn-big" href="#contact">{primary_cta}</a><a class="btn btn-ghost" href="#services">{secondary_cta}</a>'

    topbar_left = f"Serving {_e(area)}" if area else _e(content.get("tagline"))
    topbar_right = f'<a class="topbar-phone" href="{_e(_tel(phone))}">{_e(phone)}</a>' if phone else ""
    kicker = " · ".join(_e(x) for x in (trade, first_town or area) if x)  # seen live: two towns wrapped on phones

    hero_image = images.get("hero")
    hero_figure = (
        f'<figure class="hero-photo"><img src="{_e(hero_image)}" alt="{_e(alt(0, trade or name))}" width="1600" height="900"></figure>'
        if hero_image
        else ""
    )
    highlights = content.get("highlights") or [s["title"] for s in services][:4]
    strip = "".join(f"<li>{_e(h[:1].upper() + h[1:])}</li>" for h in highlights)  # seen live: "pool repairs"

    rows, more = [], []
    for i, service in enumerate(services, start=1):
        image = images.get(f"service{i}")
        # Seen live: two short sentences beside a large photo looked unfinished; each row ends with a way to ask.
        ask = f'<a class="service-link" href="{_e(_tel(phone)) if phone else "#contact"}">Ask about {_e(service["title"][:1].lower() + service["title"][1:])}</a>'
        text = f'<span class="num">{i:02d}</span><h3>{_e(service["title"])}</h3><p>{_e(service["description"])}</p>{ask}'
        if image:
            figure = f'<img src="{_e(image)}" alt="{_e(alt(i, service["title"]))}" loading="lazy" width="800" height="600">'
            rows.append(f'<article class="service">{figure}<div class="service-text">{text}</div></article>')
        else:  # seen live: a lone photo-less row after the photo rows looked unfinished
            more.append(f'<article class="service-more">{text}</article>')
    services_html = f'<div class="services">{"".join(rows)}</div>' + (f'<div class="services-more">{"".join(more)}</div>' if more else "")

    local_note = content.get("local_note") or ""
    local_block = (
        f'<div class="local"><h2 id="local-title">{_e(f"Working in {first_town}" if first_town else "How we work")}</h2>'
        f'<p>{_e(local_note)}</p>'
        + (f'<p class="area"><strong>Area served:</strong> {_e(area)}</p>' if area else "")
        + "</div>"
        if local_note
        else ""
    )
    about_area = "" if local_note or not area else f'<p class="area"><strong>Area served:</strong> {_e(area)}</p>'

    faqs = "".join(f'<details><summary>{_e(f["question"])}</summary><p>{_e(f["answer"])}</p></details>' for f in content["faqs"])

    contact_rows = []
    if phone:
        contact_rows.append(f'<a class="btn btn-primary btn-big" href="{_e(_tel(phone))}">Call {_e(phone)}</a>')
    if email:
        kind = "btn-ghost" if phone else "btn-primary btn-big"  # the phone leads when there is one
        contact_rows.append(f'<a class="btn {kind}" href="mailto:{_e(email)}">Email {_e(email)}</a>')
    contact_lines = []
    if not email:
        contact_lines.append(f'<p class="contact-line">Email: {_placeholder(EMAIL_PLACEHOLDER)}</p>')
    if not phone:
        contact_lines.append(f'<p class="contact-line">Phone: {_placeholder(PHONE_PLACEHOLDER)}</p>')
    where = _e(location) if location else _placeholder(ADDRESS_PLACEHOLDER)

    call_bar = f'<a class="call-bar" href="{_e(_tel(phone))}" aria-label="Call {_e(name)}">Call {_e(phone)}</a>' if phone else ""
    credit_line = f'<p class="credit">{_e(credit)}</p>' if credit else ""
    footer_contact = " · ".join(x for x in (_e(phone), _e(email), _e(location)) if x)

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
<meta property="og:image" content="images/hero.jpg">
<meta name="theme-color" content="{theme.footer_bg}">
<link rel="icon" href="{favicon(name, accent, ink)}">
<script type="application/ld+json">
{json_ld(facts, schema_type, content)}
</script>
<style>{css}</style>
</head>
<body class="theme-{theme.key}">
<a class="skip" href="#main">Skip to content</a>
<div class="topbar"><div class="wrap topbar-row"><span>{topbar_left}</span>{topbar_right}</div></div>
<header class="site-header">
  <div class="wrap header-row">
    <a class="brand" href="#top"><span class="brand-name">{_e(name)}</span>{f'<span class="brand-trade">{_e(trade)}</span>' if trade else ''}</a>
    <nav aria-label="Main">
      <a href="#services">Services</a><a href="#about">About</a><a href="#faq">Questions</a><a href="#contact">Contact</a>
    </nav>
    {header_cta}
  </div>
</header>
<main id="main">
  <section class="hero{'' if hero_figure else ' no-photo'}" id="top">
    <div class="wrap hero-grid">
      <div class="hero-text">
        {f'<p class="kicker">{kicker}</p>' if kicker else ''}
        <h1{' class="long"' if len(content["hero_headline"]) > 36 else ''}>{_e(content["hero_headline"])}</h1>
        <p class="lede">{_e(content["hero_subheadline"])}</p>
        <div class="actions">{hero_actions}</div>
      </div>
      {hero_figure}
    </div>
  </section>
  <section class="strip" aria-label="At a glance"><ul class="wrap">{strip}</ul></section>

  <section class="section" id="services" aria-labelledby="services-title">
    <div class="wrap">
      <h2 id="services-title">What we do</h2>
      {services_html}
    </div>
  </section>

  <section class="section tinted" id="about" aria-labelledby="about-title">
    <div class="wrap about-grid{' single' if not local_block else ''}">
      {local_block}
      <div class="about">
        <h2 id="about-title">About us</h2>
        <p>{_e(content["about"])}</p>
        {about_area}
      </div>
    </div>
  </section>

  <section class="section faq" id="faq" aria-labelledby="faq-title">
    <div class="wrap narrow">
      <h2 id="faq-title">Common questions</h2>
      {faqs}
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


def _css(t: Theme, accent: str, ink: str) -> str:
    head_case = "uppercase" if t.upper_heads else "none"
    head_stretch = "condensed" if t.font_head == CONDENSED else "normal"
    head_weight = "600" if t.font_head == SERIF else "700"
    head_spacing = ".01em" if t.upper_heads else "-.01em"
    head_leading = "1.02" if t.upper_heads else "1.12"
    # On the dark bands a bright accent reads as text; a deep one does not, so links there stay light.
    band_link = accent if t.bright_accents else t.footer_text
    return f"""
*,*::before,*::after{{box-sizing:border-box}}
html{{scroll-behavior:smooth;-webkit-text-size-adjust:100%}}
body{{margin:0;background:{t.bg};color:{t.text};font:400 1.0625rem/1.6 {t.font_body};padding-bottom:4.75rem}}
@media (min-width:760px){{body{{padding-bottom:0}}}}
img{{max-width:100%;display:block}}
a{{color:inherit}}
h1,h2,h3,.brand-name{{font-family:{t.font_head};font-stretch:{head_stretch};font-weight:{head_weight};text-transform:{head_case};letter-spacing:{head_spacing};line-height:{head_leading};margin:0 0 .5em}}
h1{{font-size:clamp(2.4rem,5.6vw,4.4rem)}}
h2{{font-size:clamp(1.8rem,3.6vw,2.7rem)}}
h3{{font-size:clamp(1.3rem,2vw,1.6rem)}}
p{{margin:0 0 1em}}
.wrap{{width:min(1160px,100% - 2.5rem);margin-inline:auto}}
.narrow{{width:min(780px,100% - 2.5rem)}}
.skip{{position:absolute;left:-999px;top:0;background:{accent};color:{ink};padding:.5rem 1rem;z-index:10}}
.skip:focus{{left:1rem}}
:focus-visible{{outline:3px solid {accent};outline-offset:3px}}
.btn{{display:inline-flex;align-items:center;justify-content:center;min-height:48px;padding:.7rem 1.3rem;border-radius:{t.radius};font-weight:700;text-decoration:none;border:2px solid transparent;white-space:nowrap}}
.btn-primary{{background:{accent};color:{ink}}}
.btn-primary:hover{{filter:brightness(.94)}}
.btn-ghost{{border-color:currentColor}}
.btn-big{{font-size:1.15rem;min-height:56px;padding:.8rem 1.6rem}}
.btn-small{{min-height:42px;padding:.45rem 1rem;font-size:.95rem}}
.placeholder{{background:#fff3c4;color:#5c4400;padding:.05rem .35rem;border-radius:4px;font-weight:600}}
.topbar{{background:{t.footer_bg};color:{t.footer_text};font-size:.9rem}}
.topbar-row{{display:flex;justify-content:space-between;gap:1rem;padding:.45rem 0}}
.topbar-phone{{color:{band_link};font-weight:700;text-decoration:none;display:none}}
@media (min-width:760px){{.topbar-phone{{display:inline}}}}
.site-header{{position:sticky;top:0;z-index:5;background:{t.bg};border-bottom:1px solid {t.line}}}
.header-row{{display:flex;align-items:center;gap:1.5rem;min-height:68px}}
.brand{{display:flex;flex-direction:column;text-decoration:none;line-height:1.1}}
.brand .brand-name{{font-size:1.35rem;margin:0}}
.brand-trade{{font-size:.8rem;color:{t.muted};letter-spacing:.04em}}
nav{{display:none;gap:1.5rem;margin-left:auto}}
nav a{{text-decoration:none;color:{t.muted};font-weight:600}}
nav a:hover{{color:{t.text}}}
@media (min-width:860px){{nav{{display:flex}}}}
@media (max-width:759px){{.header-call{{display:none}}}}
.header-row .btn{{margin-left:auto}}
@media (min-width:860px){{.header-row .btn{{margin-left:0}}}}
.hero{{background:{t.surface};border-bottom:1px solid {t.line}}}
.hero-grid{{display:grid;gap:2rem;padding:3rem 0}}
@media (min-width:900px){{.hero-grid{{grid-template-columns:1.1fr .9fr;align-items:center;gap:3.5rem;padding:4.5rem 0}}.hero.no-photo .hero-grid{{grid-template-columns:1fr}}}}
.kicker{{display:flex;align-items:center;gap:.75rem;font-weight:700;color:{t.muted};font-size:.95rem;letter-spacing:.06em;text-transform:uppercase}}
.kicker::before{{content:"";width:2.5rem;height:4px;background:{accent};flex:none}}
.hero h1{{max-width:15ch}}
.hero h1.long{{font-size:clamp(2.1rem,4.2vw,3.3rem);max-width:18ch}}
.lede{{font-size:1.2rem;max-width:44ch;color:{t.muted}}}
.actions{{display:flex;flex-wrap:wrap;gap:.75rem;margin-top:1.75rem}}
.hero-photo{{margin:0}}
.hero-photo img{{width:100%;height:auto;aspect-ratio:4/3;object-fit:cover;border-radius:{t.radius}}}
.strip{{background:{accent};color:{ink}}}
.strip ul{{list-style:none;margin:0 auto;padding:1rem 0;display:flex;flex-wrap:wrap;gap:.5rem 2rem;font-weight:700}}
.strip li{{display:flex;align-items:center;gap:.6rem}}
.strip li::before{{content:"";width:.5rem;height:.5rem;background:currentColor;flex:none}}
.section{{padding:4.5rem 0}}
.tinted{{background:{t.surface};border-block:1px solid {t.line}}}
.services{{display:grid;gap:3rem;margin-top:2.25rem}}
.service{{display:grid;gap:1.25rem;align-items:center}}
.service img{{width:100%;height:auto;aspect-ratio:3/2;object-fit:cover;border-radius:{t.radius}}}
@media (min-width:760px){{.service{{grid-template-columns:5fr 6fr;gap:3rem}}.service:nth-child(even){{grid-template-columns:6fr 5fr}}.service:nth-child(even) img{{order:2}}}}
.num{{display:inline-block;font-weight:700;color:{t.muted};border-bottom:4px solid {accent};margin-bottom:.75rem;padding-bottom:.1rem}}
.service p,.service-more p{{color:{t.muted};max-width:52ch;margin:0}}
.service-link{{display:inline-block;margin-top:1rem;font-weight:700;text-decoration:none;border-bottom:3px solid {accent};padding-bottom:.1rem}}
.service-link::after{{content:" →"}}
.services-more{{display:grid;gap:2rem;margin-top:3rem;padding-top:2.5rem;border-top:1px solid {t.line}}}
@media (min-width:760px){{.services-more{{grid-template-columns:repeat(auto-fit,minmax(16rem,1fr))}}}}
.about-grid{{display:grid;gap:2.5rem}}
@media (min-width:860px){{.about-grid{{grid-template-columns:1fr 1fr;gap:4rem}}.about-grid.single{{grid-template-columns:1fr;max-width:780px}}}}
.area{{color:{t.muted}}}
.faq details{{border-bottom:1px solid {t.line};padding:1.1rem 0}}
.faq summary{{cursor:pointer;font-weight:700;font-size:1.1rem}}
.faq details p{{color:{t.muted};margin:.75rem 0 0}}
.contact{{background:{t.footer_bg};color:{t.footer_text};padding:4.5rem 0}}
.contact h2{{color:#ffffff}}
.contact-grid{{display:grid;gap:2rem}}
@media (min-width:860px){{.contact-grid{{grid-template-columns:1fr 1fr;align-items:center;gap:4rem}}}}
.contact-actions{{display:flex;flex-wrap:wrap;gap:.75rem;margin-bottom:1rem}}
.contact .btn-ghost{{color:{t.footer_text}}}
.contact-line{{margin:.35rem 0}}
.site-footer{{background:{t.footer_bg};color:{t.footer_text};padding:2rem 0 2.5rem;border-top:1px solid rgba(255,255,255,.12)}}
.footer-row{{display:grid;gap:1rem}}
@media (min-width:760px){{.footer-row{{grid-template-columns:1fr auto;align-items:end}}}}
.site-footer p{{margin:.2rem 0}}
.site-footer .brand-name{{font-size:1.2rem;color:#ffffff}}
.credit{{font-size:.85rem;opacity:.85}}
.call-bar{{position:fixed;left:.75rem;right:.75rem;bottom:.75rem;z-index:6;display:flex;justify-content:center;align-items:center;min-height:54px;border-radius:{t.radius};background:{accent};color:{ink};font-weight:700;font-size:1.1rem;text-decoration:none;box-shadow:0 6px 20px rgba(0,0,0,.25)}}
@media (min-width:760px){{.call-bar{{display:none}}}}
@media (prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}}}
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

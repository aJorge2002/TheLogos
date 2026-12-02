"""Web Studio's page builder: content + theme → one self-contained, accessible index.html.

The themes encode the layout patterns seen in the design references in the Library (never their
text, images or logos):

- ``editorial`` (light, warm) — big photo hero with two calls to action, service tiles with photos,
  a three-value band, a dark footer. For food, hospitality, retail and beauty.
- ``premium`` (bold, dark) — dark background, image cards with a soft glow, a four-icon feature
  row. For trades and technical services.
- ``minimal`` (clean) — white space, soft gradients, centred blocks. For professional and health
  services.

Every theme uses the clean, centred contact block. Pages make no external requests: CSS is
inline, fonts are system stacks, images are local files, the favicon is a data URI.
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
    dark: bool
    font_head: str
    font_body: str
    radius: str


SANS = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
SERIF = 'Georgia, "Iowan Old Style", "Palatino Linotype", "Book Antiqua", serif'

THEMES = {
    "editorial": Theme("editorial", "Light editorial", "#faf8f4", "#ffffff", "#1c1a17", "#57514a", "#e7e1d6", "#1c1a17", "#ece6dc", False, SERIF, SANS, "14px"),
    "premium": Theme("premium", "Bold dark premium", "#0d0f14", "#161a22", "#f3f4f6", "#aeb3bf", "#262b36", "#07080b", "#d9dce3", True, SANS, SANS, "18px"),
    "minimal": Theme("minimal", "Clean minimal", "#ffffff", "#f6f8fb", "#111827", "#4b5563", "#e5e7eb", "#111827", "#e5e7eb", False, SANS, SANS, "12px"),
}

# Accent colours. On light themes buttons are accent with white text; on the dark theme, accent
# with near-black text. Every pair keeps a contrast of at least 4.5:1 (tested).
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
            palette = DARK_ACCENTS if theme == "premium" else LIGHT_ACCENTS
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
    return "#0d0f14" if theme.dark else "#ffffff"


# --- rendering -------------------------------------------------------------------------------------


def _e(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _placeholder(text: str) -> str:
    return f'<span class="placeholder">{_e(text)}</span>'


def _tel(phone: str) -> str:
    return "tel:" + re.sub(r"[^\d+]", "", phone)


_ICONS = [  # simple inline SVG paths (24×24, stroke) for the feature row
    '<path d="M12 3l7 4v5c0 4.5-3 8-7 9-4-1-7-4.5-7-9V7l7-4z"/>',  # shield
    '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/>',  # clock
    '<path d="M4 12l5 5L20 6"/>',  # check
    '<path d="M12 21s-7-6.2-7-11a7 7 0 0114 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',  # pin
]


def favicon(name: str, accent: str, dark: bool) -> str:
    letter = html.escape((name.strip()[:1] or "•").upper())
    fg = "#0d0f14" if dark else "#ffffff"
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


def render_site(
    content: dict[str, Any],
    facts: dict[str, Any],
    *,
    theme_key: str,
    accent: str,
    schema_type: str,
    images: dict[str, str],
    credit: str = "",
) -> str:
    """The finished page. ``facts``: name, location, phone, email (empty when unknown).
    ``images``: hero, service1..3 → relative paths (missing ones are skipped)."""
    theme = THEMES[theme_key]
    name = facts["name"]
    phone, email, location = facts.get("phone") or "", facts.get("email") or "", facts.get("location") or ""
    ink = on_accent(theme)
    services = content["services"]
    reasons = content["reasons"]

    primary_cta = _e(content.get("cta_primary") or "Get in touch")
    secondary_cta = _e(content.get("cta_secondary") or "Our services")
    header_cta = (
        f'<a class="btn btn-primary btn-small header-call" href="{_e(_tel(phone))}">Call {_e(phone)}</a>'
        if phone
        else f'<a class="btn btn-primary btn-small" href="#contact">{primary_cta}</a>'
    )

    service_cards = []
    for i, service in enumerate(services, start=1):
        image = images.get(f"service{i}")
        figure = (
            f'<img src="{_e(image)}" alt="{_e(service.get("image_alt") or service["title"])}" loading="lazy" width="800" height="600">'
            if image
            else f'<div class="icon" aria-hidden="true"><svg viewBox="0 0 24 24">{_ICONS[(i - 1) % len(_ICONS)]}</svg></div>'
        )
        service_cards.append(
            f'<article class="card">{figure}<div class="card-body"><h3>{_e(service["title"])}</h3><p>{_e(service["description"])}</p></div></article>'
        )

    reason_items = "".join(
        f'<li><span class="icon" aria-hidden="true"><svg viewBox="0 0 24 24">{_ICONS[i % len(_ICONS)]}</svg></span>'
        f'<h3>{_e(r["title"])}</h3><p>{_e(r["text"])}</p></li>'
        for i, r in enumerate(reasons)
    )
    faqs = "".join(
        f'<details><summary>{_e(f["question"])}</summary><p>{_e(f["answer"])}</p></details>' for f in content["faqs"]
    )

    contact_rows = []
    if email:
        contact_rows.append(f'<a class="btn btn-primary" href="mailto:{_e(email)}">Email {_e(email)}</a>')
    else:
        contact_rows.append(f'<p class="contact-line">Email: {_placeholder(EMAIL_PLACEHOLDER)}</p>')
    if phone:
        kind = "btn-ghost" if email else "btn-primary"  # with no email, calling is the main way in
        contact_rows.append(f'<a class="btn {kind}" href="{_e(_tel(phone))}">Call {_e(phone)}</a>')
    else:
        contact_rows.append(f'<p class="contact-line">Phone: {_placeholder(PHONE_PLACEHOLDER)}</p>')
    where = _e(location) if location else _placeholder(ADDRESS_PLACEHOLDER)

    hero_image = images.get("hero")
    hero_style = f' style="background-image:url(\'{_e(hero_image)}\')"' if hero_image else ""
    area = content.get("area_served") or location
    call_bar = (
        f'<a class="call-bar" href="{_e(_tel(phone))}" aria-label="Call {_e(name)}">Call {_e(phone)}</a>' if phone else ""
    )
    year_line = f"{_e(name)}" + (f" · {_e(location)}" if location else "")
    credit_line = f'<p class="credit">{_e(credit)}</p>' if credit else ""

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
<meta name="theme-color" content="{theme.bg}">
<link rel="icon" href="{favicon(name, accent, theme.dark)}">
<script type="application/ld+json">
{json_ld(facts, schema_type, content)}
</script>
<style>{css}</style>
</head>
<body class="theme-{theme.key}">
<a class="skip" href="#main">Skip to content</a>
<header class="site-header">
  <div class="wrap header-row">
    <a class="brand" href="#top">{_e(name)}</a>
    <nav aria-label="Main">
      <a href="#services">Services</a><a href="#about">About</a><a href="#faq">FAQ</a><a href="#contact">Contact</a>
    </nav>
    {header_cta}
  </div>
</header>
<main id="main">
  <section class="hero" id="top"{hero_style}>
    <div class="hero-shade"></div>
    <div class="wrap hero-inner">
      <p class="eyebrow">{_e(content.get("tagline"))}</p>
      <h1>{_e(content["hero_headline"])}</h1>
      <p class="lede">{_e(content["hero_subheadline"])}</p>
      <div class="actions">
        <a class="btn btn-primary" href="#contact">{primary_cta}</a>
        <a class="btn btn-light" href="#services">{secondary_cta}</a>
      </div>
    </div>
  </section>

  <section class="section" id="services" aria-labelledby="services-title">
    <div class="wrap">
      <p class="eyebrow">What we do</p>
      <h2 id="services-title">Services</h2>
      <div class="cards">{''.join(service_cards)}</div>
    </div>
  </section>

  <section class="band" aria-labelledby="why-title">
    <div class="wrap">
      <h2 id="why-title">Why choose {_e(name)}</h2>
      <ul class="values">{reason_items}</ul>
    </div>
  </section>

  <section class="section" id="about" aria-labelledby="about-title">
    <div class="wrap about">
      <div>
        <p class="eyebrow">About</p>
        <h2 id="about-title">About {_e(name)}</h2>
      </div>
      <div>
        <p>{_e(content["about"])}</p>
        {f'<p class="area"><strong>Area served:</strong> {_e(area)}</p>' if area else ''}
      </div>
    </div>
  </section>

  <section class="section faq" id="faq" aria-labelledby="faq-title">
    <div class="wrap narrow">
      <h2 id="faq-title">Questions</h2>
      {faqs}
    </div>
  </section>

  <section class="contact" id="contact" aria-labelledby="contact-title">
    <div class="wrap narrow contact-card">
      <h2 id="contact-title">{_e(content.get("contact_headline") or "Get in touch")}</h2>
      <p>{_e(content.get("contact_text") or f"Tell {name} what you need and they will get back to you.")}</p>
      <div class="contact-actions">{''.join(contact_rows)}</div>
      <p class="contact-line">Where: {where}</p>
    </div>
  </section>
</main>
<footer class="site-footer">
  <div class="wrap footer-row">
    <div><p class="brand">{_e(name)}</p><p>{_e(content.get("tagline"))}</p></div>
    <div><p>{year_line}</p>{credit_line}</div>
  </div>
</footer>
{call_bar}
</body>
</html>
"""


def _css(t: Theme, accent: str, ink: str) -> str:
    glow = f"0 0 0 1px {t.line}, 0 18px 50px -20px {accent}66" if t.dark else "0 1px 2px rgba(0,0,0,.06), 0 12px 30px -18px rgba(0,0,0,.25)"
    band_bg = t.surface if t.dark else ("#f1ece3" if t.key == "editorial" else "#f3f6fb")
    contact_bg = (
        f"radial-gradient(1200px 500px at 50% -10%, {accent}33, transparent 70%), {t.bg}"
        if t.dark
        else f"linear-gradient(180deg, {t.bg} 0%, {'#f3eee6' if t.key == 'editorial' else '#eef2f8'} 100%)"
    )
    head_weight = "600" if t.font_head == SERIF else "750"
    return f"""
*,*::before,*::after{{box-sizing:border-box}}
html{{scroll-behavior:smooth;-webkit-text-size-adjust:100%}}
body{{margin:0;background:{t.bg};color:{t.text};font:400 1rem/1.6 {t.font_body};padding-bottom:4.5rem}}
@media (min-width:760px){{body{{padding-bottom:0}}}}
img{{max-width:100%;display:block}}
a{{color:inherit}}
h1,h2,h3{{font-family:{t.font_head};font-weight:{head_weight};line-height:1.15;margin:0 0 .5em;letter-spacing:-.01em}}
h1{{font-size:clamp(2.2rem,6vw,4rem)}}
h2{{font-size:clamp(1.7rem,4vw,2.6rem)}}
h3{{font-size:1.2rem}}
p{{margin:0 0 1em}}
.wrap{{width:min(1160px,100% - 2.5rem);margin-inline:auto}}
.narrow{{width:min(760px,100% - 2.5rem)}}
.skip{{position:absolute;left:-999px;top:0;background:{accent};color:{ink};padding:.5rem 1rem;z-index:10}}
.skip:focus{{left:1rem}}
:focus-visible{{outline:3px solid {accent};outline-offset:3px}}
.eyebrow{{text-transform:uppercase;letter-spacing:.14em;font-size:.78rem;font-weight:600;color:{t.muted};margin-bottom:.6rem}}
.btn{{display:inline-flex;align-items:center;justify-content:center;min-height:48px;padding:.75rem 1.4rem;border-radius:999px;font-weight:600;text-decoration:none;border:2px solid transparent;transition:transform .15s ease}}
.btn:hover{{transform:translateY(-1px)}}
.btn-primary{{background:{accent};color:{ink}}}
.btn-light{{background:#ffffff;color:#111111}}
.btn-ghost{{border-color:{t.text};color:{t.text}}}
.btn-small{{min-height:40px;padding:.45rem 1rem;font-size:.92rem}}
.placeholder{{background:#fff3c4;color:#5c4400;padding:.05rem .35rem;border-radius:4px;font-weight:600}}
.site-header{{position:sticky;top:0;z-index:5;background:{t.bg}f2;backdrop-filter:blur(8px);border-bottom:1px solid {t.line}}}
.header-row{{display:flex;align-items:center;gap:1rem;min-height:64px}}
.brand{{font-family:{t.font_head};font-weight:700;font-size:1.15rem;text-decoration:none;margin:0}}
nav{{display:none;gap:1.4rem;margin-left:auto}}
nav a{{text-decoration:none;color:{t.muted};font-size:.95rem}}
nav a:hover{{color:{t.text}}}
.header-row .btn{{margin-left:auto}}
@media (min-width:760px){{nav{{display:flex}}.header-row .btn{{margin-left:0}}}}
@media (max-width:759px){{.header-call{{display:none}}}}
.hero{{position:relative;min-height:min(88vh,760px);display:flex;align-items:flex-end;background:#222 center/cover no-repeat;color:#ffffff}}
.hero-shade{{position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.25) 0%,rgba(0,0,0,.55) 45%,rgba(0,0,0,.82) 100%)}}
.hero-inner{{position:relative;padding:6rem 0 3.5rem}}
.hero .eyebrow{{color:#f1f1f1}}
.hero h1{{max-width:16ch;color:#ffffff}}
.lede{{font-size:1.15rem;max-width:46ch;color:#f4f4f4}}
.actions{{display:flex;flex-wrap:wrap;gap:.75rem;margin-top:1.5rem}}
.section{{padding:4.5rem 0}}
.cards{{display:grid;gap:1.25rem;grid-template-columns:1fr;margin-top:2rem}}
@media (min-width:640px){{.cards{{grid-template-columns:repeat(2,1fr)}}}}
@media (min-width:1000px){{.cards{{grid-template-columns:repeat({'3' if t.key != 'premium' else '3'},1fr)}}}}
.card{{background:{t.surface};border-radius:{t.radius};overflow:hidden;box-shadow:{glow};border:1px solid {t.line}}}
.card img{{width:100%;height:auto;aspect-ratio:4/3;object-fit:cover}}
.card-body{{padding:1.25rem 1.35rem 1.4rem}}
.card p{{color:{t.muted};margin:0}}
.card .icon{{margin:1.35rem 1.35rem 0}}
.icon{{display:inline-grid;place-items:center;width:48px;height:48px;border-radius:12px;background:{accent}1f;color:{t.text}}}
.icon svg{{width:26px;height:26px;fill:none;stroke:{accent if t.dark else t.text};stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}}
.band{{background:{band_bg};padding:4rem 0;border-block:1px solid {t.line}}}
.values{{list-style:none;padding:0;margin:2rem 0 0;display:grid;gap:1.75rem;grid-template-columns:1fr}}
@media (min-width:760px){{.values{{grid-template-columns:repeat(3,1fr)}}}}
.values h3{{margin-top:.8rem}}
.values p{{color:{t.muted};margin:0}}
.about{{display:grid;gap:1.5rem}}
@media (min-width:860px){{.about{{grid-template-columns:1fr 1.4fr;gap:4rem}}}}
.about p{{font-size:1.08rem}}
.area{{color:{t.muted}}}
.faq details{{border-bottom:1px solid {t.line};padding:1rem 0}}
.faq summary{{cursor:pointer;font-weight:600;font-size:1.05rem;list-style-position:outside}}
.faq details p{{color:{t.muted};margin:.75rem 0 0}}
.contact{{background:{contact_bg};padding:5rem 0}}
.contact-card{{text-align:center;background:{t.surface};border:1px solid {t.line};border-radius:24px;padding:2.5rem 1.5rem;box-shadow:{glow}}}
.contact-card p{{color:{t.muted}}}
.contact-actions{{display:flex;flex-wrap:wrap;gap:.75rem;justify-content:center;margin:1.5rem 0}}
.contact-line{{margin:.25rem 0}}
.site-footer{{background:{t.footer_bg};color:{t.footer_text};padding:3rem 0}}
.footer-row{{display:grid;gap:1.5rem}}
@media (min-width:760px){{.footer-row{{grid-template-columns:1fr auto;align-items:end}}}}
.site-footer p{{margin:.2rem 0}}
.credit{{font-size:.85rem;opacity:.85}}
.call-bar{{position:fixed;left:1rem;right:1rem;bottom:1rem;z-index:6;display:flex;justify-content:center;align-items:center;min-height:52px;border-radius:999px;background:{accent};color:{ink};font-weight:700;text-decoration:none;box-shadow:0 10px 30px rgba(0,0,0,.3)}}
@media (min-width:760px){{.call-bar{{display:none}}}}
@media (prefers-reduced-motion:reduce){{html{{scroll-behavior:auto}}.btn{{transition:none}}}}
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

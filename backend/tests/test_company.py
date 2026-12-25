"""Agora as a company: work orders, handoffs, Web Studio, Outreach, the Floor."""

import json
import sys
import re
import time

import anyio
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.agora import outreach
from backend.agora.company import DepartmentError, extract_json
from backend.agora.orders import load_profile, save_profile
from backend.agora.sitebuilder import DARK_ACCENTS, LIGHT_ACCENTS, THEMES, choose_theme, contrast, on_accent, render_site
from backend.agora.webstudio import invented_facts, make_copy_validator, site_folder, slugify, validate_copy
from backend.app import create_app
from backend.config import AppConfig
from backend.mnemosyne.store import SCHEMA_VERSION, Mnemosyne
from backend.nous import ProviderRegistry, StreamEvent
from backend.poiesis.engine import GeneratedImage
from backend.praxis.tools import ToolContext
from backend.tests.conftest import FakeProvider

COPY = {
    "business_name": "Crumb & Co Bakery",
    "tagline": "Fresh bread, baked every morning",
    "hero_headline": "Bread worth getting up for",
    "hero_subheadline": "Loaves, pastries and cakes made by hand in small batches.",
    "hero_image_prompt": "a bakery counter with fresh loaves in morning light",
    "services": [
        {"title": "Daily bread", "description": "Sourdough and tin loaves baked each morning in the stone oven. Come early for the best choice, as the seeded rye goes first.",
         "image_prompt": "sourdough loaves cooling on a wooden rack"},
        {"title": "Pastries", "description": "Buttery croissants, cinnamon buns and almond twists, laminated by hand the night before. A small treat with your coffee.",
         "image_prompt": "golden croissants on a baking tray, close up"},
        {"title": "Celebration cakes", "description": "Sponge and fruit cakes made to order for birthdays and gatherings. Tell us the size, the flavour and the date you have in mind.",
         "image_prompt": "a simple decorated celebration cake on a stand"},
    ],
    "highlights": ["Baked by hand", "Small batches", "Cakes to order"],
    "local_note": "Bread goes stale fast, so we bake little and often. Whatever is on the shelf came out of the oven that morning.",
    "about": "Crumb & Co is a neighbourhood bakery. We bake sourdough, tin loaves, croissants and celebration cakes by hand, a little at a time so the shelves stay fresh through the day. Drop in, see what came out of the oven this morning, and say hello.",
    "area_served": "",
    "faqs": [
        {"question": "Can I order a cake?", "answer": "Yes — get in touch with what you need."},
        {"question": "Do you have gluten-free options?", "answer": "Ask us about what is available."},
        {"question": "Can I reserve a loaf?", "answer": "Get in touch and we will see what we can do."},
    ],
    "cta_primary": "Get in touch",
    "cta_secondary": "See what we bake",
    "seo_title": "Crumb & Co Bakery — fresh bread and cakes",
    "seo_description": "A neighbourhood bakery baking bread, pastries and celebration cakes by hand.",
}
EMAIL = {
    "subject": "A website for Crumb & Co",
    "body": "Hi there,\n\nI couldn't find a website for Crumb & Co, so I built one — the preview is attached. "
    "If you like it, I can put it online for you. Would you like to see it live?\n\nAdrian",
}


class SmartProvider(FakeProvider):
    """Answers each department's prompt by what it asks, whatever order the departments run in."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.copy = dict(COPY)
        self.email = dict(EMAIL)
        self.prompts = []
        self.bad_first = set()  # prompt kinds answered wrongly once (to test the repair retry)

    def answer(self, prompt):
        if "That answer was not usable" in prompt:
            kind = self.last_kind
        elif "What kind of business" in prompt or "Qualify this local business" in prompt:
            kind = "understand"
        elif "You write the copy" in prompt:
            kind = "copy"
        elif "Outreach" in prompt:
            kind = "email"
        else:
            kind = "other"
        self.last_kind = kind
        found = re.search(r"(?:Name|Business): ([^\n(]+)", prompt)
        if found:  # a repair prompt repeats nothing: keep the name from the prompt before it
            self.name = found.group(1).strip()
        name = getattr(self, "name", "")
        if kind in self.bad_first:
            self.bad_first.discard(kind)
            return "Sure! Here it is: not json"
        if kind == "understand":
            return json.dumps({"category": "bakery", "certain": True, "reason": "The name says bakery."})
        if kind == "copy":
            return "```json\n" + json.dumps({**self.copy, "business_name": name}) + "\n```"
        if kind == "email":
            return json.dumps({**self.email, "subject": f"A website for {name}"[:60], "body": self.email["body"].replace("Crumb & Co", name)})
        return "ok"

    async def stream_chat(self, model, messages, options, tools=None):
        prompt = messages[-1].content
        self.prompts.append(prompt)
        self.calls.append({"model": model, "messages": messages, "options": options, "tools": tools})
        await anyio.sleep(0)
        yield StreamEvent("content", self.answer(prompt))
        yield StreamEvent("done", stats={})


class FakeEngine:
    installed = True

    def __init__(self, delay=0.0, fail_at=None, fail_times=2):
        self.requests = []
        self.delay = delay
        self.fail_at = fail_at
        self.fail_times = fail_times  # in a row (Web Studio retries a photo once)
        self.unloads = 0

    def status(self):
        return {"installed": True}

    def unload(self):
        self.unloads += 1

    async def generate(self, request):
        # A retry made while the last failure is still being handled keeps its traceback, and with it the
        # failed run's pipelines: the graphics memory cannot be freed (seen live: the retry always failed too).
        self.retried_inside_except = getattr(self, "retried_inside_except", False) or sys.exc_info()[0] is not None
        if self.fail_at is not None and len(self.requests) == self.fail_at:
            self.fail_times -= 1
            if self.fail_times <= 0:
                self.fail_at = None
            raise RuntimeError("GPU out of memory")
        self.requests.append(request)
        if self.delay:
            await anyio.sleep(self.delay)
        return GeneratedImage(Image.new("RGB", (2000, 1000), (180, 155, 106)), {})


async def fake_previews(folder):
    for name in ("preview.png", "preview-mobile.png"):
        Image.new("RGB", (10, 10)).save(folder / name)
    return {"desktop": "preview.png", "mobile": "preview-mobile.png"}


@pytest.fixture
def provider():
    return SmartProvider()


@pytest.fixture
def config(tmp_path):
    return AppConfig(data_dir=tmp_path / "data", frontend_dist=None, sites_dir=tmp_path / "sites")


@pytest.fixture
def app(config, provider):
    app = create_app(config, ProviderRegistry([provider]))
    app.state.images = FakeEngine()
    app.state.company.take_previews = fake_previews
    return app


@pytest.fixture
def company(app):
    return app.state.company


@pytest.fixture
def client(app):
    """The API without its background workers: these tests run each order themselves, and a worker
    picking up the same order at the same moment made them fail now and then."""
    return TestClient(app, base_url="http://127.0.0.1")


def run(company, order_id):
    return anyio.run(company.run_order, order_id)


def profile_filled(store):
    save_profile(store, {"owner_name": "Adrian", "agency_name": "PB Automations", "postal_address": "1 High St, Leeds", "reply_email": "hi@example.com"})


# --- schema and records ----------------------------------------------------------------------------


def test_fresh_database_has_the_company_tables(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    assert store.stats()["schema_version"] == SCHEMA_VERSION >= 8
    with store._connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"work_orders", "sites", "outreach_drafts"} <= tables


def test_orders_validate_department_and_kind(company):
    with pytest.raises(ValueError):
        company.orders.create("marketing", "build_site")
    with pytest.raises(ValueError):
        company.orders.create("web_studio", "draft_email")
    order = company.orders.create("web_studio", "build_site", input={"x": 1})
    assert (order["status"], order["input"], order["department_label"]) == ("queued", {"x": 1}, "Web Studio")


def test_the_same_work_is_not_queued_twice(company):
    first = company.build("Crumb & Co Bakery")
    again = company.build("crumb & co bakery")
    assert first["id"] == again["id"]
    assert company.prospects.count() == 1


def test_profile_defaults_and_validation(app):
    store = app.state.store
    profile = load_profile(store)
    assert profile["follow_up_days"] == 7 and all(profile["auto_handoff"].values())
    save_profile(store, {"agency_name": "PB", "auto_handoff": {"web_studio": False}, "models": {"outreach": "gpt-oss:20b"}})
    profile = load_profile(store)
    assert (profile["agency_name"], profile["auto_handoff"]["web_studio"], profile["models"]["outreach"]) == ("PB", False, "gpt-oss:20b")
    with pytest.raises(ValueError):
        save_profile(store, {"follow_up_days": 0})


# --- the page builder -------------------------------------------------------------------------------


def test_themes_keep_text_readable():
    for theme in THEMES.values():
        assert contrast(theme.text, theme.bg) >= 4.5, theme.key
        assert contrast(theme.muted, theme.bg) >= 4.5, theme.key
        assert contrast(theme.muted, theme.surface) >= 4.5, theme.key
        assert contrast(theme.footer_text, theme.footer_bg) >= 4.5, theme.key
        accents = DARK_ACCENTS if theme.bright_accents else LIGHT_ACCENTS
        for name, accent in accents.items():
            assert contrast(accent, on_accent(theme)) >= 4.5, (theme.key, name)


def test_theme_is_chosen_by_trade():
    assert choose_theme("bakery")[0] == "editorial"
    assert choose_theme("", "Northside HVAC")[0] == "premium"
    assert choose_theme("electrician", "Bright Spark Electrical")[2] == "Electrician"
    assert choose_theme("accountant")[0] == "minimal"
    assert choose_theme("", "Zebra Things")[0] == "editorial"
    # Seen live: these fell through to a random accent and a generic schema type.
    assert choose_theme("Tree service", "Taku's Palm Tree Service")[2] == "HomeAndConstructionBusiness"
    assert choose_theme("Pool service", "Aqua-Tec Pools")[2] == "HomeAndConstructionBusiness"
    assert choose_theme("", "Street Food Kitchen")[2] == "Restaurant"  # "street" is not "tree"
    assert choose_theme("dentist", "Palm Beach Dental")[2] == "Dentist"


def page(**facts):
    facts = {"name": "Crumb & Co Bakery", "location": "", "phone": "", "email": "", **facts}
    return render_site(validate_copy(COPY), facts, theme_key="editorial", accent="#9a3412", schema_type="Bakery",
                       images={"hero": "images/hero.jpg", "service1": "images/service1.jpg"}, credit="Site by PB")


def test_page_makes_no_external_requests_and_marks_unknowns():
    html = page()
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", html)
    assert "url(http" not in html and "@import" not in html
    assert "[Add phone number]" in html and "[Add email address]" in html
    assert "tel:" not in html and "mailto:" not in html  # no click-to-call or email without known details
    data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))
    assert data["@type"] == "Bakery" and "telephone" not in data and "address" not in data
    assert '<meta name="viewport"' in html and 'alt="sourdough loaves cooling on a wooden rack"' in html and 'lang="en"' in html
    # Seen live: the page read as AI-made. No icon trio, no "Why choose"; the known facts and a local note instead.
    assert "Why choose" not in html and "Cakes to order" in html and "we bake little and often" in html
    assert "Site by PB" in html and "&amp;" in html  # escaped


def test_services_without_a_photo_sit_together_and_highlights_start_capitalised():
    content = validate_copy({**COPY, "highlights": ["pool repairs", "tile & coping"]})
    html = render_site(content, {"name": "Crumb & Co Bakery", "location": "", "phone": "", "email": ""},
                       theme_key="editorial", accent="#9a3412", schema_type="Bakery",
                       images={"hero": "images/hero.jpg", "service1": "images/service1.jpg"})
    # Seen live: a lone photo-less row after the photo rows looked unfinished.
    assert 'class="services-more"' in html and "no-photo" not in html.split('class="services-more"')[0].split('class="services"')[1]
    assert "<li>Pool repairs</li>" in html and "<li>Tile &amp; coping</li>" in html


def test_the_copywriter_never_sees_our_research_notes():
    # Seen live: "High-value electrical projects" in the facts, and the model repeated it four times running.
    from backend.agora.webstudio import copy_prompt, customer_facts

    facts = ("fan installation, lighting fixture installation. High-value electrical projects; 2026 listing refresh. "
             "Name-and-town search found directory pages and unrelated namesakes' websites.")
    assert customer_facts(facts) == ["fan installation, lighting fixture installation"]
    assert customer_facts("Roofing. High-ticket trade, email and president identified; active license recorded October 9, 2026.") == ["Roofing"]
    assert customer_facts("Pool repair; Repair work and named owners; Higher-value repairs; reviews shown as six months old") == ["Pool repair"]
    prompt = copy_prompt({"name": "Wavelength Electric", "location": "", "facts": facts, "personality": ""}, "Electrician", "Bold trade", [])
    assert "fan installation" in prompt and "High-value" not in prompt and "namesakes" not in prompt
    # The personality line is research too (seen live: "Neighbors recommend its workmanship" became "Neighbors say our
    # work looks good"): only how they describe themselves reaches the copywriter.
    personality = "Describes itself as family-owned and operated. Neighbors recommend its workmanship; posts showcase completed projects."
    prompt = copy_prompt({"name": "Sandoval", "location": "", "facts": "", "personality": personality}, "Roofing", "Bold trade", [])
    assert "family-owned" in prompt and "recommend" not in prompt and "showcase" not in prompt


def test_page_uses_known_contacts():
    html = page(phone="0113 496 0000", email="hello@crumb.example", location="Leeds")
    assert 'href="tel:01134960000"' in html and 'href="mailto:hello@crumb.example"' in html
    assert re.search(r'class="call-bar" href="tel:\d+">', html)  # its name is its text (no aria-label that says something else)
    hero = html[html.index('class="hero"'):html.index('id="services"')]
    assert "Call 0113 496 0000" in hero and "Leeds" in hero  # the number and the town up front
    # On phones the call bar does the header button's job (seen live: the button wrapped onto two lines).
    assert 'class="btn btn-primary btn-small header-call"' in html and ".header-call{display:none}" in html
    data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))
    assert (data["telephone"], data["email"], data["address"]) == ("0113 496 0000", "hello@crumb.example", "Leeds")
    # The phone leads wherever it is known; email is the second choice.
    contact = html[html.index('id="contact"'):]
    assert contact.index("tel:") < contact.index("mailto:") and '<a class="btn btn-ghost" href="mailto:' in contact
    assert '<a class="btn btn-primary btn-big" href="mailto:' in page(email="hello@crumb.example")


def test_copy_validation_refuses_invented_facts():
    assert validate_copy(COPY)["hero_headline"] == "Bread worth getting up for"
    for bad in ("Award-winning bakery since 1998", "Over 20 years of baking", "Rated 5 stars by locals", "Fully licensed and insured", "Call 0113 496 0000"):
        with pytest.raises(ValueError, match="facts nobody gave you"):
            validate_copy({**COPY, "about": bad})
    with pytest.raises(ValueError, match="8 words"):
        validate_copy({**COPY, "hero_headline": "one two three four five six seven eight nine"})
    # The town is one word and "&" none (seen live: refused four times, the town alone being three words).
    roofers = make_copy_validator("", "West Palm Beach")({**COPY, "hero_headline": "Asphalt Shingle & Tile Repair in West Palm Beach",
                                                          "hero_subheadline": "Loaves and cakes baked by hand in West Palm Beach."})
    assert roofers["hero_headline"].endswith("West Palm Beach")
    with pytest.raises(ValueError, match="hero_subheadline"):
        validate_copy({**COPY, "hero_subheadline": "Pool repair and maintenance"})
    assert validate_copy({**COPY, "tagline": "Bread worth getting up for!"})["tagline"] == COPY["hero_subheadline"]
    with pytest.raises(ValueError, match="image prompt"):
        validate_copy({**COPY, "services": [{**s, "image_prompt": "installation"} for s in COPY["services"]]})
    with pytest.raises(ValueError, match="hero_image_prompt"):
        validate_copy({k: v for k, v in COPY.items() if k != "hero_image_prompt"})
    # Each photo is described with its own service, so photos follow the services (seen live: the model
    # wrote the four prompts in another order, and "Roof leak repairs" got a photo of pavers).
    assert validate_copy(COPY)["image_prompts"] == [COPY["hero_image_prompt"], *(s["image_prompt"] for s in COPY["services"])]
    assert "image_prompt" not in validate_copy(COPY)["services"][0]
    missing = {**COPY, "services": [{k: v for k, v in s.items() if k != "image_prompt"} for s in COPY["services"]]}
    assert validate_copy(missing)["image_prompts"][1].startswith("Daily bread: Sourdough and tin loaves")
    # Seen live: invented history and qualifications.
    for bad in ("Built on generations of roofing knowledge.", "Trained electricians with a focus on safety."):
        with pytest.raises(ValueError, match="facts nobody gave you"):
            validate_copy({**COPY, "about": bad})
    # Seen live: copy that would fit any business ("cover the logo" test).
    for stock in ("Tailored solutions for every home.", "Expert care you can count on.", "We handle all your roofing needs.", "Seamless integration with your home.",
                  "Serving the town with trusted care.", "Just real work for real customers.", "Trusted care for your pool's needs."):
        with pytest.raises(ValueError, match="stock phrases"):
            validate_copy({**COPY, "about": stock})
    # With a known town, the top of the page or the local note names it.
    leeds = make_copy_validator("", "Leeds / Headingley")
    with pytest.raises(ValueError, match="town"):
        leeds(COPY)
    assert leeds({**COPY, "hero_subheadline": "Loaves and cakes made by hand in Headingley."})["hero_subheadline"]
    # Seen live: a subheadline that was only the town names, four times after being told. The services lead it instead.
    out = make_copy_validator("", "Palm Beach Gardens / Lake Park")({**COPY, "hero_subheadline": "Palm Beach Gardens and Lake Park"})
    assert out["hero_subheadline"] == "Daily bread, pastries and celebration cakes in Palm Beach Gardens and Lake Park."
    # Seen live: "How long does it take? A few days." Nobody said how long jobs take.
    for slow in ("Most jobs take a few days.", "We finish within 2 weeks.", "Done in three hours."):
        with pytest.raises(ValueError, match="how long"):
            validate_copy({**COPY, "about": slow})
    # Seen live: our research notes on the page. They are refused even when they are in the facts.
    notes = "High-value work, published email and named president; listing updated October 22. No independent website."
    for leak in ("Electrical services for high-value projects.", "Reach us through our published email.", "Our updated listing shows our commitment."):
        with pytest.raises(ValueError, match="research notes"):
            validate_copy({**COPY, "about": leak}, notes)
    # Seen live on Wavelength: commercial work nobody mentioned, and a filler sign-off.
    for claim in ("We wire homes and businesses.", "Electrical work for residential and commercial properties."):
        with pytest.raises(ValueError, match="who they work for"):
            validate_copy({**COPY, "about": claim})
    assert validate_copy({**COPY, "about": "We wire commercial kitchens and shop fit-outs as well as homes. Lighting, outlets and fans are "
                                            "fitted and tested before we leave the job, and old wiring behind them is checked while the cover is off, so nothing is left half done."}, "Commercial and residential electrical")
    for filler in ("Let us help with your electrical projects.", "We're here to help.", "Happy to help with your bathroom."):
        with pytest.raises(ValueError, match="stock phrases"):
            validate_copy({**COPY, "about": filler})
    # Seen live on Sandoval: what we read about them online, told to the customer as if it were the business talking.
    voice = "Neighbors recommend its workmanship; posts showcase completed projects."
    for leak in ("Neighbors say our work looks good.", "Photos show real projects in Lake Park.", "Our posts showcase finished jobs.",
                 "Customers recommend us to friends.", "Recommended by neighbours across town."):
        with pytest.raises(ValueError, match="research notes"):
            validate_copy({**COPY, "about": leak}, voice)
    with pytest.raises(ValueError, match="services"):
        validate_copy({**COPY, "services": COPY["services"][:2]})
    assert invented_facts("Fresh bread every morning") == []
    assert invented_facts("Emergency repairs") and not invented_facts("Emergency repairs", "Repair services; Open 24 hours.")
    assert invented_facts("Delivering reliable heating and cooling") == []  # ordinary wording, not a claim
    assert invented_facts("Cakes delivered to your door") and invented_facts("Do you offer delivery?")
    assert invented_facts("Free delivery on all orders") and not invented_facts("Every step, from design to delivery")


def test_copy_refuses_promises_filler_and_thin_text():
    # Seen live on the rebuilt sites (2026-12-03): speed and result promises nobody made.
    for promise in ("We fix leaks quickly.", "Fix your roof fast.", "We'll schedule a visit right away.", "Quick fixes for daily use.",
                    "Leak-free roofs and sturdy pavers.", "Long-lasting results with no mess.", "Takes a while but lasts years.",
                    "Tune air conditioners to avoid summer power outages.", "Regular checks for no surprises.",
                    # Seen live on Aqua-Tec's rebuild (the second echoes our own rules back):
                    "We work on residential pools only.", "No guarantees on crack repairs."):
        with pytest.raises(ValueError, match="facts nobody gave you"):
            validate_copy({**COPY, "about": promise})
    assert invented_facts("Bread goes stale fast, and palms grow fast here.") == []
    # What the owner said about them may be repeated; a business open 24 hours may say "anytime".
    assert not invented_facts("Prompt, courteous service.", "Reviews describe prompt, courteous service.")
    assert invented_facts("Repairs anytime you need them") and not invented_facts("Repairs anytime you need them", "Open 24 hours")
    # Filler that says nothing about this business.
    for filler in ("Roofing repairs done right, no extra steps.", "Tree care done by local pros.", "No fancy terms, just honest work.",
                   "Fix your roof, fix your day.", "No rush, no fuss.",
                   # Seen live on Aqua-Tec's rebuild:
                   "We fix cracks without extra steps.", "Our team knows local problems."):
        with pytest.raises(ValueError, match="stock phrases"):
            validate_copy({**COPY, "about": filler})
    # A language or "family-owned" is not a service (seen live: "Spanish-Speaking Support" got a roof photo).
    for title in ("Spanish-Speaking Support", "Se habla español", "Family-owned"):
        services = [{**COPY["services"][0], "title": title}, *COPY["services"][1:]]
        with pytest.raises(ValueError, match="kind of work"):
            validate_copy({**COPY, "services": services})
    # Seen live: "Update plumbing fixtures. Replace old tiles." beside a large photo left the row empty.
    thin = [{**COPY["services"][0], "description": "Update plumbing fixtures. Replace old tiles."}, *COPY["services"][1:]]
    with pytest.raises(ValueError, match="description"):
        validate_copy({**COPY, "services": thin})
    with pytest.raises(ValueError, match="about"):
        validate_copy({**COPY, "about": "Neighbors trust our work. We fix roofs."})


def test_second_review_of_the_rebuilt_sites():
    # Seen live on every rebuilt site: the model writes just over the minimum (an 18-word about, 11-word
    # services) when asked for 40-70 and 20-35. The minimums sit closer to what is asked.
    for about in ("We fix leaks, install pavers, and remodel bathrooms. Our work focuses on practical fixes for local homes.",):
        with pytest.raises(ValueError, match="about"):
            validate_copy({**COPY, "about": about})
    thin = [{**COPY["services"][0], "description": "Fix leaks and damaged shingles. Replace faulty flashing and seal edges."}, *COPY["services"][1:]]
    with pytest.raises(ValueError, match="description"):
        validate_copy({**COPY, "services": thin})
    # Every short one is named at once (seen live: told about one, the model fixed only that one, four times running).
    both = [{**COPY["services"][0], "description": "Sourdough and rye loaves, baked before dawn each day."},
            {**COPY["services"][1], "description": "Croissants and buns, laminated by hand overnight here."}, COPY["services"][2]]
    with pytest.raises(ValueError, match=r"'Daily bread' \(9 words\), 'Pastries' \(8 words\)"):
        validate_copy({**COPY, "services": both})
    # Every problem in one message (seen live: 'your roofing needs' twice, then the about's length on the last try).
    with pytest.raises(ValueError, match=r"2 problems.*\(1\) the copy uses stock phrases.*'your needs'.*\(2\) about is too short"):
        validate_copy({**COPY, "about": "We fix roofs in West Palm Beach for your needs."})
    # Seen live on HVAC Insights: the town at the end of every service description.
    stuffed = [{**s, "description": s["description"] + " Fresh every day in Leeds."} for s in COPY["services"]]
    with pytest.raises(ValueError, match="town is repeated"):
        make_copy_validator("", "Leeds")({**COPY, "services": stuffed, "hero_subheadline": "Loaves and cakes made by hand in Leeds."})
    once = [{**COPY["services"][0], "description": COPY["services"][0]["description"] + " Delivered across Leeds."}, *COPY["services"][1:]]
    assert make_copy_validator("", "Leeds")({**COPY, "services": once, "hero_subheadline": "Loaves and cakes made by hand in Leeds."})
    # Each phrase is shown where it is (seen live: told only "'your needs'", the model kept "Call to discuss your
    # needs" in an FAQ answer four times running).
    faqs = [*COPY["faqs"][:2], {"question": "How do I start?", "answer": "Call to discuss your needs. We will talk it through."}]
    with pytest.raises(ValueError, match=r'faqs\[2\]\.answer: "Call to discuss your needs\."'):
        validate_copy({**COPY, "faqs": faqs})
    # Filler and result promises seen on the rebuilt sites.
    for filler in ("Contact us to discuss your needs.", "Call us to discuss your tree care needs.","Fan and fixture work by local electricians.", "Reliable service for every home."):
        with pytest.raises(ValueError, match="stock phrases"):
            validate_copy({**COPY, "about": filler})
    with pytest.raises(ValueError, match="results"):
        validate_copy({**COPY, "about": "This process ensures long-term durability."})
    # Seen live on HVAC Insights: "message through our website" — this page is the website, and it has no form.
    for missing in ("Call us or message through our website.", "Fill in the contact form.", "Book online in a minute.", "Text us a photo."):
        with pytest.raises(ValueError, match="contact"):
            validate_copy({**COPY, "about": missing})
    # Seen live on Pool Professionals: two services that describe the same work.
    twin = {**COPY["services"][1], "title": "Tile & Coping",
            "description": "Repair cracked tiles and damaged coping around pools. Seal the joints to prevent water damage under the deck."}
    same = {**COPY["services"][0], "title": "Pool Repair",
            "description": "Fix cracked tiles and damaged coping around pools. Replace broken tiles and repair leaking joints along the deck."}
    with pytest.raises(ValueError, match="same work"):
        validate_copy({**COPY, "services": [same, twin, COPY["services"][2]]})
    # Seen live on HVAC Insights: the tagline repeated the subheadline. The highlights stand in.
    out = validate_copy({**COPY, "tagline": COPY["hero_subheadline"]})
    assert out["tagline"] == "Baked by hand · Small batches · Cakes to order"
    # Seen live: Title Case subheadlines and buttons ("Pool Repairs, Tile Work, and Spa Maintenance in Jupiter", "Get in Touch").
    out = make_copy_validator("", "Jupiter")({**COPY, "hero_subheadline": "Pool Repairs, Tile Work, and Spa Maintenance in Jupiter",
                                               "cta_primary": "Get in Touch", "cta_secondary": "Ask About Work"})
    assert out["hero_subheadline"] == "Pool repairs, tile work, and spa maintenance in Jupiter"
    assert (out["cta_primary"], out["cta_secondary"]) == ("Get in touch", "Ask about work")
    # The page title always carries the business's name (seen live: "Roof Repair & Paver Services").
    assert "Crumb & Co Bakery" in validate_copy({**COPY, "seo_title": "Bread and cakes baked by hand"})["seo_title"]
    assert len(validate_copy({**COPY, "seo_title": "Bread, pastries and celebration cakes baked by hand every day"})["seo_title"]) <= 70
    assert validate_copy(COPY)["seo_title"] == COPY["seo_title"]


def test_headlines_name_the_work_not_filler():
    # Seen live (2026-12-03): "HVAC system help available", "Fix your pool's problems", "Fix your roof fast".
    for bland in ("HVAC system help available", "Fix your pool's problems", "Reliable service you can count on",
                  "Quality bread for your needs", "Professional bakery solutions"):
        with pytest.raises(ValueError, match="hero_headline"):
            validate_copy({**COPY, "hero_headline": bland})
    # It names a service, a known fact or the town (seen in the references: "... services in Tempe, Arizona").
    with pytest.raises(ValueError, match="hero_headline"):
        validate_copy({**COPY, "hero_headline": "Good mornings start right here"})
    assert validate_copy({**COPY, "hero_headline": "Sourdough and celebration cakes"})["hero_headline"]
    town = make_copy_validator("", "Riviera Beach")
    assert town({**COPY, "hero_headline": "Bread for Riviera Beach mornings",
                 "hero_subheadline": "Loaves and cakes baked by hand in Riviera Beach."})["hero_headline"]
    # Title Case becomes sentence case; the town, the name and acronyms keep their capitals.
    out = make_copy_validator("", "Riviera Beach")({**COPY, "hero_headline": "Fresh HVAC Bread Baked In Riviera Beach",
                                                    "hero_subheadline": "Loaves and cakes baked by hand in Riviera Beach."})
    assert out["hero_headline"] == "Fresh HVAC bread baked in Riviera Beach"
    # Title Case with its small words left lowercase is still Title Case.
    out = make_copy_validator("", "Riviera Beach")({**COPY, "hero_headline": "Sourdough Bread and Birthday Cakes in Riviera Beach",
                                                    "hero_subheadline": "Loaves and cakes baked by hand in Riviera Beach."})
    assert out["hero_headline"] == "Sourdough bread and birthday cakes in Riviera Beach"


def test_page_rows_invite_contact_and_long_headlines_shrink():
    html = page(phone="0113 496 0000", location="Leeds / Headingley")
    services = html[html.index('id="services"'):html.index('id="about"')]
    # Each service row ends with a way to ask about it (seen live: short text beside a big photo looked unfinished).
    assert services.count('class="service-link"') == 3 and 'href="tel:01134960000"' in services and "Ask about daily bread" in services
    assert 'class="service-link" href="#contact"' in page()
    # A long headline gets a smaller size (seen live: five lines of capitals).
    long = validate_copy({**COPY, "hero_headline": "Sourdough, pastries and celebration cakes by hand"})
    html_long = render_site(long, {"name": "Maverick", "location": "", "phone": "", "email": ""}, theme_key="premium",
                            accent="#fb923c", schema_type="HomeAndConstructionBusiness", images={})
    assert '<h1 class="long">' in html_long and '<h1 class="long">' not in page()
    # The kicker names the first town only; the contact band speaks in the business's own voice.
    assert "Leeds / Headingley</p>" not in html[html.index('class="kicker"'):html.index("<h1")]
    assert "they will get back to you" not in html


def test_page_follows_the_trade_site_references():
    # The owner's references (2026-12-03): dark split hero with a diagonal photo, an accent pill, a
    # two-tone headline, a checklist, a quote card over the hero, photo cards, a dark steps band, areas.
    content = validate_copy({**COPY, "hero_headline": "Fresh bread every morning in Headingley"})
    html = render_site(content, {"name": "Crumb & Co Bakery", "location": "Leeds / Headingley", "phone": "0113 496 0000", "email": ""},
                       theme_key="premium", accent="#fb923c", schema_type="Bakery",
                       images={"hero": "images/hero.jpg", "service1": "images/service1.jpg", "service2": "images/service2.jpg"})
    assert 'class="hero-media"' in html and 'class="kicker"' in html
    assert '<span class="hl">Headingley</span>' in html  # the town in the accent colour
    hero = html[html.index('class="hero"'):html.index('class="quote-card')]
    assert '<ul class="checks">' in hero and "<li>Cakes to order</li>" in hero
    quote = html[html.index('class="quote-card'):html.index('id="services"')]
    assert "Get a quote" in quote and 'href="tel:01134960000"' in quote and "<form" not in html  # no form that cannot send
    assert "<h3>Call us</h3>" in html and "Call or email" not in html  # no email known
    assert html.count('<li class="step') == 3 and '<ul class="areas">' in html and "<li>Leeds</li>" in html and "<li>Headingley</li>" in html
    assert 'class="brand-mark"' in html  # a monogram where a logo would be
    # Nothing the owner did not tell us: no badges, brands, stars or emergency claims of our own.
    for claim in ("Licensed", "insured", "24/7", "★", "Years of", "Emergency"):
        assert claim not in html
    # Motion: CSS only (pages run no scripts), off for people who ask for less motion.
    assert "<script>" not in html and "@keyframes rise" in html and "animation-timeline:view()" in html
    assert "@media (prefers-reduced-motion:no-preference)" in html and html.count('class="reveal') >= 3
    # A headline without the town lights up its last words instead.
    plain = render_site(validate_copy(COPY), {"name": "Crumb", "location": "", "phone": "", "email": ""}, theme_key="editorial",
                        accent="#9a3412", schema_type="Bakery", images={})
    assert '<h1>Bread worth getting <span class="hl">up for</span></h1>' in plain and 'class="hero no-photo"' in plain


def test_extract_json():
    assert extract_json('<think>hmm {"a": 0}</think> Here: ```json\n{"a": 1}\n``` done') == {"a": 1}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_site_folders_stay_inside_the_root(tmp_path):
    assert slugify("Crumb & Co Bakery") == "crumb-and-co-bakery"
    assert slugify("../../Windows") == "windows"
    assert slugify("!!!") == "business"
    assert site_folder(tmp_path, "crumb") == (tmp_path / "crumb").resolve()
    with pytest.raises(DepartmentError):
        site_folder(tmp_path, "..")


# --- Web Studio → Outreach ------------------------------------------------------------------------


def test_build_from_a_name_makes_a_site_and_hands_off_to_outreach(app, company, provider, config):
    profile_filled(app.state.store)
    order = company.build("Crumb & Co Bakery")
    done = run(company, order["id"])
    assert done["status"] == "done", done["error"]

    folder = config.websites_dir / "crumb-and-co-bakery"
    for name in ("index.html", "images/hero.jpg", "images/service1.jpg", "images/service3.jpg", "preview.png", "preview-mobile.png", "site.json", "README.txt"):
        assert (folder / name).is_file(), name
    with Image.open(folder / "images" / "hero.jpg") as photo:
        assert photo.width == 1600 and photo.format == "JPEG"
    assert len(app.state.images.requests) == 4
    assert app.state.images.requests[0].size == "banner"
    assert "real job, daily bread." in app.state.images.requests[1].prompt and "website" not in app.state.images.requests[1].prompt
    assert "phone" not in app.state.images.requests[1].prompt and "sourdough loaves" in app.state.images.requests[1].prompt and "croissants" in app.state.images.requests[2].prompt
    copy_prompt = next(p for p in provider.prompts if "You write the copy" in p)
    assert "research notes" in copy_prompt and "what the business's name says" in copy_prompt
    # Seen live: "Short, scannable copy" won over the length rules; our rules came back as "No forms or online booking".
    assert "scannable" not in copy_prompt and "never what they do not do" in copy_prompt
    assert "user interface" in app.state.images.requests[1].negative_prompt and "holding a phone" in app.state.images.requests[1].negative_prompt
    record = json.loads((folder / "site.json").read_text(encoding="utf-8"))
    assert record["theme"] == "editorial" and record["category"] == "bakery"
    assert any("assumed 'bakery'" in note for note in record["assumptions"])
    assert set(record["missing"]) == {"phone number", "email address", "address or area served"}
    assert "Today is" in provider.prompts[0] and "Today is" in provider.prompts[1]

    prospect = company.prospects.get(order["prospect_id"], events=True)
    assert prospect["stage"] == "site_built" and prospect["category"] == "bakery"
    assert any(e["origin"] == "agent" and "Site built" in e["text"] for e in prospect["events"])
    site = company.sites.for_prospect(prospect["id"])
    assert site["status"] == "ready" and site["slug"] == "crumb-and-co-bakery"

    # Handed off to Outreach with a structured payload …
    child = company.orders.list(department="outreach")[0]
    assert (child["parent_id"], child["created_by"], child["kind"]) == (order["id"], "agent", "draft_email")
    assert child["input"]["site_id"] == site["id"] and "phone number" in child["input"]["missing"]
    # … which drafts the email and waits for the owner.
    drafted = run(company, child["id"])
    assert drafted["status"] == "waiting_owner"
    draft = company.drafts.get(drafted["result"]["draft_id"])
    assert draft["status"] == "draft" and draft["subject"] == "A website for Crumb & Co Bakery"
    assert draft["body"].endswith(outreach.OPT_OUT)
    assert "1 High St, Leeds" in draft["body"] and "PB Automations" in draft["body"]
    assert list((folder / "outreach").glob("*.md"))
    # No contact details: Sales is asked to find them, and waits for the owner.
    sales = company.orders.list(department="sales")[0]
    assert sales["kind"] == "find_contact" and sales["input"]["sent_back"] is True
    assert run(company, sales["id"])["status"] == "waiting_owner"
    company.prospects.update(prospect["id"], {"email": "hello@crumb.example"})
    company.resolve(sales["id"])
    assert run(company, sales["id"])["status"] == "done"

    # Every department action is in the audit log.
    with app.state.store._connect() as conn:
        tools = [r[0] for r in conn.execute("SELECT tool FROM audit_log")]
    assert "agora.web_studio.write_site" in tools and "agora.web_studio.update_prospect" in tools


def test_auto_handoff_can_be_switched_off(app, company):
    save_profile(app.state.store, {"auto_handoff": {"web_studio": False}})
    order = company.build("Crumb & Co Bakery")
    assert run(company, order["id"])["status"] == "done"
    assert company.orders.list(department="outreach") == []


def test_invalid_copy_is_repaired_once_then_fails_clearly(app, company, provider):
    provider.bad_first = {"copy"}
    order = company.build("Crumb & Co Bakery")
    assert run(company, order["id"])["status"] == "done"
    assert sum("That answer was not usable" in p for p in provider.prompts) == 1

    provider.copy = {**COPY, "about": "Award-winning since 1998."}
    other = company.build("Northside HVAC")
    failed = run(company, other["id"])
    assert failed["status"] == "failed" and "not usable 4 times" in failed["error"] and "awards" in failed["error"]
    assert sum("That answer was not usable" in p for p in provider.prompts) == 1 + 3  # the copy gets three repairs


def test_a_silent_or_crawling_reply_fails_the_order_clearly(app, company, provider):
    # Seen live (2026-12-03): after a graphics fault the model ran on the processor, a token every few
    # seconds, so no read ever timed out and a build sat at "Writing the copy" for 30 minutes.
    async def silent(model, messages, options, tools=None):
        await anyio.sleep(30)
        yield StreamEvent("content", "{}")

    async def crawling(model, messages, options, tools=None):
        while True:
            await anyio.sleep(0.05)
            yield StreamEvent("content", " ")

    company.reply_stall_s, company.reply_limit_s = 0.3, 1.0
    provider.stream_chat = silent
    started = time.monotonic()
    failed = run(company, company.build("Crumb & Co Bakery")["id"])
    assert failed["status"] == "failed" and "no reply" in failed["error"] and "Ollama" in failed["error"]
    provider.stream_chat = crawling
    failed = run(company, company.build("Northside HVAC")["id"])
    assert failed["status"] == "failed" and "too long" in failed["error"]
    assert time.monotonic() - started < 10
    # The defaults leave a normal answer (a few minutes with thinking) plenty of room.
    from backend.agora.company import REPLY_LIMIT_S, REPLY_STALL_S
    assert REPLY_STALL_S >= 120 and REPLY_LIMIT_S >= 600


def test_an_interrupted_build_resumes_at_its_phase(app, company, provider, config):
    app.state.images = FakeEngine(fail_at=2)  # photo 3 fails, as if the server stopped there
    order = company.build("Crumb & Co Bakery")
    failed = run(company, order["id"])
    assert failed["status"] == "failed" and "Photo 3" in failed["error"]
    assert set(failed["result"]["photos"]) == {"hero", "service1"}
    asked = len(provider.prompts)

    # A restart puts running orders back in the queue; a retry does the same for a failed one.
    company.orders.set(order["id"], "running")
    newer = company.build("Northside HVAC")
    older = company.orders.create("web_studio", "build_site", prospect_id=newer["prospect_id"])  # stand-in, same department
    assert company.orders.recover() == [order["id"]] and company.orders.get(order["id"])["status"] == "queued"
    with app.state.store._connect() as conn:  # make the interrupted order the newest in the queue
        conn.execute("UPDATE work_orders SET id = 100 WHERE id = ?", (order["id"],))
    order = company.orders.get(100)
    assert company.orders.next_queued("web_studio")["id"] == newer["id"]  # oldest first …
    assert company.orders.next_queued("web_studio", {100})["id"] == 100  # … but interrupted work resumes first
    company.cancel(older["id"])
    done = run(company, order["id"])
    assert done["status"] == "done"
    assert len(provider.prompts) == asked  # understanding and copy were not repeated
    assert len(app.state.images.requests) == 4  # 2 before, 2 after: finished photos were kept
    assert done["attempts"] == 2


def test_a_failed_photo_is_tried_again_with_the_gpu_freed(app, company, provider):
    # Seen live: CL_OUT_OF_RESOURCES while the chat model still held the shared graphics memory.
    released = []

    async def release(model):
        released.append(model)

    provider.release = release
    app.state.images = FakeEngine(fail_at=1, fail_times=1)
    order = company.build("Crumb & Co Bakery")
    done = run(company, order["id"])
    assert done["status"] == "done", done["error"]
    assert len(app.state.images.requests) == 4 and app.state.images.unloads == 1
    assert not app.state.images.retried_inside_except
    assert len(released) == 2  # before the photos, and again before the retry


def test_service_photos_show_the_service_not_the_whole_trade(app, company):
    # Seen live: "Roofing & handyman: paver replacement" put the pavers and a bathroom sink on a roof.
    order = company.build("Crumb & Co Bakery")
    run(company, order["id"])
    prompts = [r.prompt for r in app.state.images.requests]
    assert "Candid documentary photo of a real job, daily bread." in prompts[1]
    # Seen live: "Spa with visible jets and filters" became a man bathing in it; this model ignores negative prompts.
    assert "tradesperson in work clothes, using tools" in prompts[1] and "Nobody swimming, bathing or relaxing" in prompts[1]
    assert all(p.split(".")[0].count(":") == 0 for p in prompts[1:])


def test_rebuild_keeps_the_previous_version(app, company, config, client):
    order = company.build("Crumb & Co Bakery")
    run(company, order["id"])
    site = company.sites.for_prospect(order["prospect_id"])
    rebuild = client.post(f"/api/company/sites/{site['id']}/rebuild").json()
    assert rebuild["department"] == "web_studio" and rebuild["input"] == {"rebuild": True}
    assert run(company, rebuild["id"])["status"] == "done"
    folder = config.websites_dir / "crumb-and-co-bakery"
    versions = list((folder / "versions").iterdir())
    assert len(versions) == 1 and (versions[0] / "index.html").is_file() and (versions[0] / "images" / "hero.jpg").is_file()
    assert (folder / "index.html").is_file()


def test_outreach_sends_back_when_there_is_no_site(company):
    prospect = company.prospects.create({"name": "Bright Spark Electrical"})
    order = company.assign("outreach", "draft_email", prospect_ids=[prospect["id"]])[0]
    done = run(company, order["id"])
    assert done["status"] == "done" and done["result"]["sent_back"] == "web_studio"
    back = company.orders.list(department="web_studio")[0]
    assert back["input"]["sent_back"] is True and back["parent_id"] == order["id"]


def test_outreach_draft_rules(app, company, provider):
    provider.email = {"subject": EMAIL["subject"], "body": "URGENT — act now, this offer expires today! " + EMAIL["body"]}
    order = company.build("Crumb & Co Bakery")
    run(company, order["id"])
    child = company.orders.list(department="outreach")[0]
    failed = run(company, child["id"])
    assert failed["status"] == "failed" and "not usable" in failed["error"]
    assert "'act now'" in failed["error"]
    make = outreach.make_validator("Bright Spark Electrical", 150)
    assert make({"subject": "A website for Bright Spark", "body": "Hi Bright Spark, the site covers Urgent Electrical Support."})
    with pytest.raises(ValueError, match="how or where"):
        make({"subject": "A website for Bright Spark", "body": "I saw Bright Spark in local directories."})
    with pytest.raises(ValueError, match="'Urgent'"):
        make({"subject": "Urgent: Bright Spark website", "body": "Hi Bright Spark"})


# --- the owner's side of Outreach ------------------------------------------------------------------


def built_draft(company, app, fill=True):
    if fill:
        profile_filled(app.state.store)
    order = company.build("Crumb & Co Bakery")
    run(company, order["id"])
    child = company.orders.list(department="outreach")[0]
    drafted = run(company, child["id"])
    return company.drafts.get(drafted["result"]["draft_id"]), child


def test_approve_and_mark_sent(app, company, client):
    draft, order = built_draft(company, app)
    assert client.post(f"/api/company/drafts/{draft['id']}/sent").status_code == 409  # approve first
    edited = client.patch(f"/api/company/drafts/{draft['id']}", json={"subject": "A new website for Crumb & Co"}).json()
    assert edited["subject"] == "A new website for Crumb & Co"
    assert client.post(f"/api/company/drafts/{draft['id']}/approve").json()["status"] == "approved"
    sent = client.post(f"/api/company/drafts/{draft['id']}/sent").json()
    assert sent["status"] == "sent" and sent["sent_at"]

    prospect = company.prospects.get(draft["prospect_id"], events=True)
    assert prospect["stage"] == "contacted" and prospect["follow_up_on"]
    assert any(e["origin"] == "user" and "Outreach email sent" in e["text"] for e in prospect["events"])
    assert company.orders.get(order["id"])["status"] == "done"
    follow = [o for o in company.orders.list(department="sales") if o["kind"] == "follow_up"][0]
    assert follow["not_before"] == prospect["follow_up_on"]
    assert company.orders.next_queued("sales") is None or company.orders.next_queued("sales")["kind"] != "follow_up"  # not yet due

    # When it is due and they have not replied, Outreach drafts a follow-up.
    company.orders.set(follow["id"])
    with app.state.store._connect() as conn:
        conn.execute("UPDATE work_orders SET not_before = '2000-01-01' WHERE id = ?", (follow["id"],))
    assert run(company, follow["id"])["status"] == "done"
    follow_draft_order = [o for o in company.orders.list(department="outreach") if o["kind"] == "draft_follow_up"][0]
    result = run(company, follow_draft_order["id"])
    assert result["status"] == "waiting_owner"
    assert company.drafts.get(result["result"]["draft_id"])["kind"] == "follow_up"


def test_placeholders_block_approval(app, company, client):
    draft, _ = built_draft(company, app, fill=False)
    response = client.post(f"/api/company/drafts/{draft['id']}/approve")
    assert response.status_code == 409 and "[Add your postal address]" in response.json()["detail"]
    body = draft["body"].replace("[Add your name]", "Adrian").replace("[Add your agency name]", "PB").replace("[Add your postal address]", "1 High St")
    client.patch(f"/api/company/drafts/{draft['id']}", json={"body": body})
    assert client.post(f"/api/company/drafts/{draft['id']}/approve").status_code == 200
    # The opt-out line must stay.
    client.patch(f"/api/company/drafts/{draft['id']}", json={"body": "Hi Crumb & Co"})
    assert client.post(f"/api/company/drafts/{draft['id']}/approve").status_code == 409


def test_discard_ends_it(app, company, client):
    draft, order = built_draft(company, app)
    assert client.post(f"/api/company/drafts/{draft['id']}/discard").json()["status"] == "discarded"
    assert company.orders.get(order["id"])["status"] == "cancelled"
    assert company.prospects.get(draft["prospect_id"])["stage"] == "site_built"


# --- the API and the floor --------------------------------------------------------------------------


def test_floor_settings_and_site_files(app, company, client, config):
    order = client.post("/api/company/build", json={"name": "  Crumb & Co Bakery "}).json()
    assert order["prospect_name"] == "Crumb & Co Bakery"
    floor = client.get("/api/company").json()
    assert [d["key"] for d in floor["departments"]] == ["director", "sales", "web_studio", "outreach"]
    assert floor["kinds"]["web_studio"]["build_site"]
    run(company, order["id"])
    site = client.get("/api/company/sites").json()[0]
    page = client.get(f"/api/company/sites/{site['id']}/site/index.html")
    assert page.status_code == 200 and "Crumb &amp; Co Bakery" in page.text and "script-src 'none'" in page.headers["content-security-policy"]
    assert client.get(f"/api/company/sites/{site['id']}/site/images/hero.jpg").headers["content-type"] == "image/jpeg"
    for bad in ("../../data/logos.db", "..%2F..%2Fdata%2Flogos.db", "site.json/../../x.html"):
        assert client.get(f"/api/company/sites/{site['id']}/site/{bad}").status_code == 404

    settings = client.get("/api/company/settings").json()
    assert settings["websites_dir"] == str(config.websites_dir)
    saved = client.put("/api/company/settings", json={"postal_address": "1 High St", "auto_handoff": {"outreach": False}}).json()
    assert saved["postal_address"] == "1 High St" and saved["auto_handoff"]["outreach"] is False

    today = client.get("/api/business/today").json()
    assert [d["key"] for d in today["company"]["departments"]][2] == "web_studio"


def test_retry_cancel_and_resolve(company, client):
    order = company.build("Crumb & Co Bakery")
    assert client.post(f"/api/company/orders/{order['id']}/retry").status_code == 409
    assert client.post(f"/api/company/orders/{order['id']}/cancel").json()["status"] == "cancelled"
    assert client.post(f"/api/company/orders/{order['id']}/retry").json()["status"] == "queued"
    assert client.post(f"/api/company/orders/{order['id']}/resolve").status_code == 409
    assert client.post("/api/company/orders/999/cancel").status_code == 404


def test_departments_work_side_by_side(config, provider):
    """Outreach drafts for the first site while Web Studio builds the second."""
    app = create_app(config, ProviderRegistry([provider]))
    app.state.images = FakeEngine(delay=0.15)
    app.state.company.take_previews = fake_previews
    with TestClient(app, base_url="http://127.0.0.1") as client:
        for name in ("Crumb & Co Bakery", "Northside HVAC"):
            assert client.post("/api/company/build", json={"name": name}).status_code == 201
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            drafts = client.get("/api/company/drafts").json()
            if len(drafts) == 2:
                break
            time.sleep(0.1)
        assert len(drafts) == 2, client.get("/api/company").json()
        orders = client.get("/api/company/orders").json()
    builds = sorted((o for o in orders if o["department"] == "web_studio"), key=lambda o: o["id"])
    first_draft = min(drafts, key=lambda d: d["id"])
    assert first_draft["created_at"] < builds[1]["finished_at"]  # drafted while the second site was still being built
    assert {o["status"] for o in builds} == {"done"}


# --- chat tools ------------------------------------------------------------------------------------


def test_assign_work_and_company_status_tools(app, company):
    from backend.agora.tools import assign_work, company_status

    company.prospects.create({"name": "Has Site", "website": "https://example.com"})
    company.prospects.create({"name": "Northside HVAC"})
    context = ToolContext(sandbox=None, company=company)
    text = anyio.run(assign_work, {"department": "web_studio", "which": "found_without_website"}, context)
    assert "Director opened order" in text
    director = company.orders.list(department="director")[0]
    assert director["created_by"] == "agent"
    assert run(company, director["id"])["result"]["created"]
    builds = company.orders.list(department="web_studio")
    assert [o["prospect_name"] for o in builds] == ["Northside HVAC"] and builds[0]["parent_id"] == director["id"]
    assert "Web Studio: 1 queued" in anyio.run(company_status, {}, context)


def test_phone_preview_frames_the_page_at_phone_width(tmp_path):
    # Seen live: headless Edge lays a 390px window out at 518px, so the "mobile" preview was a
    # cropped tablet view. The page is shown in a 390px frame instead.
    from backend.agora.webstudio import phone_frame

    page = tmp_path / "my site" / "index.html"
    html = phone_frame(page, 390, 1800)
    assert "width:390px" in html and "height:1800px" in html and 'src="file:///' in html and "my%20site" in html

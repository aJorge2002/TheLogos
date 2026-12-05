"""Pasting a list of businesses, and what the owner knows about each one (colours, personality, facts)."""

import json

import anyio
import pytest

from backend.agora.prospects import parse_table
from backend.agora.sitebuilder import THEMES, accent_from_colors, contrast, on_accent
from backend.agora.webstudio import copy_prompt, make_copy_validator
from backend.mnemosyne.store import SCHEMA_VERSION, Mnemosyne
from backend.praxis.tools import ToolContext
from backend.tests.test_company import COPY, app, company, config, provider, run  # noqa: F401 (fixtures)

TABLE = """| # | Company | Area | Phone |
|---|---|---|---|
| 1 | [AG Air Conditioning & Heating Services](https://www.bbb.org/us/fl/boca-raton/profile/ag-0633) | Boca Raton | **561-386-7929** |
| 2 | [Able Air Conditioning & Heating Corp.](https://www.buildzoom.com/contractor/able) | Jupiter | **561-690-6985** |
| 3 | Usher’s Services | Belle Glade | 561-257-7347 |
"""


def test_schema_has_brand_fields(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    assert SCHEMA_VERSION >= 9
    with store._connect() as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(prospects)")}
    assert {"brand_colors", "personality", "facts"} <= columns


# --- pasting a list ----------------------------------------------------------------------------------


def test_markdown_table_is_read_with_links_and_bold_removed():
    rows = parse_table(TABLE)
    assert [r["name"] for r in rows] == ["AG Air Conditioning & Heating Services", "Able Air Conditioning & Heating Corp.", "Usher’s Services"]
    assert rows[0]["location"] == "Boca Raton" and rows[0]["phone"] == "561-386-7929"
    assert "https://www.bbb.org/us/fl/boca-raton/profile/ag-0633" in rows[0]["notes"]  # kept as a source, never opened
    assert "#" not in rows[0]


def test_tab_separated_and_csv_paste():
    assert parse_table("Business\tCity\tPhone\nCrumb & Co\tLeeds\t0113\n")[0] == {"name": "Crumb & Co", "location": "Leeds", "phone": "0113"}
    assert parse_table("name,category\nCrumb,bakery\n")[0]["category"] == "bakery"
    with pytest.raises(ValueError, match="business name"):
        parse_table("| a | b |\n|---|---|\n| 1 | 2 |")


def test_paste_import_adds_and_skips_duplicates(company):
    result = company.prospects.import_text(TABLE)
    assert result["added"] == 3 and len(result["ids"]) == 3
    again = company.prospects.import_text(TABLE)
    assert again["added"] == 0 and again["skipped"] == 3
    p = company.prospects.get(result["ids"][1])
    assert (p["phone"], p["location"], p["source"]) == ("561-690-6985", "Jupiter", "import")


def test_paste_over_http_returns_the_new_ids(client):
    response = client.post("/api/prospects/import", content=TABLE.encode(), headers={"Content-Type": "text/plain"})
    assert response.status_code == 200 and response.json()["added"] == 3 and len(response.json()["ids"]) == 3


# --- brand details --------------------------------------------------------------------------------


def test_brand_fields_are_stored_and_logged(company):
    p = company.prospects.create({"name": "Southern Air", "brand_colors": "blue and orange", "personality": "family-owned, old-school"})
    updated = company.prospects.update(p["id"], {"facts": "Serving Loxahatchee since 1990."}, origin="user")
    assert (updated["brand_colors"], updated["personality"], updated["facts"]) == ("blue and orange", "family-owned, old-school", "Serving Loxahatchee since 1990.")
    assert any("facts" in e["text"] for e in company.prospects.get(p["id"], events=True)["events"])


def test_accent_comes_from_the_owners_colours_and_stays_readable():
    for theme in THEMES.values():
        for words in ("red and white", "navy blue", "#ffcc00 and black", "orange", "lime green", "#111111"):
            accent = accent_from_colors(words, theme)
            assert accent and contrast(accent, on_accent(theme)) >= 4.5, (theme.key, words, accent)
    assert accent_from_colors("", THEMES["editorial"]) is None
    assert accent_from_colors("whatever feels right", THEMES["editorial"]) is None
    red = accent_from_colors("red", THEMES["editorial"])
    assert int(red[1:3], 16) > int(red[3:5], 16) + 60  # still red, only darker


def test_copy_prompt_uses_what_the_owner_knows():
    prospect = {"name": "Southern Air", "location": "Loxahatchee", "phone": "561-743-3480", "personality": "family-owned, friendly, old-school",
                "facts": "Serving Loxahatchee since 1990.\nTwo generations of the same family.", "brand_colors": "blue and orange"}
    prompt = copy_prompt(prospect, "HVAC contractor", "Bold dark premium", [])
    assert "family-owned, friendly, old-school" in prompt and "- Serving Loxahatchee since 1990" in prompt and "- Two generations of the same family" in prompt
    assert "You may use these facts" in prompt


def test_owner_facts_are_allowed_invented_ones_are_not():
    facts = "Serving Loxahatchee since 1990. Licensed and insured."
    validate = make_copy_validator(facts)
    ok = validate({**COPY, "about": "Serving Loxahatchee since 1990, licensed and insured. We repair and replace air conditioners and heat pumps in homes across the area, from window units to ducted systems, and clean the coils while we are there."})
    assert "1990" in ok["about"]
    with pytest.raises(ValueError, match="awards"):
        validate({**COPY, "about": "Award-winning, serving Loxahatchee since 1990."})
    with pytest.raises(ValueError, match="founding year"):
        make_copy_validator("")({**COPY, "about": "Serving Loxahatchee since 1990."})


def test_build_uses_brand_details(app, company, provider):
    p = company.prospects.create({"name": "Southern Air", "category": "HVAC contractor", "brand_colors": "red",
                                  "personality": "family-owned", "facts": "Serving Loxahatchee since 1990."})
    order = company.assign("web_studio", "build_site", prospect_ids=[p["id"]])[0]
    done = run(company, order["id"])
    assert done["status"] == "done", done["error"]
    brief = done["result"]["brief"]
    assert brief["accent_from"] == "red" and brief["accent"] != "#38bdf8"
    copy_prompts = [x for x in provider.prompts if "You write the copy" in x]
    assert "family-owned" in copy_prompts[0] and "since 1990" in copy_prompts[0]


# --- chat ------------------------------------------------------------------------------------------


def test_assign_work_keeps_full_details_from_a_pasted_list(app, company):
    from backend.agora.tools import assign_work

    context = ToolContext(sandbox=None, company=company)
    businesses = [
        {"name": "AG Air Conditioning & Heating Services", "location": "Boca Raton", "phone": "561-386-7929", "category": "HVAC"},
        {"name": "Southern Air Conditioning Co.", "location": "Loxahatchee", "phone": "561-743-3480", "brand_colors": "blue and orange"},
    ]
    text = anyio.run(assign_work, {"department": "web_studio", "businesses": businesses}, context)
    assert "2 business" in text
    director = company.orders.list(department="director")[0]
    run(company, director["id"])
    builds = company.orders.list(department="web_studio")
    assert len(builds) == 2
    southern = company.prospects.get(next(o["prospect_id"] for o in builds if o["prospect_name"].startswith("Southern")))
    assert (southern["phone"], southern["location"], southern["brand_colors"]) == ("561-743-3480", "Loxahatchee", "blue and orange")
    # Known businesses: details only fill what is empty (nothing the owner entered is overwritten without asking).
    company.prospects.update(southern["id"], {"phone": "561-000-0000"})
    anyio.run(assign_work, {"department": "web_studio", "businesses": [{"name": "Southern Air Conditioning Co.", "phone": "999", "personality": "friendly"}]}, context)
    run(company, company.orders.list(department="director")[0]["id"])
    again = company.prospects.get(southern["id"])
    assert again["phone"] == "561-000-0000" and again["personality"] == "friendly"


def test_tools_describe_the_brand_fields():
    from backend.agora.tools import business_tools

    tools = {t.name: t for t in business_tools()}
    business = tools["assign_work"].parameters["properties"]["businesses"]["items"]["properties"]
    assert {"name", "location", "phone", "brand_colors", "personality", "facts"} <= set(business)
    assert {"brand_colors", "personality", "facts"} <= set(tools["update_prospect"].parameters["properties"])
    assert "paste" in tools["assign_work"].description.lower()

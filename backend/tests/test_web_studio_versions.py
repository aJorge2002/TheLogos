"""Web Studio's later versions: a live site is never taken down, revisions, the brief, the page checks."""


import shutil
import sys

import anyio
import pytest

from backend.agora.sitebuilder import render_site
from backend.agora.sitecheck import check_page
from backend.agora.webstudio import STAGING, colour_request, make_revision_validator, plan_swap, swap_in, validate_copy
from backend.tests.test_company import COPY, FakeEngine, app, client, company, config, provider, run  # noqa: F401  (fixtures)


@pytest.fixture
def built(company, config):  # noqa: F811
    order = run(company, company.build("Crumb & Co Bakery")["id"])
    assert order["status"] == "done", order["error"]
    return company.sites.for_prospect(order["prospect_id"]), config.websites_dir / "crumb-and-co-bakery"


def test_the_live_site_survives_a_failed_or_cancelled_rebuild(app, company, provider, client, built):  # noqa: F811
    # Seen live: a rebuild archived the page first, then failed at a photo, and the business had no site.
    site, folder = built
    before = (folder / "index.html").read_text(encoding="utf-8")
    app.state.images = FakeEngine(fail_at=2)
    provider.copy = {**COPY, "hero_headline": "Bread from a stone oven"}
    order = client.post(f"/api/company/sites/{site['id']}/rebuild").json()
    failed = run(company, order["id"])
    assert failed["status"] == "failed"
    assert (folder / "index.html").read_text(encoding="utf-8") == before and (folder / "images" / "hero.jpg").is_file()
    assert company.sites.get(site["id"])["status"] == "ready" and not (folder / "versions").exists()
    # Retry finishes in the staging folder and only then swaps; the old version is kept.
    done = run(company, company.retry(order["id"])["id"])
    assert done["status"] == "done"
    assert "stone oven" in (folder / "index.html").read_text(encoding="utf-8") and not (folder / STAGING).exists()
    (version,) = (folder / "versions").iterdir()
    assert (version / "index.html").read_text(encoding="utf-8") == before


def test_an_order_started_before_staging_existed_still_finishes(app, company, provider, built):  # noqa: F811
    # Orders waiting in the owner's database have their finished photos in the live folder.
    site, folder = built
    order = company.orders.create("web_studio", "build_site", prospect_id=site["prospect_id"], input={"rebuild": True})
    content = validate_copy(COPY)
    company.orders.set(order["id"], result={
        "understand": {"category": "bakery", "certain": True, "notes": []},
        "brief": {"theme": "editorial", "accent": "#9a3412", "accent_from": "trade", "schema": "Bakery", "design_notes": [], "sources": []},
        "copy": content, "model": "qwen3:8b", "folder": str(folder), "slug": "crumb-and-co-bakery", "archived": None,
        "photos": {"hero": "images/hero.jpg", "service1": "images/service1.jpg"},
    })
    app.state.images = FakeEngine()
    assert run(company, order["id"])["status"] == "done"
    assert len(app.state.images.requests) == 2  # the two finished photos were used
    assert (folder / "images" / "service3.jpg").is_file() and (folder / "index.html").is_file()


def test_an_order_built_in_place_by_the_previous_version_finishes(company, built):  # noqa: F811
    site, folder = built
    order = company.orders.create("web_studio", "build_site", prospect_id=site["prospect_id"], input={"rebuild": True})
    (folder / "site.json").unlink()
    company.orders.set(order["id"], result={
        "understand": {"category": "bakery", "certain": True, "notes": []},
        "brief": {"theme": "editorial", "accent": "#9a3412", "schema": "Bakery", "design_notes": [], "sources": []},
        "copy": validate_copy(COPY), "folder": str(folder), "slug": "crumb-and-co-bakery", "archived": None, "built": True,
        "photos": {"hero": "images/hero.jpg"}, "previews": {"desktop": "preview.png", "mobile": "preview-mobile.png"},
    })
    assert run(company, order["id"])["status"] == "done"
    assert (folder / "site.json").is_file() and (folder / "index.html").is_file() and not (folder / "versions").exists()


def test_a_revision_changes_what_was_asked_and_keeps_the_photos(app, company, provider, client, built):  # noqa: F811
    site, folder = built
    app.state.images = FakeEngine()
    photo = (folder / "images" / "hero.jpg").read_bytes()
    provider.copy = {**COPY, "hero_headline": "Sourdough and cakes baked daily", "hero_image_prompt": "a different scene of a bakery counter at dusk"}
    order = client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "Name the sourdough in the headline"}).json()
    assert (order["kind"], order["input"]) == ("revise_site", {"reason": "Name the sourdough in the headline"})
    # One at a time: a second request is refused with a reason, not silently dropped.
    busy = client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "Something else"})
    assert busy.status_code == 409 and "already working" in busy.json()["detail"]
    done = run(company, order["id"])
    assert done["status"] == "done", done["error"]
    prompt = provider.prompts[-1]
    assert "Name the sourdough" in prompt and "word for word" in prompt and COPY["hero_headline"] in prompt
    assert app.state.images.requests == [] and done["result"]["photos_kept"] == 4  # no graphics work for a wording change
    assert (folder / "images" / "hero.jpg").read_bytes() == photo
    assert "Sourdough and cakes" in (folder / "index.html").read_text(encoding="utf-8")
    assert any("Revised: Name the sourdough" in n for n in company.sites.get(site["id"])["content"]["notes"])


def test_a_revision_about_a_photo_or_a_colour(app, company, provider, client, built):  # noqa: F811
    site, folder = built
    app.state.images = FakeEngine()
    provider.copy = {**COPY, "hero_image_prompt": "rows of seeded rye loaves on a cooling rack"}
    run(company, client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "Use a hero photo of rye loaves"}).json()["id"])
    assert len(app.state.images.requests) == 1 and "seeded rye" in app.state.images.requests[0].prompt
    green = client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "Change the accent colour from rust to green"}).json()
    run(company, green["id"])
    after = company.sites.get(site["id"])["content"]
    assert after["accent_from"] == "your request"
    r, g, b = (int(after["accent"][i:i + 2], 16) for i in (1, 3, 5))
    assert g > r and g > b
    provider.copy = {**COPY, "hero_headline": "Sourdough and cakes baked daily"}
    run(company, client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "Mention sourdough in the headline"}).json()["id"])
    assert company.sites.get(site["id"])["content"]["accent"] == after["accent"]  # an earlier choice stays


def test_an_old_order_never_replaces_newer_work(app, company, client, built):  # noqa: F811
    site, folder = built
    app.state.images = FakeEngine(fail_at=2)
    old = client.post(f"/api/company/sites/{site['id']}/rebuild").json()
    assert run(company, old["id"])["status"] == "failed"
    app.state.images = FakeEngine()
    newer = client.post(f"/api/company/sites/{site['id']}/rebuild").json()
    assert run(company, newer["id"])["status"] == "done"
    refused = client.post(f"/api/company/orders/{old['id']}/retry")
    assert refused.status_code == 409 and "Newer work" in refused.json()["detail"]


def test_an_order_whose_unfinished_version_is_gone_makes_it_again(app, company, client, built):  # noqa: F811
    site, folder = built
    app.state.images = FakeEngine(fail_at=2)
    order = client.post(f"/api/company/sites/{site['id']}/rebuild").json()
    assert set(run(company, order["id"])["result"]["photos"]) == {"hero", "service1"}
    shutil.rmtree(folder / STAGING)
    app.state.images = FakeEngine()
    assert run(company, company.retry(order["id"])["id"])["status"] == "done"
    assert len(app.state.images.requests) == 4  # not the live site's photos under this order's name


@pytest.mark.skipif(sys.platform != "win32", reason="open files block renames on Windows only")
def test_a_file_in_use_leaves_the_live_site_as_it_was(app, company, client, built, monkeypatch):  # noqa: F811
    from backend.agora import webstudio

    monkeypatch.setattr(webstudio, "MOVE_WAIT_S", 0.01)
    site, folder = built
    before = (folder / "index.html").read_bytes()
    order = client.post(f"/api/company/sites/{site['id']}/rebuild").json()
    with open(folder / "images" / "hero.jpg", "rb"):
        failed = run(company, order["id"])
    assert failed["status"] == "failed" and "in use" in failed["error"]
    assert (folder / "index.html").read_bytes() == before and (folder / "images" / "hero.jpg").is_file()
    assert not list((folder / "versions").iterdir())
    app.state.images = FakeEngine()
    assert run(company, company.retry(order["id"])["id"])["status"] == "done"
    assert app.state.images.requests == []  # everything was finished; only the swap was left
    # The same for the new version's files: they wait in staging, whole, until they can move.
    order = client.post(f"/api/company/sites/{site['id']}/rebuild").json()
    seen = company.take_previews

    async def hold(target):
        held.append(open(target / "images" / "service2.jpg", "rb"))
        return await seen(target)

    held = []
    company.take_previews = hold
    live = (folder / "index.html").read_bytes()
    assert run(company, order["id"])["status"] == "failed"
    held[0].close()
    assert (folder / "index.html").read_bytes() == live and len(list((folder / "images").iterdir())) == 4  # put back
    assert run(company, company.retry(order["id"])["id"])["status"] == "done"
    assert {p.name for p in (folder / "images").iterdir()} == {"hero.jpg", "service1.jpg", "service2.jpg", "service3.jpg"}


def test_the_swap_cannot_be_cancelled_halfway(app, company, client, built):  # noqa: F811
    site, folder = built
    order = client.post(f"/api/company/sites/{site['id']}/rebuild").json()
    answers = []
    progress = company.progress

    def watching(o, text, **result):
        done = progress(o, text, **result)
        if result.get("swap"):  # about to replace the live version
            answers.append(client.post(f"/api/company/orders/{order['id']}/cancel").status_code)
            company._scopes["web_studio"].cancel()  # as when the server stops
        return done

    company.progress = watching
    run(company, order["id"])
    assert answers == [409] and (folder / "index.html").is_file() and (folder / "images" / "hero.jpg").is_file()


def make_version(folder, text, names=("index.html", "site.json")):
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_text(text)


def test_versions_made_within_a_second_stay_apart(tmp_path):
    for text in ("one", "two", "three"):
        make_version(tmp_path / STAGING, text)
        swap_in(tmp_path, tmp_path / STAGING, plan_swap(tmp_path, tmp_path / STAGING))
    assert (tmp_path / "index.html").read_text() == "three"
    assert sorted(p.joinpath("index.html").read_text() for p in (tmp_path / "versions").iterdir()) == ["one", "two"]


@pytest.mark.parametrize("stop_after", range(6))
def test_a_swap_cut_off_at_any_move_is_finished_later(tmp_path, monkeypatch, stop_after):
    from backend.agora import webstudio

    make_version(tmp_path, "old", ("index.html", "preview.png", "site.json"))  # the new one has no preview.png
    staging = tmp_path / STAGING
    make_version(staging, "new")
    plan, moves, rename = plan_swap(tmp_path, staging), [], webstudio._rename

    def until_power_cut(source, target):
        if len(moves) == stop_after:
            raise KeyboardInterrupt  # not an OSError: nothing gets undone, as when the computer goes off
        moves.append(source)
        rename(source, target)

    monkeypatch.setattr(webstudio, "_rename", until_power_cut)
    try:
        swap_in(tmp_path, staging, plan)
    except KeyboardInterrupt:
        pass
    monkeypatch.setattr(webstudio, "_rename", rename)
    if staging.is_dir():
        swap_in(tmp_path, staging, plan)
    old = tmp_path / "versions" / plan["version"]
    assert {p.name: p.read_text() for p in tmp_path.iterdir() if p.is_file()} == {"index.html": "new", "site.json": "new"}
    assert {p.name: p.read_text() for p in old.iterdir()} == {"index.html": "old", "preview.png": "old", "site.json": "old"}


def test_a_wording_change_keeps_the_photos_without_an_image_model(app, company, provider, client, built):  # noqa: F811
    site, folder = built
    app.state.images = None
    provider.copy = {**COPY, "hero_headline": "Sourdough and cakes baked daily"}
    done = run(company, client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "Mention sourdough"}).json()["id"])
    assert done["status"] == "done", done["error"]
    assert len(done["result"]["photos"]) == 4 and "images/hero.jpg" in (folder / "index.html").read_text(encoding="utf-8")


def test_a_chat_can_ask_for_a_change(company, built):  # noqa: F811
    from backend.agora.tools import assign_work
    from backend.praxis.tools import ToolContext, ToolError

    site, _ = built
    ask = {"department": "web_studio", "kind": "revise_site", "prospect_ids": [site["prospect_id"]]}
    context = ToolContext(sandbox=None, company=company)
    with pytest.raises(ToolError, match="what to change"):
        anyio.run(assign_work, ask, context)
    anyio.run(assign_work, {**ask, "change": "Mention the rye"}, context)
    run(company, company.orders.list(department="director")[0]["id"])
    order = company.orders.list(department="web_studio")[0]
    assert (order["kind"], order["input"]["reason"]) == ("revise_site", "Mention the rye")


def test_a_revision_that_changes_nothing_is_sent_back():
    page = validate_copy(COPY)
    check = make_revision_validator(validate_copy, "Mention the rye", page)
    with pytest.raises(ValueError, match="nothing changed"):
        check(COPY)
    assert check({**COPY, "hero_headline": "Seeded rye and daily bread"})["image_prompts"] == page["image_prompts"]
    assert make_revision_validator(validate_copy, "Make the buttons blue", page)(COPY)  # the words need not change
    assert colour_request("navy instead of green for the buttons").split()[0] == "navy" and "green" not in colour_request("navy instead of green for the buttons")
    assert colour_request("Mention the green rye") == ""  # not about the page's colour


def test_revise_needs_a_finished_site_and_a_request(company, client, built):  # noqa: F811
    site, _ = built
    assert client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "  "}).status_code == 422
    assert client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "    "}).status_code == 422
    company.sites.set_status(site["prospect_id"], "building")
    assert client.post(f"/api/company/sites/{site['id']}/revise", json={"request": "Bigger text"}).status_code == 409


def test_the_brief_is_kept_on_the_business(company, client):  # noqa: F811
    company.prospects.create({"name": "Crumb & Co", "phone": "old", "contact": "Ana"})
    order = client.post("/api/company/build", json={"name": "crumb & co", "phone": "0113 496 0000", "facts": "Family-owned", "email": " "}).json()
    kept = company.prospects.get(order["prospect_id"])
    assert (kept["phone"], kept["facts"], kept["contact"], kept["email"]) == ("0113 496 0000", "Family-owned", "Ana", "")
    assert company.prospects.count() == 1


def test_the_build_log_is_measured(company, provider):  # noqa: F811
    provider.bad_first = {"copy"}
    done = run(company, company.build("Crumb & Co Bakery")["id"])
    timings = done["result"]["timings"]
    assert list(timings) == ["understand", "brief", "copy", "photos", "page", "previews", "publish"]
    assert all(t["started_at"] <= t["finished_at"] for t in timings.values())
    assert len(done["result"]["copy_checks"]) == 1 and "no JSON object" in done["result"]["copy_checks"][0]


def test_files_and_versions_are_listed(company, client, built):  # noqa: F811
    site, folder = built
    run(company, client.post(f"/api/company/sites/{site['id']}/rebuild").json()["id"])
    listed = client.get(f"/api/company/sites/{site['id']}/files").json()
    paths = {f["path"]: f for f in listed["files"]}
    assert {"index.html", "images/hero.jpg", "site.json", "README.txt"} <= set(paths) and paths["index.html"]["size_bytes"] > 1000
    (version,) = listed["versions"]
    assert version["has_page"]
    assert client.get(f"/api/company/sites/{site['id']}/site/versions/{version['name']}/index.html").status_code == 200
    assert client.get(f"/api/company/sites/{site['id']}/site/README.txt").headers["content-type"].startswith("text/plain")


# --- the page checks ---------------------------------------------------------------------------------


FACTS = {"name": "Crumb", "phone": "0113 496 0000", "email": "a@b.example", "location": "Leeds"}


@pytest.fixture
def page(tmp_path):
    images = {"hero": "images/hero.jpg", **{f"service{i}": f"images/service{i}.jpg" for i in (1, 2, 3)}}
    (tmp_path / "images").mkdir()
    for path in images.values():
        (tmp_path / path).write_bytes(b"x" * 1000)

    def make(facts=FACTS):
        return render_site(validate_copy(COPY), facts, theme_key="editorial", accent="#9a3412", schema_type="Bakery", images=images)

    def check(html, facts=FACTS, accent="#9a3412"):
        return {c["label"]: c for c in check_page(html, tmp_path, accent=accent, ink="#ffffff", facts=facts)}

    return make, check, tmp_path


def test_our_own_page_passes_every_check(page):
    make, check, _ = page
    results = check(make())
    assert {label: c["detail"] for label, c in results.items() if c["status"] != "pass"} == {}
    assert len(results) == 9
    unknown = check(make({**FACTS, "phone": ""}), {**FACTS, "phone": ""})["Contact details"]
    assert unknown["status"] == "warn" and "phone number" in unknown["detail"]  # the owner's to add, not a fault


@pytest.mark.parametrize("label, old, new", [
    ("Headings", "<h1", "<h1>Another</h1><h1"),
    ("Images", 'alt="', 'data-alt="'),
    ("Images", "images/service2.jpg", "images/gone.jpg"),
    ("Links", 'href="#services"', 'href="#nowhere"'),
    ("Structure", ' lang="en"', ""),
    ("Self-contained", "<main", '<script src="https://cdn.example/x.js"></script><main'),
    ("Self-contained", "<style>", "<style>@font-face{src:url(https://fonts.example/a.woff2)}"),
    ("Search result", "<title>", "<title>" + "long " * 20),
    ("Contact details", 'href="tel:', 'href="#top" data-x="'),
])
def test_each_check_finds_its_fault(page, label, old, new):
    make, check, _ = page
    html = make()
    assert old in html
    assert check(html.replace(old, new))[label]["status"] == "fail"


def test_nothing_waits_for_a_scroll_to_be_visible(page):
    # Seen live: sections faded in on scroll were blank in print and in full-page captures.
    make, _, _ = page
    css = make().split("<style>")[1].split("</style>")[0]
    reveal = css.split(".reveal{")[1].split("}")[0]
    lift = css.split("@keyframes lift{")[1].split("}}")[0]
    assert "animation:lift" in reveal and "opacity" not in lift and "@media print" in css


def test_unreadable_buttons_and_heavy_pages_are_found(page):
    make, check, folder = page
    assert check(make(), accent="#fbbf24")["Contrast"]["status"] == "fail"
    (folder / "images" / "hero.jpg").write_bytes(b"x" * 3_100_000)
    assert "3.1 MB" in check(make())["Weight"]["detail"]

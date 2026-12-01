"""Agora: prospects and customers, CSV import, business tools, Today and the daily briefing."""

import time
from datetime import date, timedelta

import pytest

from backend.agora import Prospects, ProspectError
from backend.mnemosyne import Mnemosyne
from backend.nous import ToolCall
from backend.praxis import FileSandbox, Permissions, ToolContext, decide, default_tools
from backend.tests.conftest import read_events

TOOLS = {tool.name: tool for tool in default_tools()}
TODAY = date.today()


@pytest.fixture
def prospects(tmp_path):
    return Prospects(Mnemosyne(tmp_path / "logos.db"))


def test_prospects_keep_a_history_of_every_change(prospects):
    crumb = prospects.create({"name": " Crumb  Bakery ", "category": "bakery", "location": "Leeds"})
    assert (crumb["name"], crumb["stage"], crumb["has_website"]) == ("Crumb Bakery", "found", False)
    prospects.update(crumb["id"], {"stage": "contacted", "next_action": "Call Ana", "follow_up_on": TODAY.isoformat()}, origin="agent")
    prospects.update(crumb["id"], {}, note="Ana liked the preview")
    detail = prospects.get(crumb["id"], events=True)
    assert detail["due"] is True and detail["next_action"] == "Call Ana"
    log = [(e["kind"], e["text"], e["origin"]) for e in reversed(detail["events"])]
    assert log == [
        ("created", "Added (Found)", "user"),
        ("stage", "Found → Contacted", "agent"),
        ("update", f"next action: Call Ana; follow up on: {TODAY.isoformat()}", "agent"),
        ("note", "Ana liked the preview", "user"),
    ]


def test_prospects_are_validated(prospects):
    with pytest.raises(ProspectError):
        prospects.create({"name": "  "})
    crumb = prospects.create({"name": "Crumb"})
    for bad in ({"stage": "maybe"}, {"follow_up_on": "next week"}, {"follow_up_on": "2026-02-30"}, {"name": ""}):
        with pytest.raises(ProspectError):
            prospects.update(crumb["id"], bad)
    with pytest.raises(KeyError):
        prospects.update(999, {"stage": "won"})


def test_filters_and_pipeline(prospects):
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    a = prospects.create({"name": "Crumb", "category": "bakery", "follow_up_on": yesterday})
    prospects.create({"name": "Rise", "category": "bakery", "website": "https://rise.example"})
    won = prospects.create({"name": "Oven", "follow_up_on": yesterday, "stage": "won"})
    prospects.create({"name": "Later", "follow_up_on": (TODAY + timedelta(days=3)).isoformat()})
    assert [p["name"] for p in prospects.list(due=True)] == ["Crumb"]  # won ones are never due
    assert {p["name"] for p in prospects.list(without_website=True)} == {"Crumb", "Oven", "Later"}
    assert [p["name"] for p in prospects.list(query="bakery rise")] == ["Rise"]
    assert [p["id"] for p in prospects.list(stage="won")] == [won["id"]]
    assert prospects.pipeline() == {"found": 3, "site_built": 0, "contacted": 0, "replied": 0, "won": 1, "lost": 0}
    assert prospects.list()[0]["id"] == a["id"]  # soonest follow-up first


def test_csv_import_matches_common_columns_and_skips_duplicates(prospects):
    prospects.create({"name": "Crumb Bakery", "location": "Leeds"})
    csv_text = "﻿Business Name;Type;Address;Phone;Website\nCrumb Bakery;bakery;Leeds;0113;\nRise;bakery;York;0190;https://rise.example\n;cafe;York;;\nOven;cafe;Hull;;\n"
    result = prospects.import_csv(csv_text)
    assert (result["added"], result["skipped"]) == (2, 2)
    assert result["columns"] == {"name": "Business Name", "category": "Type", "location": "Address", "phone": "Phone", "website": "Website"}
    oven = prospects.list(query="Oven")[0]
    assert (oven["category"], oven["source"], oven["has_website"]) == ("cafe", "import", False)
    assert prospects.import_csv(csv_text)["added"] == 0
    with pytest.raises(ProspectError, match="business name"):
        prospects.import_csv("foo,bar\n1,2\n")


def test_prospects_over_http(client):
    created = client.post("/api/prospects", json={"name": "Crumb", "location": "Leeds", "follow_up_on": TODAY.isoformat()})
    assert created.status_code == 201
    pid = created.json()["id"]
    assert client.post("/api/prospects", json={"name": "x", "stage": "maybe"}).status_code == 422
    changed = client.patch(f"/api/prospects/{pid}", json={"stage": "site_built", "note": "Built a preview"}).json()
    assert changed["stage"] == "site_built" and changed["events"][0]["text"] == "Built a preview"
    assert client.patch(f"/api/prospects/{pid}", json={"follow_up_on": "soon"}).status_code == 422
    imported = client.post("/api/prospects/import", content=b"name,city\nRise,York\n", headers={"Content-Type": "text/csv"}).json()
    assert imported["added"] == 1
    assert [p["name"] for p in client.get("/api/prospects", params={"q": "rise"}).json()] == ["Rise"]
    today = client.get("/api/business/today").json()
    assert [p["name"] for p in today["due"]] == ["Crumb"] and today["total"] == 2 and today["briefing"] is None
    assert today["pipeline"]["site_built"] == 1
    assert client.delete(f"/api/prospects/{pid}").status_code == 204
    assert client.get(f"/api/prospects/{pid}").status_code == 404


def test_business_tools_ask_before_changing_records(client, app):
    assert decide(TOOLS["find_prospects"], Permissions(), tainted=False).mode == "allow"
    assert decide(TOOLS["add_prospect"], Permissions(), tainted=False).mode == "ask"
    assert decide(TOOLS["update_prospect"], Permissions(), tainted=False).mode == "ask"
    cid = client.post("/api/conversations").json()["id"]
    tools = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "hi"}))[0]["tools"]
    assert "add_prospect" in tools and "find_prospects" not in tools  # nothing to find yet
    client.post("/api/prospects", json={"name": "Crumb"})
    tools = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "hi"}))[0]["tools"]
    assert {"find_prospects", "update_prospect"} <= set(tools)


@pytest.mark.anyio
async def test_business_tools(prospects):
    context = ToolContext(sandbox=FileSandbox([]), prospects=prospects)
    added = await TOOLS["add_prospect"].run({"name": "Crumb", "category": "bakery", "location": "Leeds"}, context)
    assert added.startswith("Added #1 Crumb · Found · bakery · Leeds · no website")
    await TOOLS["update_prospect"].run({"id": 1, "stage": "contacted", "follow_up_on": TODAY.isoformat(), "note": "Emailed Ana"}, context)
    found = await TOOLS["find_prospects"].run({"due": True}, context)
    assert "#1 Crumb · Contacted" in found and "(due)" in found and "pipeline: Contacted 1" in found
    assert [e["origin"] for e in prospects.get(1, events=True)["events"]] == ["agent"] * 4
    assert await TOOLS["find_prospects"].run({"stage": "won"}, context) == "No prospects match."


def test_daily_briefing_runs_and_shows_in_today(client, provider):
    plan = client.post("/api/business/briefing").json()
    assert (plan["title"], plan["status"], plan["schedule_text"], plan["kind"]) == ("Daily briefing", "proposed", "Weekdays at 08:00", "briefing")
    assert client.post("/api/business/briefing").json()["id"] == plan["id"]  # only one
    assert [s["title"] for s in plan["steps"]] == ["Follow-ups due", "Open tasks in my notes", "Department status", "Write the briefing"]

    provider.script = [{"chunks": ["No follow-ups due."]}, {"chunks": ["Nothing in the notes."]}, {"chunks": ["All quiet."]}, {"chunks": ["# A quiet day\n\n## Top 3\n- Rest"]}]
    client.post(f"/api/plans/{plan['id']}/approve")
    client.post(f"/api/plans/{plan['id']}/run")
    deadline = time.monotonic() + 10
    while not (client.get("/api/business/today").json()["briefing"] or {}).get("latest"):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    latest = client.get("/api/business/today").json()["briefing"]["latest"]
    assert latest["text"].startswith("# A quiet day")
    assert client.get(f"/api/plans/{plan['id']}").json()["status"] == "approved"  # waits for the next weekday


def test_incognito_can_look_up_but_not_change_prospects(client):
    client.post("/api/prospects", json={"name": "Crumb"})
    session = client.post("/api/incognito").json()
    tools = read_events(client.post(f"/api/incognito/{session['id']}/messages", json={"content": "hi"}))[0]["tools"]
    assert "find_prospects" in tools and "add_prospect" not in tools and "update_prospect" not in tools


def test_the_agent_adds_a_prospect_only_after_approval(client, provider, app):
    app.state.broker.timeout_s = 0.2  # nobody answers: it counts as denied
    provider.script = [
        {"tool_calls": [ToolCall("c1", "add_prospect", {"name": "Crumb", "category": "bakery"})]},
        {"chunks": ["Added."]},
    ]
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "Add Crumb bakery"}))
    assert any(e["type"] == "approval_required" for e in events)
    assert next(e for e in events if e["type"] == "tool_result")["status"] == "denied"
    assert client.get("/api/prospects").json() == []  # nobody approved it

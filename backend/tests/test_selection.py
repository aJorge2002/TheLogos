"""A chat describes the tools its messages call for; every other one stays a single call away."""

import json

import pytest

from backend.nous import ToolCall
from backend.praxis import Permissions, default_tools, save_permissions
from backend.praxis.selection import AREAS, MORE_TOOLS, _KNOWN, areas_for
from backend.tests.conftest import read_events


def user(text, **extra):
    return {"role": "user", "content": text, **extra}


@pytest.mark.parametrize("text", ["hi", "Good morning!", "What is the capital of Australia, and why was it chosen?", "Explain photosynthesis", "thanks, that helps"])
def test_ordinary_messages_need_no_area(text):
    assert areas_for([user(text)]) == set()


@pytest.mark.parametrize(
    "text, area",
    [
        ("What did we decide about the oven?", "knowledge"),
        ("Remember that I like tea", "knowledge"),
        ("Read every note in my Obsidian vault", "notes"),
        ("Read the file budget.txt", "files"),
        (r"What is in C:\Users\me\Work", "files"),
        ("Plot sales.csv with Python", "code"),
        ("Draw a picture of a lighthouse", "images"),
        ("Build a website for Juniper & Rye", "business"),
        ("How are my departments doing?", "business"),
        ("Send me a briefing every morning", "plans"),
        ("What time is it?", "time"),
    ],
)
def test_words_bring_their_area(text, area):
    assert area in areas_for([user(text)])


def test_areas_are_only_added_during_a_chat():
    chat = [user("hi")]
    seen = areas_for(chat)
    for text in ("Draw a fox", "thanks", "and what time is it"):
        chat.append(user(text))
        assert seen <= areas_for(chat)
        seen = areas_for(chat)
    assert {"images", "time"} <= seen


def test_attachments_and_earlier_tools_bring_their_area():
    assert "images" in areas_for([user("What is this?", attachments=[{"id": 1, "kind": "image"}])])
    assert "code" in areas_for([user("Look", attachments=[{"id": 1, "kind": "dataset"}])])
    assert "notes" in areas_for([{"role": "assistant", "content": "", "tool_calls": [{"id": "a", "name": "read_note", "arguments": {}}]}])
    asked = {"role": "assistant", "content": "", "tool_calls": [{"id": "a", "name": MORE_TOOLS, "arguments": {"area": "plans"}}]}
    assert areas_for([asked]) == {"plans"}


def test_every_tool_belongs_to_an_area():
    # A tool outside the areas would be described in every chat.
    assert {t.name for t in default_tools()} == _KNOWN | {MORE_TOOLS}


def ask(client, text, cid=None):
    cid = cid or client.post("/api/conversations").json()["id"]
    return cid, read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": text}))


def names(call):
    return [t.name for t in call["tools"] or []]


def size(call):
    return len(json.dumps([t.as_dict() for t in call["tools"] or []]))


def test_a_greeting_carries_almost_no_tools(client, provider):
    ask(client, "hi")
    assert names(provider.calls[-1]) == [MORE_TOOLS]
    assert size(provider.calls[-1]) < 1500


def test_the_model_can_add_an_area(client, provider, app, tmp_path):
    save_permissions(app.state.store, Permissions(roots=[str(tmp_path)]))
    provider.script = [{"tool_calls": [ToolCall("c1", MORE_TOOLS, {"area": "files"})]}, {"chunks": ["Ready."]}]
    cid, events = ask(client, "hello")
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "ok" and "read_file" in result["message"]["content"]
    assert "read_file" in names(provider.calls[1])
    ask(client, "hello again", cid)
    assert "read_file" in names(provider.calls[-1])  # and they stay for the rest of the chat
    assert app.state.store.list_audit()[0]["tool"] == MORE_TOOLS  # through Praxis like every tool


def test_only_areas_that_would_add_something_are_named(client, provider):
    ask(client, "hi")  # no folders allowed, no vault connected
    spec = provider.calls[-1]["tools"][0]
    enum = spec.parameters["properties"]["area"]["enum"]
    assert "business" in enum and "notes" not in enum
    assert AREAS["business"][0] in spec.description


def test_a_permitted_tool_works_even_if_it_was_not_described(client, provider):
    provider.script = [{"tool_calls": [ToolCall("c1", "current_time", {})]}, {"chunks": ["Noon."]}]
    _, events = ask(client, "hi")
    assert next(e for e in events if e["type"] == "tool_result")["status"] == "ok"
    assert "current_time" in names(provider.calls[1])


def test_a_denied_tool_is_not_reachable_through_more_tools(client, provider, app):
    save_permissions(app.state.store, Permissions(tool_modes={"run_python": "deny"}))
    provider.script = [{"tool_calls": [ToolCall("c1", MORE_TOOLS, {"area": "code"})]}, {"chunks": ["Ready."]}]
    _, events = ask(client, "hi")
    assert "run_python" not in next(e for e in events if e["type"] == "tool_result")["message"]["content"]
    assert "run_python" not in names(provider.calls[1])


def test_without_more_tools_everything_is_described(client, provider, app):
    save_permissions(app.state.store, Permissions(tool_modes={MORE_TOOLS: "deny"}))
    ask(client, "hi")
    assert {"current_time", "run_python", "assign_work"} <= set(names(provider.calls[-1]))


def test_websites_are_handed_to_the_departments(client, provider, app):
    # Seen live: with assign_work described, the model still built the site by hand for ten minutes.
    ask(client, "Build a website for Juniper & Rye")
    call = next(c for c in provider.calls if c["messages"][-1].content == "Build a website for Juniper & Rye")
    assert "assign_work" in call["messages"][0].content
    ask(client, "hi")
    assert "assign_work" not in provider.calls[-1]["messages"][0].content
    save_permissions(app.state.store, Permissions(tool_modes={"assign_work": "deny"}))
    ask(client, "Build a website for Juniper & Rye")
    assert "assign_work" not in provider.calls[-1]["messages"][0].content

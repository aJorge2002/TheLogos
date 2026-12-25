"""The agent loop: tool calls run through policy, approval and audit, then the model continues."""

import json

import anyio
import pytest

from backend.mnemosyne import Mnemosyne
from backend.nous import ChatMessage, GenerationOptions, ToolCall, ToolsNotSupported
from backend.praxis import ApprovalBroker, Permissions, default_tools, save_permissions
from backend.praxis.agent import ToolRuntime, run_turn
from backend.tests.conftest import FakeProvider, read_events


@pytest.fixture
def notes(tmp_path):
    root = tmp_path / "Notes"
    root.mkdir()
    (root / "stoics.md").write_text("Marcus, Seneca, Epictetus.", encoding="utf-8")
    return root


def allow_folder(app, root, **extra):
    save_permissions(app.state.store, Permissions(roots=[str(root)], **extra))


def send(client, content="What is in my notes?"):
    cid = client.post("/api/conversations").json()["id"]
    response = client.post(f"/api/conversations/{cid}/messages", json={"content": content})
    assert response.status_code == 200
    return cid, read_events(response)


def types(events):
    return [e["type"] for e in events]


# --- through the HTTP API ------------------------------------------------------------------


def test_allowed_tool_runs_and_the_model_continues(client, provider, app, notes):
    allow_folder(app, notes)
    provider.script = [
        {"tool_calls": [ToolCall("call_1", "list_directory", {"path": str(notes)})]},
        {"chunks": ["You have ", "stoics.md."]},
    ]
    cid, events = send(client)

    assert types(events) == ["start", "tool_call", "tool_result", "assistant_message", "delta", "delta", "done"]
    result = events[2]
    assert result["status"] == "ok"
    assert "stoics.md" in result["message"]["content"]
    assert events[-1]["message"]["content"] == "You have stoics.md."
    assert events[0]["tools"] == ["current_time", "list_directory", "read_file", "library_catalog", "write_file", "run_python", "run_command", "remember", "propose_plan", "assign_work", "company_status", "add_prospect", "compose_marketing", "more_tools"]

    # The second model call saw the tool exchange.
    second = provider.calls[1]["messages"]
    assert second[-2].tool_calls == (ToolCall("call_1", "list_directory", {"path": str(notes)}),)
    assert second[-1].role == "tool" and "stoics.md" in second[-1].content

    # Everything is in the stored history, in order.
    stored = client.get(f"/api/conversations/{cid}").json()["messages"]
    assert [(m["role"], m["status"]) for m in stored] == [
        ("user", "complete"),
        ("assistant", "complete"),
        ("tool", "complete"),
        ("assistant", "complete"),
    ]
    assert stored[1]["tool_calls"][0]["name"] == "list_directory"
    assert stored[2]["tool_call_id"] == "call_1"

    # And in the audit log.
    entry = app.state.store.list_audit()[0]
    assert (entry["tool"], entry["decision"], entry["decided_by"], entry["status"]) == (
        "list_directory",
        "allowed",
        "policy",
        "ok",
    )
    assert entry["conversation_id"] == cid
    assert entry["result_size"] > 0


def test_denied_tool_is_never_run(client, provider, app, notes):
    allow_folder(app, notes, tool_modes={"read_file": "deny"})
    provider.script = [
        {"tool_calls": [ToolCall("c1", "read_file", {"path": "stoics.md"})]},
        {"chunks": ["I could not read it."]},
    ]
    _, events = send(client)
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "error"  # not offered at all, so the model asked for an unknown tool
    assert "Marcus" not in result["message"]["content"]
    assert "read_file" not in events[0]["tools"]
    assert app.state.store.list_audit()[0]["decision"] == "blocked"


def test_tool_outside_allowed_folders_fails_safely(client, provider, app, notes, tmp_path):
    (tmp_path / "secret.txt").write_text("hidden", encoding="utf-8")
    allow_folder(app, notes)
    provider.script = [
        {"tool_calls": [ToolCall("c1", "read_file", {"path": str(tmp_path / "secret.txt")})]},
        {"chunks": ["That file is outside what I may read."]},
    ]
    _, events = send(client)
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "error"
    assert "hidden" not in result["message"]["content"]
    assert "outside the allowed folders" in result["message"]["content"]
    entry = app.state.store.list_audit()[0]
    assert (entry["decision"], entry["status"]) == ("allowed", "error")


def test_invalid_arguments_are_blocked_before_running(client, provider, app, notes):
    allow_folder(app, notes)
    provider.script = [
        {"tool_calls": [ToolCall("c1", "read_file", {"file": "stoics.md"})]},
        {"chunks": ["Sorry."]},
    ]
    _, events = send(client)
    result = next(e for e in events if e["type"] == "tool_result")
    assert "Missing required argument 'path'" in result["message"]["content"]
    assert app.state.store.list_audit()[0]["decision"] == "blocked"


def test_model_is_told_which_folders_it_may_use(client, provider, app, notes):
    # Found live: without this, models guess paths like "notes" or "Documents".
    allow_folder(app, notes)
    send(client, "What time is it? Run a script on the files in my folder")
    specs = {spec.name: spec for spec in provider.calls[-1]["tools"]}
    assert str(notes.resolve()) in specs["list_directory"].description
    assert str(notes.resolve()) in specs["read_file"].description
    assert str(notes.resolve()) not in specs["current_time"].description


def test_code_tools_are_told_where_things_are(client, provider, app, notes):
    # Found live: run_command used './reading-list.md', which points into the workspace.
    allow_folder(app, notes)
    send(client, "What time is it? Run a script on the files in my folder")
    specs = {spec.name: spec for spec in provider.calls[-1]["tools"]}
    for name in ("run_python", "run_command"):
        assert str(notes.resolve()) in specs[name].description
        assert "full paths" in specs[name].description


def test_not_found_errors_point_to_the_allowed_folders(client, provider, app, notes):
    allow_folder(app, notes)
    provider.script = [
        {"tool_calls": [ToolCall("c1", "list_directory", {"path": "notes"})]},
        {"chunks": ["Found it."]},
    ]
    _, events = send(client)
    result = next(e for e in events if e["type"] == "tool_result")["message"]["content"]
    assert "'notes' was not found" in result
    assert str(notes.resolve()) in result


def test_empty_reply_is_explained(client, provider):
    # Found live: a model can reason, then emit a tool call Ollama cannot parse — leaving
    # no answer and no call. Say so instead of showing a blank reply.
    provider.thinking = ["I will call read_file."]
    provider.script = [{"chunks": []}, {"chunks": []}]  # also when asked once more
    _, events = send(client, "Read my .env")
    final = events[-1]
    assert final["type"] == "done"
    assert final["message"]["status"] == "error"
    assert "without a reply" in final["message"]["error"]


def test_without_tool_calls_the_turn_is_unchanged(client, provider):
    _, events = send(client, "hello")
    assert types(events) == ["start", "delta", "delta", "done"]


def test_a_loop_of_tool_calls_ends_in_an_answer(client, provider, app):
    # It used to stop after 8 tool steps with an error and no answer (see test_agent_answers.py).
    provider.script = [{"tool_calls": [ToolCall(f"c{i}", "library_catalog", {})]} for i in range(3)]
    _, events = send(client)
    assert events[-1]["type"] == "done"
    assert events[-1]["message"]["content"] == "Hello World"
    assert provider.calls[-1]["tools"] is None
    assert len(app.state.store.list_audit()) == 3


def test_after_handing_work_off_the_model_answers_without_tools(client, provider):
    # Seen live: after assign_work the model spent the rest of its steps polling processes and
    # listing folders, hit the step limit and never answered. Background work has nothing to check yet.
    work = {"department": "web_studio", "businesses": [{"name": "Northside HVAC"}]}
    provider.script = [{"tool_calls": [ToolCall("c1", "assign_work", work)]}]
    _, events = send(client, "Build Northside HVAC a website")
    assert events[2]["status"] == "ok"
    assert events[-1]["type"] == "done" and events[-1]["message"]["status"] == "complete"
    last = next(c for c in provider.calls if any(m.tool_call_id == "c1" for m in c["messages"]))
    assert last["tools"] is None and last["options"].think is False
    assert "has started" in last["messages"][-1].content  # seen live: it wrote the website into the chat instead


def test_a_failed_hand_off_keeps_the_tools(client, provider):
    # A rejected call (here: no businesses named) must let the model try again with better arguments.
    provider.script = [{"tool_calls": [ToolCall("c1", "assign_work", {"department": "web_studio"})]}]
    _, events = send(client, "Build websites")
    assert events[2]["status"] == "error"
    assert chat_call_after(provider, "c1")["tools"] is not None


def chat_call_after(provider, call_id):
    """The chat's model call that follows a tool result. (The departments, working in the
    background on what was handed off, call the same provider, so call order is not fixed.)"""
    return next(
        c for c in provider.calls if c["messages"][-1].role == "tool" and c["messages"][-1].tool_call_id == call_id
    )


def test_model_without_tool_support_answers_without_tools(client, provider):
    provider.script = [{"error": ToolsNotSupported("Model m does not support tools")}, {"chunks": ["Plain answer."]}]
    _, events = send(client, "hi")
    assert types(events) == ["start", "notice", "delta", "done"]
    assert provider.calls[1]["tools"] is None


# --- approvals, driven directly ----------------------------------------------------------


async def collect_turn(tmp_path, provider, permissions, on_approval, broker=None):
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", "Read my notes")
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    broker = broker or ApprovalBroker(timeout_s=5)
    runtime = ToolRuntime(tools=default_tools(), permissions=permissions, broker=broker)
    events = []
    async for line in run_turn(
        store=store,
        provider=provider,
        model="m",
        options=GenerationOptions(),
        conversation_id=conv["id"],
        assistant=assistant,
        start_event={"type": "start"},
        system_prompt="",
        max_messages=20,
        runtime=runtime,
    ):
        event = json.loads(line)
        events.append(event)
        if event["type"] == "approval_required":
            on_approval(broker, event["approval"])
    return store, conv["id"], events


@pytest.mark.anyio
async def test_approved_tool_runs(tmp_path, notes):
    provider = FakeProvider()
    provider.script = [
        {"tool_calls": [ToolCall("c1", "read_file", {"path": "stoics.md"})]},
        {"chunks": ["The Stoics."]},
    ]
    permissions = Permissions(roots=[str(notes)], tool_modes={"read_file": "ask"})
    store, _, events = await collect_turn(
        tmp_path, provider, permissions, lambda broker, a: broker.resolve(a["id"], approve=True)
    )
    approval = next(e for e in events if e["type"] == "approval_required")["approval"]
    assert approval["tool"] == "read_file"
    assert approval["arguments"] == {"path": "stoics.md"}
    assert approval["reason"] == "Your permission settings ask first"
    assert next(e for e in events if e["type"] == "approval_resolved")["approved"] is True
    assert "Marcus" in next(e for e in events if e["type"] == "tool_result")["message"]["content"]
    entry = store.list_audit()[0]
    assert (entry["decision"], entry["decided_by"], entry["status"]) == ("approved", "user", "ok")


@pytest.mark.anyio
async def test_denied_approval_does_not_run(tmp_path, notes):
    provider = FakeProvider()
    provider.script = [
        {"tool_calls": [ToolCall("c1", "read_file", {"path": "stoics.md"})]},
        {"chunks": ["Understood."]},
    ]
    permissions = Permissions(roots=[str(notes)], tool_modes={"read_file": "ask"})
    store, _, events = await collect_turn(
        tmp_path, provider, permissions, lambda broker, a: broker.resolve(a["id"], approve=False)
    )
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "denied"
    assert "Marcus" not in result["message"]["content"]
    assert "denied" in result["message"]["content"]
    entry = store.list_audit()[0]
    assert (entry["decision"], entry["decided_by"], entry["status"]) == ("denied", "user", "skipped")
    assert events[-1]["type"] == "done"


@pytest.mark.anyio
async def test_unanswered_approval_times_out_as_denied(tmp_path, notes):
    provider = FakeProvider()
    provider.script = [{"tool_calls": [ToolCall("c1", "read_file", {"path": "stoics.md"})]}, {"chunks": ["OK."]}]
    permissions = Permissions(roots=[str(notes)], tool_modes={"read_file": "ask"})
    store, _, events = await collect_turn(
        tmp_path, provider, permissions, lambda broker, a: None, broker=ApprovalBroker(timeout_s=0.05)
    )
    assert next(e for e in events if e["type"] == "approval_resolved")["decided_by"] == "timeout"
    assert store.list_audit()[0]["decided_by"] == "timeout"


@pytest.mark.anyio
async def test_stop_while_waiting_for_approval(tmp_path, notes):
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", "Read my notes")
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    provider = FakeProvider()
    provider.script = [{"chunks": ["Let me look."], "tool_calls": [ToolCall("c1", "read_file", {"path": "stoics.md"})]}]
    broker = ApprovalBroker(timeout_s=5)
    runtime = ToolRuntime(
        tools=default_tools(), permissions=Permissions(roots=[str(notes)], tool_modes={"read_file": "ask"}), broker=broker
    )
    turn = run_turn(
        store=store,
        provider=provider,
        model="m",
        options=GenerationOptions(),
        conversation_id=conv["id"],
        assistant=assistant,
        start_event={"type": "start"},
        system_prompt="",
        max_messages=20,
        runtime=runtime,
    )
    async for line in turn:
        if json.loads(line)["type"] == "approval_required":
            break
    await turn.aclose()  # what happens when the user presses Stop

    entry = store.list_audit()[0]
    assert (entry["decision"], entry["decided_by"]) == ("denied", "cancelled")
    assert broker.pending() == []
    messages = store.get_messages(conv["id"])
    assert messages[1]["tool_calls"][0]["id"] == "c1"
    assert not any(m["role"] == "tool" for m in messages)  # nothing ran

    # The next turn's context drops the unanswered call instead of sending a broken exchange.
    from backend.nous import build_context

    context = build_context(messages, system_prompt="", max_messages=20)
    assert context[-1] == ChatMessage("assistant", "Let me look.")


@pytest.mark.anyio
async def test_reading_untrusted_content_requires_approval_for_riskier_tools(tmp_path, notes):
    """After a file is read, a (future) write tool must ask even if set to 'allow'."""
    from backend.praxis import Tool

    ran = []

    async def write(arguments, context):
        ran.append(arguments)
        return "written"

    writer = Tool(
        name="write_note",
        description="Write a note",
        parameters={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
        risk="write",
        run=write,
    )
    provider = FakeProvider()
    provider.script = [
        {"tool_calls": [ToolCall("c1", "read_file", {"path": "stoics.md"})]},
        {"tool_calls": [ToolCall("c2", "write_note", {"text": "pwned"})]},
        {"chunks": ["Done."]},
    ]
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", "Summarise my notes")
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    broker = ApprovalBroker(timeout_s=5)
    runtime = ToolRuntime(
        tools=[*default_tools(), writer],
        permissions=Permissions(roots=[str(notes)], tool_modes={"write_note": "allow"}),
        broker=broker,
    )
    seen = []
    async for line in run_turn(
        store=store, provider=provider, model="m", options=GenerationOptions(), conversation_id=conv["id"],
        assistant=assistant, start_event={"type": "start"}, system_prompt="", max_messages=20, runtime=runtime,
    ):
        event = json.loads(line)
        seen.append(event)
        if event["type"] == "approval_required":
            assert event["approval"]["tool"] == "write_note"
            assert "untrusted" in event["approval"]["reason"]
            broker.resolve(event["approval"]["id"], approve=False)
    assert ran == []


# --- approval endpoint -------------------------------------------------------------------


def test_approval_endpoint(client, app):
    pending = app.state.broker.open(tool="read_file", arguments={"path": "a"}, risk="read", reason="", tool_call_id="c1")
    assert [a["id"] for a in client.get("/api/approvals").json()] == [pending.id]
    response = client.post(f"/api/approvals/{pending.id}", json={"approve": True})
    assert response.status_code == 200
    assert response.json() == {"id": pending.id, "approved": True, "remembered": False}
    assert pending.approved is True
    assert client.post(f"/api/approvals/{pending.id}", json={"approve": False}).status_code == 404


def test_approval_endpoint_rejects_other_websites(client, app):
    pending = app.state.broker.open(tool="read_file", arguments={}, risk="read", reason="", tool_call_id="c1")
    response = client.post(
        f"/api/approvals/{pending.id}", json={"approve": True}, headers={"Origin": "https://evil.example.com"}
    )
    assert response.status_code == 403
    assert pending.approved is None

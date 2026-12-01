"""Stage 3 policy: Allow with safeguards, and per-conversation approval."""

import json

import pytest

from backend.mnemosyne import Mnemosyne
from backend.nous import GenerationOptions, ToolCall
from backend.praxis import ApprovalBroker, FileSandbox, Permissions, decide, default_tools
from backend.praxis.agent import ToolRuntime, run_turn
from backend.praxis.safeguards import assess
from backend.tests.conftest import FakeProvider

TOOLS = {tool.name: tool for tool in default_tools()}


# --- decide -----------------------------------------------------------------------------


def test_execute_defaults_to_ask_and_can_be_allowed():
    assert decide(TOOLS["run_python"], Permissions(), tainted=False).mode == "ask"
    allowed = Permissions(tool_modes={"run_python": "allow"})
    decision = decide(TOOLS["run_python"], allowed, tainted=False)
    assert (decision.mode, decision.by) == ("allow", "policy")


def test_danger_asks_even_when_allowed():
    allowed = Permissions(tool_modes={"run_command": "allow"})
    decision = decide(TOOLS["run_command"], allowed, tainted=False, danger="deletes files or folders")
    assert decision.mode == "ask"
    assert decision.kind == "danger"
    assert "deletes files or folders" in decision.reason


def test_untrusted_content_asks_even_when_allowed():
    allowed = Permissions(tool_modes={"run_python": "allow"})
    decision = decide(TOOLS["run_python"], allowed, tainted=True)
    assert (decision.mode, decision.kind) == ("ask", "untrusted")


def test_conversation_grant_allows_but_never_overrides_safeguards():
    granted = decide(TOOLS["run_python"], Permissions(), tainted=False, granted=True)
    assert (granted.mode, granted.by) == ("allow", "conversation")
    assert decide(TOOLS["run_python"], Permissions(), tainted=False, granted=True, danger="x").mode == "ask"
    assert decide(TOOLS["run_python"], Permissions(), tainted=True, granted=True).mode == "ask"


def test_never_beats_everything():
    denied = Permissions(tool_modes={"run_python": "deny"})
    assert decide(TOOLS["run_python"], denied, tainted=False, granted=True).mode == "deny"


# --- assess -----------------------------------------------------------------------------


def test_assess_by_tool(tmp_path):
    sandbox = FileSandbox([str(tmp_path)])
    (tmp_path / "notes.md").write_text("x", encoding="utf-8")
    assert "deletes" in assess("run_command", {"command": "del x"}, sandbox)
    assert assess("run_command", {"command": "Get-Date"}, sandbox) is None
    assert "network" in assess("run_python", {"code": "import socket"}, sandbox)
    assert assess("run_python", {"code": "print(1)"}, sandbox) is None
    assert "replaces an existing file" in assess("write_file", {"path": "notes.md", "content": "", "mode": "overwrite"}, sandbox)
    assert assess("write_file", {"path": "new.md", "content": "x"}, sandbox) is None
    assert assess("write_file", {"path": "notes.md", "content": "x", "mode": "append"}, sandbox) is None
    assert "program or script" in assess("write_file", {"path": "run.ps1", "content": "x"}, sandbox)
    assert "program or script" in assess("write_file", {"path": "go.bat", "content": "x"}, sandbox)
    assert assess("read_file", {"path": "notes.md"}, sandbox) is None


# --- approvals with memory --------------------------------------------------------------


def test_remember_grants_the_tool_for_that_conversation_only():
    broker = ApprovalBroker()
    pending = broker.open(tool="run_python", arguments={}, risk="execute", reason="", tool_call_id="c", conversation_id=7)
    assert broker.resolve(pending.id, approve=True, remember=True)
    assert broker.granted(7, "run_python")
    assert not broker.granted(8, "run_python")
    assert not broker.granted(7, "run_command")


def test_remember_is_ignored_for_safeguard_approvals():
    broker = ApprovalBroker()
    pending = broker.open(
        tool="run_command", arguments={}, risk="execute", reason="", tool_call_id="c", conversation_id=7, kind="danger"
    )
    broker.resolve(pending.id, approve=True, remember=True)
    assert not broker.granted(7, "run_command")


def test_denial_never_grants():
    broker = ApprovalBroker()
    pending = broker.open(tool="run_python", arguments={}, risk="execute", reason="", tool_call_id="c", conversation_id=7)
    broker.resolve(pending.id, approve=False, remember=True)
    assert not broker.granted(7, "run_python")


# --- the agent loop with safeguards ----------------------------------------------------


async def turn(tmp_path, script, permissions, decide_with, broker=None):
    store = Mnemosyne(tmp_path / "logos.db")
    conv = store.create_conversation()
    store.add_message(conv["id"], "user", "do it")
    assistant = store.add_message(conv["id"], "assistant", "", status="streaming")
    provider = FakeProvider()
    provider.script = script
    broker = broker or ApprovalBroker(timeout_s=5)
    workspace = tmp_path / "workspace"
    runtime = ToolRuntime(tools=default_tools(), permissions=permissions, broker=broker, workspace=workspace)
    events = []
    async for line in run_turn(
        store=store, provider=provider, model="m", options=GenerationOptions(), conversation_id=conv["id"],
        assistant=assistant, start_event={"type": "start"}, system_prompt="", max_messages=20, runtime=runtime,
    ):
        event = json.loads(line)
        events.append(event)
        if event["type"] == "approval_required":
            decide_with(broker, event["approval"])
    return store, events


@pytest.mark.anyio
async def test_allowed_python_runs_without_asking(tmp_path):
    store, events = await turn(
        tmp_path,
        [{"tool_calls": [ToolCall("c1", "run_python", {"code": "print(6 * 7)"})]}, {"chunks": ["42."]}],
        Permissions(tool_modes={"run_python": "allow"}),
        lambda broker, a: pytest.fail("should not ask"),
    )
    assert "42" in next(e for e in events if e["type"] == "tool_result")["message"]["content"]
    entry = store.list_audit()[0]
    assert (entry["tool"], entry["decision"], entry["decided_by"], entry["status"]) == ("run_python", "allowed", "policy", "ok")


@pytest.mark.anyio
async def test_destructive_command_asks_even_when_allowed(tmp_path):
    asked = []
    store, events = await turn(
        tmp_path,
        [{"tool_calls": [ToolCall("c1", "run_command", {"command": "Remove-Item important.txt"})]}, {"chunks": ["Not done."]}],
        Permissions(tool_modes={"run_command": "allow"}),
        lambda broker, a: (asked.append(a), broker.resolve(a["id"], approve=False)),
    )
    assert asked[0]["kind"] == "danger"
    assert "deletes files or folders" in asked[0]["reason"]
    assert next(e for e in events if e["type"] == "tool_result")["status"] == "denied"


@pytest.mark.anyio
async def test_allow_for_this_conversation(tmp_path):
    asked = []
    store, events = await turn(
        tmp_path,
        [
            {"tool_calls": [ToolCall("c1", "run_python", {"code": "print(1)"})]},
            {"tool_calls": [ToolCall("c2", "run_python", {"code": "print(2)"})]},
            {"chunks": ["Done."]},
        ],
        Permissions(),  # run_python defaults to ask
        lambda broker, a: (asked.append(a), broker.resolve(a["id"], approve=True, remember=True)),
    )
    assert len(asked) == 1  # the second run was covered by the conversation grant
    decided = [e["decided_by"] for e in reversed(store.list_audit())]
    assert decided == ["user", "conversation"]


@pytest.mark.anyio
async def test_runs_use_the_workspace(tmp_path):
    store, events = await turn(
        tmp_path,
        [{"tool_calls": [ToolCall("c1", "run_python", {"code": "import os; print(os.getcwd())"})]}, {"chunks": ["ok"]}],
        Permissions(tool_modes={"run_python": "allow"}),
        lambda broker, a: None,
    )
    assert str(tmp_path / "workspace") in next(e for e in events if e["type"] == "tool_result")["message"]["content"]

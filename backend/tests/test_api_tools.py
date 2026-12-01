"""Tool calling over the stateless /api/chat endpoint.

Tool calls are reported to the client, never executed by the server (execution,
permissions and auditing arrive with Praxis in V2 stage 2).
"""

import pytest

from backend.nous import ChatMessage, ToolCall, ToolSpec
from backend.tests.conftest import read_events

TOOL = {
    "type": "function",
    "function": {
        "name": "list_directory",
        "description": "List files in a directory",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    },
}


def chat(client, messages, tools=None, **extra):
    body = {"messages": messages, **extra}
    if tools is not None:
        body["tools"] = tools
    return client.post("/api/chat", json=body)


def test_tool_calls_are_streamed_and_summarised(client, provider):
    provider.chunks = []
    provider.tool_calls = [ToolCall("call_1", "list_directory", {"path": "C:/Notes"})]
    response = chat(client, [{"role": "user", "content": "What is in C:/Notes?"}], [TOOL])
    assert response.status_code == 200

    events = read_events(response)
    assert [e["type"] for e in events] == ["start", "tool_call", "done"]
    expected = {"id": "call_1", "name": "list_directory", "arguments": {"path": "C:/Notes"}}
    assert events[1]["tool_call"] == expected
    assert events[-1]["tool_calls"] == [expected]
    assert provider.calls[-1]["tools"] == [
        ToolSpec("list_directory", "List files in a directory", TOOL["function"]["parameters"])
    ]


def test_tool_results_are_passed_back_to_the_model(client, provider):
    response = chat(
        client,
        [
            {"role": "user", "content": "What is in C:/Notes?"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "call_1", "function": {"name": "list_directory", "arguments": {"path": "C:/Notes"}}}],
            },
            {"role": "tool", "content": '["a.md"]', "tool_name": "list_directory", "tool_call_id": "call_1"},
        ],
        [TOOL],
    )
    assert response.status_code == 200
    assert read_events(response)[-1]["content"] == "Hello World"
    assert provider.calls[-1]["messages"] == [
        ChatMessage("user", "What is in C:/Notes?"),
        ChatMessage("assistant", "", tool_calls=(ToolCall("call_1", "list_directory", {"path": "C:/Notes"}),)),
        ChatMessage("tool", '["a.md"]', tool_name="list_directory", tool_call_id="call_1"),
    ]


def test_without_tools_nothing_is_offered(client, provider):
    events = read_events(chat(client, [{"role": "user", "content": "hi"}]))
    assert events[-1]["tool_calls"] == []
    assert provider.calls[-1]["tools"] is None


def test_conversations_offer_tools_only_through_praxis_permissions(client, provider, app):
    # Stage 2: conversations offer Praxis tools (never the caller's), and only when enabled.
    from backend.praxis import Permissions, save_permissions

    cid = client.post("/api/conversations").json()["id"]
    client.post(f"/api/conversations/{cid}/messages", json={"content": "hi"})
    assert [t.name for t in provider.calls[-1]["tools"]] == ["current_time", "library_catalog", "run_python", "run_command", "remember", "propose_plan", "assign_work", "company_status", "add_prospect", "compose_marketing"]

    save_permissions(app.state.store, Permissions(tools_enabled=False))
    client.post(f"/api/conversations/{cid}/messages", json={"content": "again"})
    assert provider.calls[-1]["tools"] is None


@pytest.mark.parametrize(
    "tool",
    [
        {**TOOL, "function": {**TOOL["function"], "name": "bad name!"}},
        {**TOOL, "function": {**TOOL["function"], "parameters": {"type": "string"}}},
        {**TOOL, "type": "retrieval"},
    ],
)
def test_invalid_tool_definitions_are_rejected(client, tool):
    response = chat(client, [{"role": "user", "content": "hi"}], [tool])
    assert response.status_code == 422
    assert response.json()["status"] == 422


def test_duplicate_tool_names_are_rejected(client):
    response = chat(client, [{"role": "user", "content": "hi"}], [TOOL, TOOL])
    assert response.status_code == 422
    assert "Duplicate" in response.json()["detail"]


def test_too_many_tools_are_rejected(client):
    tools = [{**TOOL, "function": {**TOOL["function"], "name": f"t{i}"}} for i in range(65)]
    assert chat(client, [{"role": "user", "content": "hi"}], tools).status_code == 422


def test_tool_message_must_identify_its_call(client):
    response = chat(client, [{"role": "tool", "content": "result"}])
    assert response.status_code == 422
    assert "tool_name or tool_call_id" in response.json()["detail"]

"""Nous tool-calling plumbing: tool specs out, tool calls in. Nothing is executed here."""

import json

import httpx
import pytest

from backend.nous import (
    ChatMessage,
    GenerationOptions,
    InvalidUpstreamResponse,
    OllamaProvider,
    OpenAICompatibleProvider,
    ProviderError,
    ToolCall,
    ToolSpec,
    ToolsNotSupported,
)

pytestmark = pytest.mark.anyio

LIST_DIR = ToolSpec(
    name="list_directory",
    description="List files in a directory",
    parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
)

# A complete tool round trip: user asks, assistant calls a tool, tool answers.
HISTORY = [
    ChatMessage("user", "What is in C:/Notes?"),
    ChatMessage("assistant", "", tool_calls=(ToolCall("call_1", "list_directory", {"path": "C:/Notes"}),)),
    ChatMessage("tool", '["a.md", "b.md"]', tool_name="list_directory", tool_call_id="call_1"),
]


async def collect(provider, messages=HISTORY, tools=(LIST_DIR,)):
    return [e async for e in provider.stream_chat("m", list(messages), GenerationOptions(), tools=list(tools))]


def test_tool_spec_wire_format():
    assert LIST_DIR.as_dict() == {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "List files in a directory",
            "parameters": LIST_DIR.parameters,
        },
    }


def test_plain_messages_are_unchanged():
    assert ChatMessage("user", "hi") == ChatMessage("user", "hi")
    assert ChatMessage("user", "hi").tool_calls == ()


# --- Ollama -------------------------------------------------------------------------


def ollama(handler):
    return OllamaProvider("http://127.0.0.1:11434", transport=httpx.MockTransport(handler))


async def test_ollama_sends_tools_and_tool_history():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, content='{"message":{"content":"Two notes."},"done":true}\n')

    events = await collect(ollama(handler))
    assert seen["tools"] == [LIST_DIR.as_dict()]
    assert seen["messages"] == [
        {"role": "user", "content": "What is in C:/Notes?"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": "list_directory", "arguments": {"path": "C:/Notes"}}}],
        },
        {"role": "tool", "content": '["a.md", "b.md"]', "tool_name": "list_directory"},
    ]
    assert [e.type for e in events] == ["content", "done"]


async def test_ollama_omits_tools_key_when_none_offered():
    def handler(request):
        assert "tools" not in json.loads(request.content)
        return httpx.Response(200, content='{"message":{"content":"x"},"done":true}\n')

    await collect(ollama(handler), messages=[ChatMessage("user", "hi")], tools=())


async def test_ollama_streams_tool_calls():
    def handler(request):
        body = (
            '{"message":{"role":"assistant","content":"","thinking":"I should look."},"done":false}\n'
            '{"message":{"role":"assistant","content":"","tool_calls":['
            '{"id":"call_abc","function":{"index":0,"name":"list_directory","arguments":{"path":"C:/Notes"}}},'
            '{"function":{"name":"list_directory","arguments":"{\\"path\\": \\"D:/\\"}"}}]},"done":false}\n'
            '{"message":{"content":""},"done":true,"done_reason":"stop"}\n'
        )
        return httpx.Response(200, content=body)

    events = await collect(ollama(handler))
    assert [e.type for e in events] == ["thinking", "tool_call", "tool_call", "done"]
    first, second = events[1].tool_call, events[2].tool_call
    assert first == ToolCall("call_abc", "list_directory", {"path": "C:/Notes"})
    assert second.name == "list_directory"
    assert second.arguments == {"path": "D:/"}  # string arguments are decoded
    assert second.id.startswith("call_") and second.id != first.id  # generated when missing


async def test_ollama_rejects_malformed_tool_call():
    def handler(request):
        body = '{"message":{"tool_calls":[{"function":{"name":"x","arguments":"{not json"}}]},"done":false}\n'
        return httpx.Response(200, content=body)

    with pytest.raises(InvalidUpstreamResponse, match="tool call"):
        await collect(ollama(handler))


async def test_ollama_model_without_tool_support():
    def handler(request):
        return httpx.Response(400, json={"error": "registry.ollama.ai/library/gemma:2b does not support tools"})

    with pytest.raises(ToolsNotSupported) as info:
        await collect(ollama(handler))
    assert info.value.status_code == 400
    assert info.value.code == "tools_unsupported"
    assert "does not support tools" in str(info.value)


# --- OpenAI-compatible -------------------------------------------------------------


def openai(handler):
    return OpenAICompatibleProvider(
        "http://127.0.0.1:1234/v1", label="Local server", transport=httpx.MockTransport(handler)
    )


def sse(*chunks):
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


async def test_openai_sends_tools_and_tool_history():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, content=sse({"choices": [{"delta": {"content": "Two notes."}}]}))

    await collect(openai(handler))
    assert seen["tools"] == [LIST_DIR.as_dict()]
    assert seen["messages"][1] == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "list_directory", "arguments": '{"path": "C:/Notes"}'},
            }
        ],
    }
    assert seen["messages"][2] == {"role": "tool", "content": '["a.md", "b.md"]', "tool_call_id": "call_1"}


async def test_openai_accumulates_fragmented_tool_calls():
    def handler(request):
        def call(index, **fields):
            return {"choices": [{"delta": {"tool_calls": [{"index": index, **fields}]}}]}

        body = sse(
            call(0, id="call_x", type="function", function={"name": "list_directory", "arguments": ""}),
            call(0, function={"arguments": '{"pa'}),
            call(1, id="call_y", type="function", function={"name": "list_directory", "arguments": "{}"}),
            call(0, function={"arguments": 'th": "C:/"}'}),
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        )
        return httpx.Response(200, content=body)

    events = await collect(openai(handler))
    assert [e.type for e in events] == ["tool_call", "tool_call", "done"]
    assert events[0].tool_call == ToolCall("call_x", "list_directory", {"path": "C:/"})
    assert events[1].tool_call == ToolCall("call_y", "list_directory", {})


async def test_openai_rejects_malformed_tool_arguments():
    def handler(request):
        body = sse(
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c", "function": {"name": "x", "arguments": "{oops"}}]}}]}
        )
        return httpx.Response(200, content=body)

    with pytest.raises(InvalidUpstreamResponse, match="tool call"):
        await collect(openai(handler))


async def test_openai_tool_result_requires_call_id():
    history = [ChatMessage("tool", "result", tool_name="list_directory")]
    with pytest.raises(ProviderError) as info:
        await collect(openai(lambda r: httpx.Response(200, content=sse())), messages=history)
    assert info.value.status_code == 400

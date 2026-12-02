"""Nous providers: Ollama and OpenAI-compatible adapters against mocked transports."""

import json

import httpx
import pytest

from backend.nous import (
    ChatMessage,
    GenerationOptions,
    InvalidUpstreamResponse,
    ModelNotFound,
    OllamaProvider,
    OpenAICompatibleProvider,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
    build_context,
)

pytestmark = pytest.mark.anyio

URL = "http://127.0.0.1:11434"
MESSAGES = [ChatMessage("user", "hi")]


def ollama(handler):
    return OllamaProvider(URL, transport=httpx.MockTransport(handler))


async def collect(provider, model="m", options=None):
    return [e async for e in provider.stream_chat(model, MESSAGES, options or GenerationOptions())]


# --- Ollama: model discovery ---------------------------------------------


async def test_ollama_list_models():
    def handler(request):
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "qwen3:8b", "size": 5}, {"x": 1}]})

    models = await ollama(handler).list_models()
    assert [m.name for m in models] == ["qwen3:8b"]
    assert models[0].provider == "ollama"
    assert models[0].details["size"] == 5


@pytest.mark.parametrize(
    "exc, error_type, text",
    [
        (httpx.ConnectError("Connection refused"), ProviderUnavailable, "Connection refused"),
        (httpx.ReadTimeout("Timeout error"), ProviderTimeout, "timed out"),
        (httpx.RemoteProtocolError("broken"), ProviderUnavailable, "broken"),
    ],
)
async def test_ollama_list_models_transport_errors(exc, error_type, text):
    def handler(request):
        raise exc

    with pytest.raises(error_type) as info:
        await ollama(handler).list_models()
    assert text in str(info.value)


async def test_ollama_list_models_invalid_json():
    with pytest.raises(InvalidUpstreamResponse) as info:
        await ollama(lambda r: httpx.Response(200, content=b"not json")).list_models()
    assert info.value.status_code == 502


async def test_ollama_list_models_missing_models_key():
    with pytest.raises(InvalidUpstreamResponse, match="Invalid upstream response"):
        await ollama(lambda r: httpx.Response(200, json={"no_models": []})).list_models()


async def test_ollama_list_models_http_error():
    with pytest.raises(ProviderError) as info:
        await ollama(lambda r: httpx.Response(500, text="boom")).list_models()
    assert info.value.status_code == 502


# --- Ollama: streaming chat ----------------------------------------------


async def test_ollama_stream_chat_yields_content_thinking_and_done():
    def handler(request):
        payload = json.loads(request.content)
        assert request.url.path == "/api/chat"
        assert payload["stream"] is True
        assert payload["model"] == "m"
        assert payload["messages"] == [{"role": "user", "content": "hi"}]
        assert payload["options"] == {"temperature": 0.2, "num_ctx": 4096}
        body = (
            '{"message":{"role":"assistant","content":"","thinking":"Hmm"},"done":false}\n'
            '{"message":{"content":"Hello"},"done":false}\n'
            "\n"
            '{"message":{"content":" World"},"done":false}\n'
            '{"message":{"content":""},"done":true,"eval_count":7,"total_duration":99}\n'
        )
        return httpx.Response(200, content=body)

    events = await collect(ollama(handler), options=GenerationOptions(temperature=0.2, num_ctx=4096))
    assert [(e.type, e.text) for e in events[:-1]] == [
        ("thinking", "Hmm"),
        ("content", "Hello"),
        ("content", " World"),
    ]
    assert events[-1].type == "done"
    assert events[-1].stats == {"eval_count": 7, "total_duration": 99}


async def test_ollama_stream_omits_options_when_unset():
    def handler(request):
        assert "options" not in json.loads(request.content)
        return httpx.Response(200, content='{"message":{"content":"x"},"done":true}\n')

    events = await collect(ollama(handler))
    assert events[-1].type == "done"


async def test_ollama_stream_model_not_found():
    def handler(request):
        return httpx.Response(404, json={"error": "model 'm' not found"})

    with pytest.raises(ModelNotFound) as info:
        await collect(ollama(handler))
    assert "not found" in str(info.value)
    assert info.value.status_code == 400


async def test_ollama_stream_error_line():
    def handler(request):
        return httpx.Response(200, content='{"message":{"content":"a"},"done":false}\n{"error":"out of memory"}\n')

    with pytest.raises(ProviderError, match="out of memory"):
        await collect(ollama(handler))


async def test_ollama_stream_ended_early():
    def handler(request):
        return httpx.Response(200, content='{"message":{"content":"a"},"done":false}\n')

    with pytest.raises(InvalidUpstreamResponse, match="ended"):
        await collect(ollama(handler))


async def test_ollama_stream_connect_error():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderUnavailable):
        await collect(ollama(handler))


# --- OpenAI-compatible -----------------------------------------------------


def openai(handler, base_url="https://api.example.com/v1", key="sk-test"):
    return OpenAICompatibleProvider(
        base_url, api_key=key, label="Example", transport=httpx.MockTransport(handler)
    )


async def test_openai_list_models_sends_bearer_token():
    def handler(request):
        assert request.url.path == "/v1/models"
        assert request.headers["authorization"] == "Bearer sk-test"
        return httpx.Response(200, json={"data": [{"id": "gpt-x"}, {"id": "gpt-y"}]})

    provider = openai(handler)
    assert [m.name for m in await provider.list_models()] == ["gpt-x", "gpt-y"]
    assert provider.local is False


async def test_openai_local_detection_and_no_key():
    def handler(request):
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"data": []})

    provider = openai(handler, base_url="http://localhost:1234/v1", key=None)
    assert provider.local is True
    assert await provider.list_models() == []


async def test_openai_stream_chat():
    def handler(request):
        payload = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        assert payload["stream"] is True
        assert payload["temperature"] == 0.5
        body = (
            'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
            'data: {"choices":[{"delta":{"reasoning_content":"think"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n'
            ": keep-alive\n\n"
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=body)

    events = await collect(openai(handler), options=GenerationOptions(temperature=0.5))
    assert [(e.type, e.text) for e in events] == [
        ("thinking", "think"),
        ("content", "Hi"),
        ("done", ""),
    ]


async def test_openai_auth_failure():
    with pytest.raises(ProviderError, match="authentication"):
        await openai(lambda r: httpx.Response(401, json={"error": {"message": "bad key"}})).list_models()


# --- context management ------------------------------------------------------


def test_build_context_applies_system_prompt_and_window():
    history = [
        {"role": "user", "content": "1", "status": "complete"},
        {"role": "assistant", "content": "", "status": "error"},
        {"role": "assistant", "content": "partial", "status": "cancelled"},
        {"role": "user", "content": "2", "status": "complete"},
        {"role": "assistant", "content": "streaming", "status": "streaming"},
        {"role": "user", "content": "3", "status": "complete"},
    ]
    context = build_context(history, system_prompt="Be wise.", max_messages=3)
    assert context == [
        ChatMessage("system", "Be wise."),
        ChatMessage("assistant", "partial"),
        ChatMessage("user", "2"),
        ChatMessage("user", "3"),
    ]


def test_build_context_without_system_prompt():
    history = [{"role": "user", "content": "only", "status": "complete"}]
    assert build_context(history, system_prompt="  ", max_messages=10) == [ChatMessage("user", "only")]


# --- compaction support: thinking off, the model's own context size --------------------------


def _stream_ok(seen):
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, text=json.dumps({"message": {"content": "hi"}, "done": True}) + "\n")
    return handler


async def test_ollama_sends_think_false():
    seen = []
    await collect(ollama(_stream_ok(seen)), options=GenerationOptions(think=False))
    assert seen[0]["think"] is False


async def test_ollama_omits_think_by_default():
    seen = []
    await collect(ollama(_stream_ok(seen)))
    assert "think" not in seen[0]


async def test_ollama_context_length_from_parameters():
    requests = []

    def handler(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"parameters": "num_ctx 32768\ntemperature 0.6", "capabilities": ["tools"]})

    provider = ollama(handler)
    assert await provider.context_length("m") == 32768
    assert await provider.capabilities("m") == {"tools"}
    assert requests == ["/api/show"]  # one request serves both


async def test_ollama_context_length_absent_is_none():
    provider = ollama(lambda r: httpx.Response(200, json={"capabilities": ["tools"]}))
    assert await provider.context_length("m") is None


async def test_ollama_context_length_error_is_none_and_not_cached():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"parameters": "num_ctx 8192"}) if len(calls) > 1 else httpx.Response(500)

    provider = ollama(handler)
    assert await provider.context_length("m") is None
    assert await provider.context_length("m") == 8192


def test_context_too_small_error():
    from backend.nous import ContextTooSmall

    err = ContextTooSmall("too long")
    assert isinstance(err, ProviderError) and err.status_code == 413 and err.code == "context_too_small"


async def test_ollama_release_unloads_the_model_and_ignores_failures():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"done": True})

    await OllamaProvider("http://127.0.0.1:11434", transport=httpx.MockTransport(handler)).release("qwen3:8b")
    assert seen == [("/api/generate", {"model": "qwen3:8b", "keep_alive": 0})]

    def down(request):
        raise httpx.ConnectError("refused")

    await OllamaProvider("http://127.0.0.1:11434", transport=httpx.MockTransport(down)).release("qwen3:8b")  # no error

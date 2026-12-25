import json

import anyio
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import AppConfig
from backend.nous import ModelInfo, ProviderRegistry, StreamEvent


class FakeProvider:
    """In-memory provider used to exercise the API without Ollama."""

    kind = "fake"

    def __init__(
        self,
        provider_id="ollama",
        label="Ollama",
        models=("logos-reasoning:latest", "qwen3:8b"),
        chunks=("Hello", " World"),
        thinking=(),
        list_error=None,
        stream_error=None,
    ):
        self.id = provider_id
        self.label = label
        self.base_url = "http://127.0.0.1:11434"
        self.models = list(models)
        self.chunks = list(chunks)
        self.thinking = list(thinking)
        self.list_error = list_error
        self.stream_error = stream_error
        self.tool_calls = []
        self.capability_set = set()
        self.ctx = None  # what context_length reports (None: the model sets none)
        self.calls = []
        self.closed = 0

    @property
    def local(self):
        return True

    async def capabilities(self, model):
        return self.capability_set

    async def context_length(self, model):
        return self.ctx

    async def list_models(self):
        if self.list_error:
            raise self.list_error
        return [ModelInfo(name, self.id) for name in self.models]

    async def stream_chat(self, model, messages, options, tools=None):
        self.calls.append({"model": model, "messages": messages, "options": options, "tools": tools})
        # A script plays one model step per call: {"chunks": [...], "tool_calls": [...], "error": exc}.
        step = self.script.pop(0) if getattr(self, "script", None) else {}
        if isinstance(step.get("error"), Exception):
            raise step["error"]
        chunks = step.get("chunks", self.chunks if not step else [])
        tool_calls = step.get("tool_calls", self.tool_calls if not step else [])
        try:
            for text in self.thinking:
                yield StreamEvent("thinking", text)
            for text in chunks:
                await anyio.sleep(0)
                yield StreamEvent("content", text)
            for call in tool_calls:
                yield StreamEvent("tool_call", tool_call=call)
            if self.stream_error:
                raise self.stream_error
            yield StreamEvent("done", stats={"eval_count": len(chunks)})
        finally:
            self.closed += 1


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def provider():
    return FakeProvider()


@pytest.fixture
def config(tmp_path):
    return AppConfig(data_dir=tmp_path / "data", frontend_dist=None, chat_grace_s=0)


@pytest.fixture
def app(config, provider):
    return create_app(config, ProviderRegistry([provider]))


@pytest.fixture
def client(app):
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client


def read_events(response):
    return [json.loads(line) for line in response.iter_lines() if line]

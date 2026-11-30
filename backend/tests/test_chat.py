import json
import httpx
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def patch_chat(monkeypatch):
    real_client = httpx.AsyncClient

    def handler(request):
        assert request.url.path == "/api/chat"

        payload = json.loads(request.content)

        assert payload["stream"] is True
        assert payload["model"] == "logos-reasoning:latest"

        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/x-ndjson"
            },
            content=(
                '{"message":{"content":"Hello"},'
                '"done":false}\n'
                '{"message":{"content":"World"},'
                '"done":true}\n'
            )
        )

    def mock_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    async def mock_get_tags():
        return {
            "models": [
                {"name": "logos-reasoning:latest"}
            ]
        }

    monkeypatch.setattr(httpx, "AsyncClient", mock_client)
    monkeypatch.setattr(
        "backend.main.get_tags",
        mock_get_tags
    )


def test_chat_success(client: TestClient):
    response = client.post(
        "/api/chat",
        json={
            "messages": [
                {"role": "user", "content": "hi"}
            ]
        }
    )

    assert response.status_code == 200
    assert "application/x-ndjson" in response.headers[
        "content-type"
    ]

    lines = [
        json.loads(line)
        for line in response.iter_lines()
    ]

    assert lines[0]["message"]["content"] == "Hello"
    assert lines[1]["message"]["content"] == "World"
    assert lines[1]["done"] is True


def test_chat_invalid_model(client: TestClient):
    response = client.post(
        "/api/chat",
        json={
            "model": "unknown",
            "messages": [
                {"role": "user", "content": "hi"}
            ]
        }
    )

    assert response.status_code == 400
    assert "Model unknown not available" in (
        response.json()["detail"]
    )
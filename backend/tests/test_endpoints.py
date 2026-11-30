import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.main import app

@pytest.fixture
def client():
    return TestClient(app)

# Mock Ollama response for /api/models
MOCK_MODELS = {"models": [
    {"name": "llama2", "details": {"type": "chat"}},
    {"name": "gpt4", "details": {"type": "chat"}},
]}

# Patch httpx.AsyncClient to return mock data
class MockAsyncClient:
    def __init__(self, *_, **__):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, exc_type, exc, tb):
        return False
    async def get(self, url):
        class MockResponse:
            def raise_for_status(self):
                pass
            def json(self):
                return MOCK_MODELS
        return MockResponse()

@pytest.fixture(autouse=True)
def mock_ollama(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", MockAsyncClient)

def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

def test_models(client):
    resp = client.get("/api/models")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert len(resp.json()["models"]) == 2
    assert resp.json()["models"][0]["name"] == "llama2"

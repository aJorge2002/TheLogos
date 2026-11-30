import httpx
import pytest
from fastapi.testclient import TestClient
from backend.main import app

# Fixture to create client
@pytest.fixture

def client():
    return TestClient(app)

# Mock client that raises error
class BadClient:
    def __init__(self, *_ , **__):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, exc_type, exc, tb):
        return False
    async def get(self, url):
        raise httpx.HTTPError("Connection error")

@pytest.fixture(autouse=True)
def mock_bad_ollama(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", BadClient)


def test_health_unavailable(client):
    resp = client.get("/api/health")
    assert resp.status_code == 503
    assert "Connection error" in resp.json()["detail"]

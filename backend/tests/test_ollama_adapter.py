import httpx
import pytest
from fastapi.testclient import TestClient
from backend.main import app

# Mock client that raises connection error
class BadConnectClient:
    def __init__(self, *_ , **__):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, exc_type, exc, tb):
        return False
    async def get(self, url):
        raise httpx.ConnectError("Connection error")

# Mock client that raises timeout
class BadTimeoutClient:
    def __init__(self, *_ , **__):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, exc_type, exc, tb):
        return False
    async def get(self, url):
        raise httpx.ReadTimeout("Timeout error")

# Mock client that returns invalid JSON
class BadJSONClient:
    def __init__(self, *_ , **__):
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
                raise ValueError("Invalid JSON")
        return MockResponse()

# Mock client missing models key
class MissingModelsClient:
    def __init__(self, *_ , **__):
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
                return {"no_models": []}
        return MockResponse()

@pytest.fixture
def client():
    return TestClient(app)

# Fixtures to patch httpx.AsyncClient
@pytest.fixture
def patch_bad_connect(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", BadConnectClient)
    yield

# Tests for health
def test_health_connection_failure(client, patch_bad_connect):
    resp = client.get("/api/health")
    assert resp.status_code == 503
    assert "Connection error" in resp.json()["detail"]

# Patch for timeout
@pytest.fixture
def patch_timeout(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", BadTimeoutClient)
    yield

def test_health_timeout(client, patch_timeout):
    resp = client.get("/api/health")
    assert resp.status_code == 503
    assert "Timeout error" in resp.json()["detail"]

# Patch for invalid JSON
@pytest.fixture
def patch_bad_json(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", BadJSONClient)
    yield

def test_health_invalid_json(client, patch_bad_json):
    resp = client.get("/api/health")
    assert resp.status_code == 502
    assert "Invalid JSON" in resp.json()["detail"]

# Patch for missing models key
@pytest.fixture
def patch_missing_models(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", MissingModelsClient)
    yield

def test_health_missing_models(client, patch_missing_models):
    resp = client.get("/api/health")
    assert resp.status_code == 502
    assert "Invalid upstream response" in resp.json()["detail"]

# For models endpoint similar tests
# Mock normal data
class NormalClient:
    def __init__(self, *_ , **__):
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
                return {"models": [{"name": "test", "details": {}}]}
        return MockResponse()

@pytest.fixture
def patch_normal(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", NormalClient)
    yield

def test_models_success(client, patch_normal):
    resp = client.get("/api/models")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert len(resp.json()["models"]) == 1
    assert resp.json()["models"][0]["name"] == "test"

# For invalid JSON
@pytest.fixture
def patch_invalid_json_models(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", BadJSONClient)
    yield

def test_models_invalid_json(client, patch_invalid_json_models):
    resp = client.get("/api/models")
    assert resp.status_code == 502
    assert "Invalid JSON" in resp.json()["detail"]

# For missing models key
@pytest.fixture
def patch_missing_models_models(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", MissingModelsClient)
    yield

def test_models_missing_models(client, patch_missing_models_models):
    resp = client.get("/api/models")
    assert resp.status_code == 502
    assert "Invalid upstream response" in resp.json()["detail"]

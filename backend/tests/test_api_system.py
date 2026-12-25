"""System endpoints: health, models, status, settings, security boundaries."""

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.mnemosyne.store import SCHEMA_VERSION
from backend.nous import ProviderRegistry, ProviderUnavailable
from backend.tests.conftest import FakeProvider


def make_client(config, *providers):
    return TestClient(create_app(config, ProviderRegistry(list(providers))), base_url="http://127.0.0.1")


def test_health_reports_when_the_server_started(client):
    import time

    started = client.get("/api/health").json()["started_at"]
    assert time.time() - 60 < started <= time.time()


def test_health_is_independent_of_providers(config):
    down = FakeProvider(list_error=ProviderUnavailable("Cannot reach Ollama"))
    with make_client(config, down) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["version"]


def test_models(client):
    response = client.get("/api/models")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert [m["name"] for m in body["models"]] == ["logos-reasoning:latest", "qwen3:8b"]
    assert body["models"][0]["id"] == "ollama/logos-reasoning:latest"
    assert body["models"][0]["provider_label"] == "Ollama"
    assert body["models"][0]["local"] is True


def test_models_when_only_provider_is_down(config):
    down = FakeProvider(list_error=ProviderUnavailable("Cannot reach Ollama: Connection error"))
    with make_client(config, down) as client:
        response = client.get("/api/models")
    assert response.status_code == 503
    assert response.json()["status"] == 503
    assert "Connection error" in response.json()["detail"]


def test_models_partial_when_one_of_two_providers_is_down(config):
    down = FakeProvider("openai", "Cloud", list_error=ProviderUnavailable("offline"))
    with make_client(config, FakeProvider(), down) as client:
        body = client.get("/api/models").json()
    assert body["status"] == "partial"
    assert len(body["models"]) == 2
    assert body["errors"] == [{"provider": "openai", "detail": "offline", "status": 503}]


def test_status_ok(client):
    body = client.get("/api/status").json()
    assert body["status"] == "ok"
    assert body["backend"]["status"] == "ok"
    assert body["backend"]["host"] == "127.0.0.1"
    assert body["providers"][0]["reachable"] is True
    assert body["providers"][0]["model_count"] == 2
    assert body["storage"]["status"] == "ok"
    assert body["storage"]["schema_version"] == SCHEMA_VERSION
    assert body["default_provider"] == "ollama"
    assert body["settings"]["context_max_messages"] == 60


def test_status_degraded_when_provider_down(config):
    down = FakeProvider(list_error=ProviderUnavailable("Cannot reach Ollama"))
    with make_client(config, down) as client:
        body = client.get("/api/status").json()
    assert body["status"] == "degraded"
    assert body["providers"][0]["reachable"] is False
    assert "Cannot reach Ollama" in body["providers"][0]["detail"]


def test_settings_defaults_and_update(client):
    defaults = client.get("/api/settings").json()
    assert defaults["context_max_messages"] == 60
    assert defaults["temperature"] is None
    assert "The Logos" in defaults["system_prompt"]

    response = client.patch(
        "/api/settings",
        json={"default_model": "qwen3:8b", "temperature": 0.3, "num_ctx": 8192, "context_max_messages": 6},
    )
    assert response.status_code == 200
    assert response.json()["temperature"] == 0.3

    again = client.get("/api/settings").json()
    assert again["default_model"] == "qwen3:8b"
    assert again["num_ctx"] == 8192
    assert again["context_max_messages"] == 6
    assert again["system_prompt"] == defaults["system_prompt"]

    reset = client.patch("/api/settings", json={"temperature": None, "system_prompt": None}).json()
    assert reset["temperature"] is None
    assert reset["system_prompt"] == defaults["system_prompt"]


def test_settings_validation_error_is_structured(client):
    response = client.patch("/api/settings", json={"temperature": 9})
    assert response.status_code == 422
    body = response.json()
    assert body["status"] == 422
    assert "temperature" in body["detail"]


def test_settings_rejects_unknown_provider(client):
    response = client.patch("/api/settings", json={"default_provider": "nope"})
    assert response.status_code == 400
    assert "nope" in response.json()["detail"]


def test_settings_persist_across_restart(config):
    with make_client(config, FakeProvider()) as client:
        client.patch("/api/settings", json={"context_max_messages": 4})
    with make_client(config, FakeProvider()) as client:
        assert client.get("/api/settings").json()["context_max_messages"] == 4


def test_rejects_non_local_host_header(app):
    with TestClient(app, base_url="http://evil.example.com") as client:
        assert client.get("/api/health").status_code == 400


def test_unknown_route_is_structured_404(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found", "status": 404}


def test_root_without_frontend_build(client):
    assert "Frontend not built" in client.get("/").json()["detail"]


def test_serves_frontend_when_built(tmp_path, provider):
    from backend.config import AppConfig

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>The Logos</title>", encoding="utf-8")
    config = AppConfig(data_dir=tmp_path / "data", frontend_dist=dist)
    with make_client(config, provider) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "The Logos" in response.text
        assert client.get("/api/health").json()["status"] == "ok"

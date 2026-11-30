"""Configuration: secure defaults and explicit opt-in for external providers."""

import os
from pathlib import Path

from backend.app import build_registry
from backend.config import AppConfig, load_dotenv


def test_defaults_are_local():
    config = AppConfig.from_env({})
    assert config.host == "127.0.0.1"
    assert config.port == 8000
    assert config.ollama_url == "http://127.0.0.1:11434"
    assert config.openai_base_url is None
    assert config.db_path.name == "logos.db"


def test_only_ollama_registered_by_default():
    registry = build_registry(AppConfig.from_env({}))
    assert [p.id for p in registry.all()] == ["ollama"]


def test_openai_compatible_provider_requires_explicit_configuration(tmp_path):
    config = AppConfig.from_env(
        {
            "LOGOS_OPENAI_BASE_URL": "https://api.example.com/v1",
            "LOGOS_OPENAI_API_KEY": "sk-secret",
            "LOGOS_OPENAI_LABEL": "Example Cloud",
            "LOGOS_DATA_DIR": str(tmp_path),
        }
    )
    registry = build_registry(config)
    assert [p.id for p in registry.all()] == ["ollama", "openai"]
    assert registry.get("openai").label == "Example Cloud"
    assert registry.get("openai").local is False
    assert "sk-secret" not in repr(config)
    assert config.data_dir == Path(tmp_path)


def test_api_key_alone_does_not_enable_provider():
    config = AppConfig.from_env({"LOGOS_OPENAI_API_KEY": "sk-secret"})
    assert config.openai_base_url is None
    assert config.openai_api_key is None


def test_env_overrides():
    config = AppConfig.from_env(
        {"LOGOS_PORT": "8123", "OLLAMA_URL": "http://localhost:9999", "LOGOS_ALLOWED_HOSTS": "a, b"}
    )
    assert config.port == 8123
    assert config.ollama_url == "http://localhost:9999"
    assert config.allowed_hosts == ("a", "b")


def test_load_dotenv_does_not_override_existing(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nLOGOS_TEST_A=from_file\nLOGOS_TEST_B='quoted'\n", encoding="utf-8")
    monkeypatch.setenv("LOGOS_TEST_A", "from_env")
    monkeypatch.delenv("LOGOS_TEST_B", raising=False)
    load_dotenv(env_file)
    assert os.environ["LOGOS_TEST_A"] == "from_env"
    assert os.environ["LOGOS_TEST_B"] == "quoted"
    monkeypatch.delenv("LOGOS_TEST_B")

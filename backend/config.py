"""Trusted backend configuration, read from environment variables.

Secrets (API keys) are only ever read from the environment or a local, git-ignored
``.env`` file. They are never stored in SQLite or returned by the API.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class AppConfig:
    data_dir: Path = PROJECT_ROOT / "data"
    host: str = "127.0.0.1"
    port: int = 8000
    ollama_url: str = "http://127.0.0.1:11434"
    request_timeout: float = 300.0
    # Optional OpenAI-compatible provider. Disabled unless a base URL is configured.
    openai_base_url: str | None = None
    openai_api_key: str | None = field(default=None, repr=False)
    openai_label: str = "OpenAI-compatible"
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    frontend_dist: Path | None = PROJECT_ROOT / "frontend" / "dist"
    image_model: str = "z-image-turbo-int8-ov"  # folder in data/models: creates images
    image_edit_model: str = "juggernaut-xl-v9-int8-ov"  # edits regions (inpainting)
    embed_model: str = "qwen3-embedding:0.6b"  # Ollama embedding model for knowledge search
    keep_alive: str = "30m"  # how long Ollama keeps the chat model in memory after a reply (its own default: 5m)
    preload: bool = True  # load the chat model when the chat is opened, not when the first message is sent
    chat_grace_s: float = 8.0  # background work waits this long after a chat reply (backend/nous/priority.py)
    max_steps: int = 32  # model calls with tools one reply may take (backend/praxis/limits.py)
    max_reply_s: float = 900.0  # working time one reply may take before it is answered with what there is
    knowledge_sync_s: float = 300.0  # how often vault edits are picked up (0: only on demand)
    image_device: str = "GPU"
    # Phone access (off by default): listen on the home network, behind a passcode. backend/phone.py
    phone_access: bool = False
    phone_passcode: str | None = field(default=None, repr=False)
    # Agora's Web Studio saves every website here, one folder per business. None: <data_dir>/websites
    # (tests); from_env uses LOGOS_SITES_DIR or Documents\Logos Websites.
    sites_dir: Path | None = None
    edge_path: str | None = None  # Microsoft Edge for site previews (found automatically when unset)

    def __post_init__(self) -> None:
        if self.phone_access and len((self.phone_passcode or "").strip()) < 6:
            raise ValueError("Phone access needs a passcode of at least 6 characters in LOGOS_PHONE_PASSCODE (run phone-access.ps1)")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "logos.db"

    @property
    def websites_dir(self) -> Path:
        return (self.sites_dir or self.data_dir / "websites").expanduser().resolve()

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "AppConfig":
        env = os.environ if env is None else env

        def get(name: str) -> str | None:
            value = env.get(name, "").strip()
            return value or None

        kwargs: dict = {}
        if data_dir := get("LOGOS_DATA_DIR"):
            kwargs["data_dir"] = Path(data_dir).expanduser()
        if host := get("LOGOS_HOST"):
            kwargs["host"] = host
        if port := get("LOGOS_PORT"):
            kwargs["port"] = int(port)
        if ollama := get("OLLAMA_URL"):
            kwargs["ollama_url"] = ollama
        if timeout := get("LOGOS_REQUEST_TIMEOUT"):
            kwargs["request_timeout"] = float(timeout)
        if keep_alive := get("LOGOS_KEEP_ALIVE"):
            kwargs["keep_alive"] = keep_alive
        if preload := get("LOGOS_PRELOAD"):
            kwargs["preload"] = preload.lower() in ("1", "true", "yes", "on")
        if steps := get("LOGOS_MAX_STEPS"):
            kwargs["max_steps"] = max(1, int(steps))
        if seconds := get("LOGOS_MAX_REPLY_SECONDS"):
            kwargs["max_reply_s"] = max(1.0, float(seconds))
        if base := get("LOGOS_OPENAI_BASE_URL"):
            kwargs["openai_base_url"] = base
            kwargs["openai_api_key"] = get("LOGOS_OPENAI_API_KEY")
            kwargs["openai_label"] = get("LOGOS_OPENAI_LABEL") or cls.openai_label
        if image_model := get("LOGOS_IMAGE_MODEL"):
            kwargs["image_model"] = image_model
        if embed_model := get("LOGOS_EMBED_MODEL"):
            kwargs["embed_model"] = embed_model
        if image_edit_model := get("LOGOS_IMAGE_EDIT_MODEL"):
            kwargs["image_edit_model"] = image_edit_model
        if image_device := get("LOGOS_IMAGE_DEVICE"):
            kwargs["image_device"] = image_device
        if (get("LOGOS_PHONE_ACCESS") or "").lower() in ("1", "true", "yes", "on"):
            kwargs["phone_access"] = True
            kwargs["phone_passcode"] = get("LOGOS_PHONE_PASSCODE")
        kwargs["sites_dir"] = Path(get("LOGOS_SITES_DIR") or Path.home() / "Documents" / "Logos Websites").expanduser()
        if edge := get("LOGOS_EDGE_PATH"):
            kwargs["edge_path"] = edge
        if hosts := get("LOGOS_ALLOWED_HOSTS"):
            kwargs["allowed_hosts"] = tuple(h.strip() for h in hosts.split(",") if h.strip())
        return cls(**kwargs)


def load_dotenv(path: Path = PROJECT_ROOT / ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines). Existing environment variables win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value

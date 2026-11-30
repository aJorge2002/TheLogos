# Architecture Overview

The backend is a FastAPI application written in Python 3.12. It exposes two public API routes:

* `GET /api/health` – returns JSON `{"status": "ok"}`.
* `GET /api/models` – proxies to the local Ollama service (`http://127.0.0.1:11434/api/tags`) and returns the list of available models.

The code lives under `backend/`. Pydantic models define request/response schemas. HTTPX is used for async requests to Ollama. Tests use `httpx.MockTransport` to avoid hitting the real Ollama server.

Security: the server binds only to localhost and does not expose any ports externally.

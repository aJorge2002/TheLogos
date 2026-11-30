# Decisions

* **Python 3.12** – chosen for its latest language features and compatibility with FastAPI.
* **FastAPI** – asynchronous, type‑safe, and well‑suited for rapid API development.
* **uv** – lightweight dependency resolver for reproducible installs.
* **HTTPX** – async HTTP client used to communicate with the Ollama server.
* **Pydantic** – for schema validation and serialization.
* **Pytest + httpx** – provide deterministic tests without external network calls.

All decisions aim to keep the codebase simple, testable, and secure.

# Project Conventions

- All code lives in the project root.
- The backend is the sole entry point; the frontend will be added later.
- Use Python 3.12 and uvicorn for the server.
- SQLite is the single source of truth; currently omitted for this milestone.
- All external services (Ollama) are accessed via a trusted backend configuration.
- Security boundaries: the server binds to 127.0.0.1:8000 and does not expose any port to the network.
- Typed API schemas use Pydantic models.
- Structured errors are returned as JSON with `detail` and `status` fields.
- Testing uses Pytest and HTTPX; tests are located under `backend/tests`.
- Development workflow: write tests → implement minimal change → run tests → commit.

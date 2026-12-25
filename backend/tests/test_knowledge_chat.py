"""Knowledge in conversations: automatic passages, citations, memories, note tools, the API."""

import httpx
import pytest

from backend.nous import ToolCall
from backend.nous.ollama import OllamaProvider
from backend.praxis import Permissions, decide, default_tools
from backend.tests.conftest import read_events
from backend.tests.test_knowledge import fake_embed

TOOLS = {tool.name: tool for tool in default_tools()}


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "Second Brain"
    (root / "Projects").mkdir(parents=True)
    (root / "Projects" / "Bakery.md").write_text(
        "# Bakery website\n\nAna's bakery wants a one-page site with opening hours and a menu. Budget 900 euros.",
        encoding="utf-8",
    )
    return root


@pytest.fixture
def knowing(app, client, vault):
    app.state.knowledge.embedder = fake_embed
    response = client.put("/api/knowledge/settings", json={"vaults": [{"path": str(vault), "write": True}]})
    assert response.status_code == 200
    assert client.post("/api/knowledge/sync").json()["added"] == 1
    return app


def system_prompt(provider):
    return provider.calls[-1]["messages"][0].content


def request(provider):
    """The latest request as the model gets it: passages go with it, so the system prompt never changes."""
    return next(m.content for m in reversed(provider.calls[-1]["messages"]) if m.role == "user")


def test_related_passages_are_added_and_cited(client, provider, knowing):
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "Ana's bakery wants a one-page website with opening hours and a menu. What was the budget?"}))
    prompt = request(provider)
    assert "[1] Obsidian (Second Brain): Projects/Bakery.md › Bakery website" in prompt and "900 euros" in prompt
    final = events[-1]["message"]
    assert final["citations"][0]["n"] == 1
    assert final["citations"][0]["url"] == "obsidian://open?vault=Second%20Brain&file=Projects/Bakery.md"
    stored = client.get(f"/api/conversations/{cid}").json()["messages"][-1]
    assert stored["citations"] == final["citations"]


def test_passages_never_crowd_out_the_request(client, provider, knowing, monkeypatch):
    async def much(query):
        return [{**(await knowing.state.knowledge.search("bakery"))[0], "text": "long " * 1500}]

    monkeypatch.setattr(knowing.state.knowledge, "relevant", much)
    client.patch("/api/settings", json={"num_ctx": 4096})
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "What was the budget?"}))
    assert request(provider) == "What was the budget?"
    assert not events[-1]["message"].get("citations")


def test_unrelated_messages_get_no_passages(client, provider, knowing):
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "hello there"}))
    assert "Passages from the user's own knowledge" not in request(provider)
    assert not events[-1]["message"].get("citations")


def test_approved_memories_are_part_of_every_chat(client, provider):
    memory = client.post("/api/memories", json={"text": "The business is called Solwise"}).json()
    cid = client.post("/api/conversations").json()["id"]
    read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "hi"}))
    assert "- The business is called Solwise" in system_prompt(provider)
    assert client.patch(f"/api/memories/{memory['id']}", json={"text": "Solwise Studio"}).json()["text"] == "Solwise Studio"
    assert client.delete(f"/api/memories/{memory['id']}").status_code == 204
    assert client.get("/api/memories").json() == []
    assert client.delete(f"/api/memories/{memory['id']}").status_code == 404


def test_search_tool_continues_the_numbering(client, provider, knowing):
    provider.script = [
        {"tool_calls": [ToolCall("c1", "search_knowledge", {"query": "bakery menu"})]},
        {"chunks": ["The site needs a menu [2]."]},
    ]
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "Ana's bakery wants a one-page site with opening hours and a menu: what else?"}))
    assert "search_knowledge" in events[0]["tools"]
    result = next(e for e in events if e["type"] == "tool_result")["message"]["content"]
    assert result.startswith("Passages from the user's own knowledge") and "[2] Obsidian" in result
    assert [c["n"] for c in events[-1]["message"]["citations"]] == [1, 2]


def test_remembering_and_writing_notes_ask_first():
    assert decide(TOOLS["remember"], Permissions(), tainted=False).mode == "ask"
    assert decide(TOOLS["write_note"], Permissions(), tainted=False).mode == "ask"
    allowed = Permissions(tool_modes={"write_note": "allow"})
    from backend.praxis.safeguards import assess

    danger = assess("write_note", {"path": "a.md", "content": "x", "mode": "replace"}, None)
    assert danger and decide(TOOLS["write_note"], allowed, tainted=False, danger=danger).mode == "ask"


@pytest.mark.anyio
async def test_notes_are_written_only_inside_the_logos_folder(knowing, vault):
    from backend.praxis import FileSandbox, ToolContext, ToolError

    context = ToolContext(sandbox=FileSandbox([]), knowledge=knowing.state.knowledge)
    write = TOOLS["write_note"].run
    assert "Wrote Second Brain/Logos/Plans/Week 49.md" in await write({"path": "Plans/Week 49", "content": "# Week 49\n\n- Call Ana"}, context)
    assert (vault / "Logos" / "Plans" / "Week 49.md").read_text(encoding="utf-8").startswith("# Week 49")
    await write({"path": "Logos/Plans/Week 49.md", "content": "- Send quote", "mode": "append"}, context)
    assert "Send quote" in (vault / "Logos" / "Plans" / "Week 49.md").read_text(encoding="utf-8")
    for bad in ("../Projects/Bakery.md", "C:/Windows/x.md", "..\\..\\x.md"):
        with pytest.raises(ToolError):
            await write({"path": bad, "content": "x"}, context)
    with pytest.raises(ToolError, match="already exists"):
        await write({"path": "Plans/Week 49.md", "content": "again"}, context)
    assert (vault / "Projects" / "Bakery.md").read_text(encoding="utf-8").startswith("# Bakery")  # untouched
    found = await knowing.state.knowledge.search("Call Ana")
    assert any(p["ref"] == "Logos/Plans/Week 49.md" for p in found)  # searchable right away

    knowing.state.knowledge.save_settings({"vaults": [{"name": "Second Brain", "path": str(vault), "write": False}]})
    with pytest.raises(ToolError, match="turned off"):
        await write({"path": "x.md", "content": "x"}, context)


@pytest.mark.anyio
async def test_reading_notes_stays_inside_the_vault(knowing, vault):
    from backend.praxis import FileSandbox, ToolContext, ToolError

    context = ToolContext(sandbox=FileSandbox([]), knowledge=knowing.state.knowledge)
    listing = await TOOLS["list_notes"].run({}, context)
    assert "Projects/Bakery.md" in listing
    note = await TOOLS["read_note"].run({"path": "Projects/Bakery"}, context)
    assert "Budget 900 euros" in note
    with pytest.raises(ToolError):
        await TOOLS["read_note"].run({"path": "../../secret.md"}, context)


def test_vault_settings_are_validated(client, tmp_path):
    assert client.put("/api/knowledge/settings", json={"vaults": [{"path": str(tmp_path / "nope")}]}).status_code == 422
    twice = {"vaults": [{"path": str(tmp_path)}, {"path": str(tmp_path)}]}
    assert client.put("/api/knowledge/settings", json=twice).status_code == 422
    status = client.get("/api/knowledge").json()
    assert status["vaults"] == [] and status["model"] == "qwen3-embedding:0.6b"


def test_detected_vaults_come_from_obsidians_own_config(client, tmp_path, monkeypatch, vault):
    config = tmp_path / "appdata" / "obsidian"
    config.mkdir(parents=True)
    (config / "obsidian.json").write_text('{"vaults": {"a": {"path": "%s"}, "b": {"path": "C:/gone"}}}' % str(vault).replace("\\", "/"), encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    assert client.get("/api/knowledge/vaults/detected").json() == [{"name": "Second Brain", "path": str(vault)}]


def test_incognito_chats_cannot_remember_or_write_notes(client, knowing):
    session = client.post("/api/incognito").json()
    tools = read_events(client.post(f"/api/incognito/{session['id']}/messages", json={"content": "hi"}))[0]["tools"]
    assert "search_knowledge" in tools and "read_note" in tools
    assert "remember" not in tools and "write_note" not in tools


@pytest.mark.anyio
async def test_ollama_embeddings_and_embedding_models_are_not_chat_models():
    def handler(request):
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[0.1, 0.2], [0.3, 0.4]]})
        return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}, {"name": "qwen3-embedding:0.6b"}]})

    provider = OllamaProvider("http://127.0.0.1:11434", transport=httpx.MockTransport(handler))
    assert await provider.embed("qwen3-embedding:0.6b", ["a", "b"]) == [[0.1, 0.2], [0.3, 0.4]]
    assert [m.name for m in await provider.list_models()] == ["qwen3:8b"]

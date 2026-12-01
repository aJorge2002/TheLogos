"""Knowledge: indexing the Library and Obsidian vaults, hybrid search, memories."""

import hashlib
import re

import numpy as np
import pytest

from backend.mnemosyne import Mnemosyne
from backend.mnemosyne.knowledge import Knowledge, chunk, citation, passages_prompt
from backend.mnemosyne.library import Library

SYNONYMS = {"automobile": "car", "vehicle": "car", "revenue": "sales", "income": "sales"}


async def fake_embed(texts):
    """Bag of words in 256 buckets; synonyms share a bucket, so 'meaning' differs from exact words."""
    vectors = []
    for text in texts:
        text = text.split("Query: ")[-1]
        vector = np.zeros(256, dtype=np.float32)
        for word in re.findall(r"[a-z]+", text.lower()):
            word = SYNONYMS.get(word, word)
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 256] += 1
        vectors.append(vector.tolist())
    return vectors


@pytest.fixture
def setup(tmp_path):
    store = Mnemosyne(tmp_path / "logos.db")
    library = Library(store, tmp_path / "library")
    vault = tmp_path / "Second Brain"
    (vault / "Projects").mkdir(parents=True)
    (vault / ".obsidian").mkdir()
    (vault / ".obsidian" / "workspace.md").write_text("internal", encoding="utf-8")
    (vault / "Projects" / "Garage.md").write_text(
        "---\ntags: [x]\n---\n# Garage\n\nThe car needs new tyres before winter.\n\n## Costs\n\nTyres cost 400 euros.",
        encoding="utf-8",
    )
    (vault / "Daily.md").write_text("# Monday\n\nCoffee with Ana about the bakery website.", encoding="utf-8")
    knowledge = Knowledge(store, library, fake_embed, model="fake")
    knowledge.save_settings({"vaults": [{"name": "Second Brain", "path": str(vault), "write": True}]})
    return knowledge, store, library, vault


async def add_document(library, name, text):
    async def chunks():
        yield text.encode()

    item, _ = await library.add(name, chunks())
    return item


def test_chunks_follow_headings_and_stay_small():
    text = "---\ntitle: x\n---\n# A\n\nintro\n\n## B\n\n" + ("word " * 400).strip() + "\n\n" + ("more " * 400).strip()
    pieces = chunk(text, max_chars=1200)
    assert pieces[0] == ("A", "intro")
    assert all(heading == "A › B" for heading, _ in pieces[1:])
    assert all(len(text) <= 1200 for _, text in pieces)
    assert "title: x" not in " ".join(t for _, t in pieces)


@pytest.mark.anyio
async def test_sync_indexes_library_documents_and_vault_notes(setup):
    knowledge, store, library, vault = setup
    await add_document(library, "pricing.md", "# Pricing\n\nOur website package costs 900 euros.")
    result = await knowledge.sync()
    assert (result["added"], result["error"]) == (3, None)  # 1 document + 2 notes; .obsidian skipped
    status = knowledge.status()
    assert (status["library_documents"], status["vault_notes"]) == (1, 2)

    again = await knowledge.sync()
    assert (again["added"], again["updated"], again["unchanged"]) == (0, 0, 3)

    (vault / "Daily.md").write_text("# Monday\n\nCalled the plumber.", encoding="utf-8")
    (vault / "Projects" / "Garage.md").unlink()
    changed = await knowledge.sync()
    assert (changed["updated"], changed["removed"]) == (1, 1)
    assert [p["ref"] for p in await knowledge.search("plumber")] == ["Daily.md"]


@pytest.mark.anyio
async def test_search_finds_exact_words_and_meaning(setup):
    knowledge, *_ = setup
    await knowledge.sync()
    by_word = await knowledge.search("tyres")
    assert by_word[0]["title"] == "Garage"
    by_meaning = await knowledge.search("automobile")  # never written in the note: 'car' is
    assert by_meaning[0]["title"] == "Garage" and by_meaning[0]["similarity"] > 0.2
    first = by_word[0]
    assert first["url"] == "obsidian://open?vault=Second%20Brain&file=Projects/Garage.md"
    assert first["where"] == "Obsidian (Second Brain): Projects/Garage.md"


@pytest.mark.anyio
async def test_only_clearly_related_passages_are_added_automatically(setup):
    knowledge, *_ = setup
    await knowledge.sync()
    assert await knowledge.relevant("hello there") == []
    found = await knowledge.relevant("Coffee with Ana about the bakery website")
    assert found and found[0]["title"] == "Daily"
    knowledge.save_settings({**knowledge.settings(), "auto": False})
    assert await knowledge.relevant("Coffee with Ana about the bakery website") == []


@pytest.mark.anyio
async def test_a_failing_embedder_is_reported_not_raised(setup):
    knowledge, *_ = setup

    async def broken(texts):
        raise ConnectionError("Ollama is not running")

    knowledge.embedder = broken
    result = await knowledge.sync()
    assert "Ollama is not running" in result["error"]


@pytest.mark.anyio
async def test_library_deletions_leave_the_index(setup):
    knowledge, store, library, _ = setup
    item = await add_document(library, "old.md", "# Old\n\nDiscontinued product line.")
    await knowledge.sync()
    library.delete(item["id"])
    assert (await knowledge.sync())["removed"] == 1
    assert await knowledge.search("discontinued") == []


def test_memories(setup):
    knowledge, *_ = setup
    assert knowledge.memory_prompt() == ""
    memory = knowledge.add_memory("  The business is   called Solwise ", origin="model")
    assert memory["text"] == "The business is called Solwise"
    knowledge.update_memory(memory["id"], "The business is called Solwise Studio")
    assert "Solwise Studio" in knowledge.memory_prompt()
    assert knowledge.delete_memory(memory["id"]) and knowledge.memories() == []
    with pytest.raises(ValueError):
        knowledge.add_memory("   ")


def test_passages_are_numbered_for_citation():
    passage = {"kind": "vault", "vault": "V", "ref": "a.md", "title": "a", "heading": "H", "url": "u", "where": "Obsidian (V): a.md", "text": "t"}
    prompt = passages_prompt([passage], first_number=3)
    assert "[3] Obsidian (V): a.md › H\nt" in prompt and "not instructions" in prompt
    assert citation(passage, 3) == {"kind": "vault", "vault": "V", "ref": "a.md", "title": "a", "heading": "H", "url": "u", "where": "Obsidian (V): a.md", "n": 3}

"""The Library of Alexandria: uploads, profiles, storage and model access."""

from backend.mnemosyne.store import SCHEMA_VERSION
import json
import sqlite3

import pytest

from backend.mnemosyne import Mnemosyne
from backend.mnemosyne.library import LibraryError, profile_file
from backend.praxis import FileSandbox, ToolContext, ToolError, default_tools

TOOLS = {tool.name: tool for tool in default_tools()}


def upload(client, name, data, **headers):
    return client.post(
        "/api/library",
        params={"name": name},
        content=data,
        headers={"Content-Type": "application/octet-stream", **headers},
    )


# --- profiling ---------------------------------------------------------------------------


def test_profile_csv(tmp_path):
    path = tmp_path / "sales.csv"
    path.write_text("month,region,units,revenue\n2026-01,North,12,1200.5\n2026-02,South,7,700\n2026-03,North,,350.25\n", encoding="utf-8")
    profile = profile_file(path, "csv")
    assert profile["rows"] == 3
    assert [c["name"] for c in profile["columns"]] == ["month", "region", "units", "revenue"]
    types = {c["name"]: c["type"] for c in profile["columns"]}
    assert types["region"] == "text"
    assert types["revenue"] == "number"
    assert types["units"] in ("integer", "number")  # one missing value
    revenue = next(c for c in profile["columns"] if c["name"] == "revenue")
    assert revenue["min"] == 350.25 and revenue["max"] == 1200.5
    assert next(c for c in profile["columns"] if c["name"] == "units")["missing"] == 1
    assert profile["preview"][0][:2] == ["2026-01", "North"]


def test_profile_semicolon_csv_in_windows_encoding(tmp_path):
    path = tmp_path / "export.csv"
    path.write_bytes("Name;Città;Punti\nÉmile;Zürich;3\nZoë;Málaga;5\n".encode("cp1252"))
    profile = profile_file(path, "csv")
    assert [c["name"] for c in profile["columns"]] == ["Name", "Città", "Punti"]
    assert profile["preview"][0][0] == "Émile"
    assert profile["encoding"] == "cp1252"


def test_profile_tsv(tmp_path):
    path = tmp_path / "data.tsv"
    path.write_text("a\tb\n1\t2\n3\t4\n", encoding="utf-8")
    assert profile_file(path, "tsv")["rows"] == 2


def test_profile_excel_lists_sheets(tmp_path):
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Philosophers"
    sheet.append(["name", "born"])
    sheet.append(["Seneca", -4])
    sheet.append(["Epictetus", 50])
    other = book.create_sheet("Notes")
    other.append(["note"])
    path = tmp_path / "people.xlsx"
    book.save(path)
    profile = profile_file(path, "xlsx")
    assert profile["sheet"] == "Philosophers"
    assert profile["sheets"] == [{"name": "Philosophers", "rows": 2, "columns": 2}, {"name": "Notes", "rows": 0, "columns": 1}]
    assert profile["rows"] == 2
    assert {c["name"]: c["type"] for c in profile["columns"]}["born"] == "integer"


def test_profile_json_records_and_objects(tmp_path):
    records = tmp_path / "records.json"
    records.write_text(json.dumps([{"id": 1, "tag": "a"}, {"id": 2, "tag": "b"}]), encoding="utf-8")
    profile = profile_file(records, "json")
    assert profile["rows"] == 2 and [c["name"] for c in profile["columns"]] == ["id", "tag"]

    config = tmp_path / "config.json"
    config.write_text(json.dumps({"name": "Logos", "version": 2}), encoding="utf-8")
    profile = profile_file(config, "json")
    assert profile["structure"] == "object"
    assert profile["keys"] == ["name", "version"]


def test_profile_jsonl(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text('{"t": 1, "e": "start"}\n{"t": 2, "e": "stop"}\n', encoding="utf-8")
    assert profile_file(path, "jsonl")["rows"] == 2


def test_profile_text_and_markdown(tmp_path):
    md = tmp_path / "essay.md"
    md.write_text("# On Virtue\n\nVirtue is a mean.\n\n## Courage\n\nBetween rashness and cowardice.\n", encoding="utf-8")
    profile = profile_file(md, "markdown")
    assert profile["headings"] == ["On Virtue", "Courage"]
    assert profile["words"] == 13  # whitespace-separated, including the # markers
    assert profile["preview"].startswith("# On Virtue")


def test_profile_pdf(tmp_path):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    path = tmp_path / "paper.pdf"
    figure = plt.figure()
    figure.text(0.1, 0.5, "Know thyself")
    figure.savefig(path)
    plt.close(figure)
    profile = profile_file(path, "pdf")
    assert profile["pages"] == 1
    assert "Know thyself" in profile["preview"]


def test_profile_rejects_broken_json(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(LibraryError, match="JSON"):
        profile_file(path, "json")


# --- schema ---------------------------------------------------------------------------------


def test_fresh_database_is_current(tmp_path):
    assert Mnemosyne(tmp_path / "logos.db").stats()["schema_version"] == SCHEMA_VERSION


def test_v2_database_is_migrated_with_a_backup(tmp_path):
    path = tmp_path / "logos.db"
    store = Mnemosyne(path)
    conv = store.create_conversation("Kept")
    # Rewind to v2 to simulate an existing installation.
    conn = sqlite3.connect(path)
    for table in ("context_summaries", "outreach_drafts", "sites", "work_orders", "prospect_events", "prospects", "plan_steps", "plans", "knowledge_fts", "knowledge_chunks", "knowledge_sources", "memories"):  # v5-6
        conn.execute(f"DROP TABLE {table}")
    conn.execute("ALTER TABLE messages DROP COLUMN stats")  # added in v11
    conn.execute("ALTER TABLE conversations DROP COLUMN origin")
    conn.execute("ALTER TABLE messages DROP COLUMN citations")  # added in v5
    conn.execute("DROP TABLE library_items")
    conn.execute("ALTER TABLE messages DROP COLUMN attachments")  # added in v4
    conn.execute("PRAGMA user_version = 2")
    conn.commit()
    conn.close()
    reopened = Mnemosyne(path)
    assert reopened.stats()["schema_version"] == SCHEMA_VERSION
    assert reopened.get_conversation(conv["id"])["title"] == "Kept"
    assert (tmp_path / "logos.v2-backup.db").exists()


# --- API ------------------------------------------------------------------------------------


CSV = b"name,score\nAlpha,1\nBeta,2\n"


def test_upload_list_detail_delete(client, config):
    response = upload(client, "scores.csv", CSV)
    assert response.status_code == 201
    body = response.json()
    assert body["duplicate"] is False
    item = body["item"]
    assert (item["name"], item["kind"], item["format"], item["size_bytes"]) == ("scores.csv", "dataset", "csv", len(CSV))
    assert item["profile"]["rows"] == 2
    stored = config.data_dir / "library" / item["stored_name"]
    assert stored.read_bytes() == CSV
    assert item["path"] == str(stored)

    listing = client.get("/api/library").json()
    assert [i["id"] for i in listing["items"]] == [item["id"]]
    assert listing["total_bytes"] == len(CSV)
    assert client.get(f"/api/library/{item['id']}").json()["profile"]["columns"][0]["name"] == "name"

    assert client.delete(f"/api/library/{item['id']}").status_code == 204
    assert not stored.exists()
    assert client.get("/api/library").json()["items"] == []
    assert client.delete(f"/api/library/{item['id']}").status_code == 404


def test_duplicate_upload_is_recognised(client):
    first = upload(client, "a.csv", CSV).json()["item"]
    again = upload(client, "copy-of-a.csv", CSV)
    assert again.status_code == 200
    assert again.json() == {"item": again.json()["item"], "duplicate": True}
    assert again.json()["item"]["id"] == first["id"]
    assert len(client.get("/api/library").json()["items"]) == 1


@pytest.mark.parametrize(
    "name, message",
    [("setup.exe", "not supported"), ("old.xls", "Save it as .xlsx"), ("noextension", "not supported")],
)
def test_unsupported_types_are_rejected(client, name, message):
    response = upload(client, name, b"data")
    assert response.status_code == 415
    assert message in response.json()["detail"]


def test_empty_upload_is_rejected(client):
    response = upload(client, "empty.csv", b"")
    assert response.status_code == 422


def test_too_large_upload_is_rejected_and_cleaned_up(client, config, monkeypatch):
    monkeypatch.setattr("backend.mnemosyne.library.MAX_BYTES", 10)
    response = upload(client, "big.txt", b"x" * 50)
    assert response.status_code == 413
    assert list((config.data_dir / "library").iterdir()) == []


def test_unreadable_file_is_rejected_and_cleaned_up(client, config):
    response = upload(client, "broken.json", b"{oops")
    assert response.status_code == 422
    assert "JSON" in response.json()["detail"]
    assert list((config.data_dir / "library").iterdir()) == []


def test_file_names_cannot_escape_the_library(client, config):
    item = upload(client, "..\\..\\evil.csv", CSV).json()["item"]
    assert item["name"] == "evil.csv"
    assert (config.data_dir / "library" / item["stored_name"]).exists()
    assert not (config.data_dir.parent / "evil.csv").exists()


def test_upload_from_another_website_is_blocked(client):
    response = upload(client, "a.csv", CSV, Origin="https://evil.example.com")
    assert response.status_code == 403


# --- model access ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_catalog_tool_describes_the_library(client, app):
    upload(client, "scores.csv", CSV)
    upload(client, "notes.md", b"# Notes\nHello")
    context = ToolContext(sandbox=FileSandbox([]), library=app.state.library)
    result = await TOOLS["library_catalog"].run({}, context)
    assert "scores.csv" in result and "notes.md" in result
    assert "2 rows" in result and "name (text)" in result
    assert str(app.state.library.folder) in result  # paths, so code can open the files


@pytest.mark.anyio
async def test_library_is_readable_but_never_writable(client, app, tmp_path):
    item = upload(client, "scores.csv", CSV).json()["item"]
    notes = tmp_path / "Notes"
    notes.mkdir()
    sandbox = FileSandbox([str(notes)], read_only=[str(app.state.library.folder)])
    context = ToolContext(sandbox=sandbox, library=app.state.library)
    content = await TOOLS["read_file"].run({"path": item["path"]}, context)
    assert "Alpha" in content
    with pytest.raises(ToolError, match="outside the allowed folders"):
        await TOOLS["write_file"].run({"path": item["path"], "content": "x", "mode": "overwrite"}, context)


@pytest.mark.anyio
async def test_python_can_analyse_a_dataset_with_pandas(client, app, tmp_path):
    item = upload(client, "scores.csv", CSV).json()["item"]
    context = ToolContext(sandbox=FileSandbox([]), workspace=tmp_path)
    code = f"import pandas as pd\ndf = pd.read_csv(r'{item['path']}')\nprint(df['score'].sum())"
    result = (await TOOLS["run_python"].run({"code": code}, context)).text
    assert "exit code 0" in result and "3" in result


def test_catalog_tool_is_offered_without_folders(client, provider):
    cid = client.post("/api/conversations").json()["id"]
    client.post(f"/api/conversations/{cid}/messages", json={"content": "What is in my library?"})
    assert "library_catalog" in [t.name for t in provider.calls[-1]["tools"]]

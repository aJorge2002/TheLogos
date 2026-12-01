"""Permissions, tools and audit endpoints."""

from pathlib import Path

from backend.nous import ToolCall
from backend.tests.conftest import read_events


def test_default_permissions(client):
    body = client.get("/api/permissions").json()
    assert {k: body[k] for k in ("tools_enabled", "roots", "tool_modes")} == {"tools_enabled": True, "roots": [], "tool_modes": {}}


def test_tools_list_reflects_permissions(client, tmp_path):
    tools = {t["name"]: t for t in client.get("/api/tools").json()}
    assert tools["current_time"]["offered"] is True
    assert tools["read_file"] == {
        "name": "read_file",
        "description": tools["read_file"]["description"],
        "risk": "read",
        "mode": "allow",
        "needs_folders": True,
        "offered": False,  # no folder allowed yet
    }
    client.patch("/api/permissions", json={"roots": [str(tmp_path)], "tool_modes": {"read_file": "ask"}})
    tools = {t["name"]: t for t in client.get("/api/tools").json()}
    assert tools["read_file"]["offered"] is True
    assert tools["read_file"]["mode"] == "ask"


def test_allow_folder_normalises_and_dedupes(client, tmp_path):
    folder = tmp_path / "Notes"
    folder.mkdir()
    response = client.patch("/api/permissions", json={"roots": [str(folder), str(folder / "." ), str(folder) + "\\"]})
    assert response.status_code == 200
    assert response.json()["roots"] == [str(folder.resolve())]


def test_rejects_bad_folders(client, tmp_path):
    for bad, message in [
        ("relative\\path", "full path"),
        (str(tmp_path / "missing"), "not an existing folder"),
        (Path(tmp_path).anchor, "whole drive"),
    ]:
        response = client.patch("/api/permissions", json={"roots": [bad]})
        assert response.status_code == 422, bad
        assert message in response.json()["detail"]


def test_tool_modes_can_be_reset_to_default(client):
    client.patch("/api/permissions", json={"tool_modes": {"current_time": "deny"}})
    assert client.get("/api/permissions").json()["tool_modes"] == {"current_time": "deny"}
    client.patch("/api/permissions", json={"tool_modes": {"current_time": None}})
    assert client.get("/api/permissions").json()["tool_modes"] == {}


def test_unknown_tool_mode_rejected(client):
    response = client.patch("/api/permissions", json={"tool_modes": {"format_disk": "allow"}})
    assert response.status_code == 422
    assert "format_disk" in response.json()["detail"]


def test_disable_tools(client, provider):
    client.patch("/api/permissions", json={"tools_enabled": False})
    assert not any(t["offered"] for t in client.get("/api/tools").json())


def test_permissions_cannot_be_changed_by_other_websites(client, tmp_path):
    response = client.patch(
        "/api/permissions", json={"roots": [str(tmp_path)]}, headers={"Origin": "https://evil.example.com"}
    )
    assert response.status_code == 403
    assert client.get("/api/permissions").json()["roots"] == []


def test_audit_endpoint(client, provider):
    provider.script = [{"tool_calls": [ToolCall("c1", "current_time", {})]}, {"chunks": ["It is now."]}]
    cid = client.post("/api/conversations").json()["id"]
    read_events(client.post(f"/api/conversations/{cid}/messages", json={"content": "What time is it?"}))
    entries = client.get("/api/audit").json()
    assert len(entries) == 1
    assert entries[0]["tool"] == "current_time"
    assert entries[0]["status"] == "ok"
    assert client.get("/api/audit", params={"before_id": entries[0]["id"]}).json() == []
    assert client.get("/api/audit", params={"limit": 0}).status_code == 422


# --- stage 3 ------------------------------------------------------------------------------


def test_permissions_report_the_workspace(client, config):
    body = client.get("/api/permissions").json()
    assert body["workspace"] == str(config.data_dir / "workspace")
    assert (config.data_dir / "workspace").is_dir()


def test_tools_list_includes_changing_tools_with_safe_defaults(client):
    tools = {t["name"]: t for t in client.get("/api/tools").json()}
    assert (tools["write_file"]["risk"], tools["write_file"]["mode"]) == ("write", "ask")
    assert (tools["run_python"]["risk"], tools["run_python"]["mode"]) == ("execute", "ask")
    assert (tools["run_command"]["risk"], tools["run_command"]["mode"]) == ("execute", "ask")


def test_approval_can_be_remembered_for_the_conversation(client, app):
    broker = app.state.broker
    pending = broker.open(tool="run_python", arguments={}, risk="execute", reason="", tool_call_id="c", conversation_id=5)
    response = client.post(f"/api/approvals/{pending.id}", json={"approve": True, "remember": True})
    assert response.status_code == 200
    assert response.json() == {"id": pending.id, "approved": True, "remembered": True}
    assert broker.granted(5, "run_python")


def test_safeguard_approvals_are_not_remembered(client, app):
    pending = app.state.broker.open(
        tool="run_command", arguments={}, risk="execute", reason="", tool_call_id="c", conversation_id=5, kind="danger"
    )
    response = client.post(f"/api/approvals/{pending.id}", json={"approve": True, "remember": True})
    assert response.json()["remembered"] is False
    assert not app.state.broker.granted(5, "run_command")


def test_deleting_a_conversation_revokes_its_grants(client, app):
    cid = client.post("/api/conversations").json()["id"]
    pending = app.state.broker.open(tool="run_python", arguments={}, risk="execute", reason="", tool_call_id="c", conversation_id=cid)
    client.post(f"/api/approvals/{pending.id}", json={"approve": True, "remember": True})
    client.delete(f"/api/conversations/{cid}")
    assert not app.state.broker.granted(cid, "run_python")

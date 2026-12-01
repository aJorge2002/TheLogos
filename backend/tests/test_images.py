"""Images everywhere: library images, attachments, vision, images made by tools."""

import base64
import io
import json

import httpx
import pytest
from PIL import Image

from backend.mnemosyne.library import LibraryError, profile_file
from backend.nous import ChatMessage, GenerationOptions, OllamaProvider, OpenAICompatibleProvider
from backend.praxis import FileSandbox, ToolContext, default_tools
from backend.tests.conftest import read_events

TOOLS = {tool.name: tool for tool in default_tools()}


def png_bytes(size=(64, 48), color=(180, 155, 106)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def upload(client, name, data):
    return client.post("/api/library", params={"name": name}, content=data, headers={"Content-Type": "application/octet-stream"})


# --- library images -----------------------------------------------------------------------


def test_image_profile(tmp_path):
    path = tmp_path / "logo.png"
    path.write_bytes(png_bytes((640, 480)))
    profile = profile_file(path, "png")
    assert (profile["width"], profile["height"], profile["has_alpha"]) == (640, 480, False)


def test_corrupt_image_is_refused(tmp_path):
    path = tmp_path / "fake.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\nnot really a png")
    with pytest.raises(LibraryError, match="not a readable image"):
        profile_file(path, "png")


@pytest.mark.parametrize("name, hint", [("anim.gif", "PNG or WebP"), ("icon.svg", "scripts"), ("photo.heic", "JPEG")])
def test_unsupported_image_types_get_a_hint(client, name, hint):
    response = upload(client, name, b"x")
    assert response.status_code == 415
    assert hint in response.json()["detail"]


def test_image_upload_and_file_endpoint(client):
    data = png_bytes()
    item = upload(client, "logo.png", data).json()["item"]
    assert (item["kind"], item["format"], item["origin"]) == ("image", "png", "upload")
    response = client.get(f"/api/library/{item['id']}/file")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "inline" in response.headers["content-disposition"]
    assert response.content == data
    download = client.get(f"/api/library/{item['id']}/file", params={"download": 1})
    assert "attachment" in download.headers["content-disposition"]


def test_non_images_are_served_as_downloads(client):
    item = upload(client, "notes.md", b"# hi").json()["item"]
    response = client.get(f"/api/library/{item['id']}/file")
    assert "attachment" in response.headers["content-disposition"]
    assert client.get("/api/library/999/file").status_code == 404


def test_fonts_are_library_items(client):
    from pathlib import Path

    arial = Path("C:/Windows/Fonts/arial.ttf")
    if not arial.exists():
        pytest.skip("needs a Windows system font")
    item = upload(client, "arial.ttf", arial.read_bytes()).json()["item"]
    assert item["kind"] == "font"
    assert item["profile"]["family"] == "Arial"


def test_generated_items_are_marked(app, tmp_path):
    source = tmp_path / "chart.png"
    source.write_bytes(png_bytes())
    item = app.state.library.add_generated(source, "chart.png", {"tool": "run_python"})
    assert (item["origin"], item["meta"]) == ("generated", {"tool": "run_python"})


# --- providers: vision capability and images on the wire ---------------------------------


@pytest.mark.anyio
async def test_ollama_reports_capabilities_once():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content)["model"])
        return httpx.Response(200, json={"capabilities": ["completion", "vision", "tools"]})

    provider = OllamaProvider("http://127.0.0.1:11434", transport=httpx.MockTransport(handler))
    assert await provider.capabilities("mimo") == {"completion", "vision", "tools"}
    assert await provider.capabilities("mimo") == {"completion", "vision", "tools"}
    assert calls == ["mimo"]  # cached


@pytest.mark.anyio
async def test_ollama_capabilities_failure_means_none():
    provider = OllamaProvider("http://127.0.0.1:11434", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert await provider.capabilities("x") == set()


@pytest.mark.anyio
async def test_images_are_sent_in_each_providers_format():
    seen = {}

    def ollama_handler(request):
        seen["ollama"] = json.loads(request.content)["messages"][0]
        return httpx.Response(200, content='{"message":{"content":"a mug"},"done":true}\n')

    def openai_handler(request):
        seen["openai"] = json.loads(request.content)["messages"][0]
        return httpx.Response(200, content='data: {"choices":[{"delta":{"content":"a mug"}}]}\n\ndata: [DONE]\n\n')

    message = [ChatMessage("user", "What is this?", images=("aGVsbG8=",))]
    ollama = OllamaProvider("http://x", transport=httpx.MockTransport(ollama_handler))
    openai = OpenAICompatibleProvider("http://x/v1", transport=httpx.MockTransport(openai_handler))
    [e async for e in ollama.stream_chat("m", message, GenerationOptions())]
    [e async for e in openai.stream_chat("m", message, GenerationOptions())]
    assert seen["ollama"] == {"role": "user", "content": "What is this?", "images": ["aGVsbG8="]}
    assert seen["openai"]["content"] == [
        {"type": "text", "text": "What is this?"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,aGVsbG8="}},
    ]


# --- attachments in conversations ------------------------------------------------------------


def send(client, cid, **body):
    return client.post(f"/api/conversations/{cid}/messages", json=body)


def test_attachments_reach_a_vision_model_as_images(client, provider):
    provider.capability_set = {"vision", "tools"}
    item = upload(client, "reference.png", png_bytes((2000, 1000))).json()["item"]
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(send(client, cid, content="Describe this image", attachments=[item["id"]]))

    assert events[0]["user_message"]["attachments"] == [{"id": item["id"], "name": "reference.png", "kind": "image", "format": "png"}]
    last_user = [m for m in provider.calls[-1]["messages"] if m.role == "user"][-1]
    assert len(last_user.images) == 1
    sent = Image.open(io.BytesIO(base64.b64decode(last_user.images[0])))
    assert max(sent.size) <= 1024  # downscaled before sending
    assert "reference.png" in last_user.content  # and named, with its library id
    stored = client.get(f"/api/conversations/{cid}").json()["messages"][0]
    assert stored["attachments"][0]["id"] == item["id"]


def test_models_without_vision_get_a_note_instead(client, provider):
    provider.capability_set = {"tools"}
    item = upload(client, "reference.png", png_bytes()).json()["item"]
    cid = client.post("/api/conversations").json()["id"]
    read_events(send(client, cid, content="Use this as a reference", attachments=[item["id"]]))
    last_user = [m for m in provider.calls[-1]["messages"] if m.role == "user"][-1]
    assert last_user.images == ()
    assert f"library item {item['id']}" in last_user.content
    assert "cannot see images" in last_user.content


def test_only_the_latest_images_are_sent(client, provider):
    provider.capability_set = {"vision"}
    first = upload(client, "a.png", png_bytes(color=(1, 2, 3))).json()["item"]
    second = upload(client, "b.png", png_bytes(color=(4, 5, 6))).json()["item"]
    cid = client.post("/api/conversations").json()["id"]
    read_events(send(client, cid, content="first", attachments=[first["id"]]))
    read_events(send(client, cid, content="second", attachments=[second["id"]]))
    with_images = [m for m in provider.calls[-1]["messages"] if m.images]
    assert len(with_images) == 1 and "b.png" in with_images[0].content


def test_unknown_attachment_is_rejected(client):
    cid = client.post("/api/conversations").json()["id"]
    response = send(client, cid, content="hi", attachments=[4242])
    assert response.status_code == 422
    assert "4242" in response.json()["detail"]


def test_attachment_only_message_is_allowed(client, provider):
    item = upload(client, "a.png", png_bytes()).json()["item"]
    cid = client.post("/api/conversations").json()["id"]
    assert send(client, cid, content="", attachments=[item["id"]]).status_code == 200


# --- images made by code land in the library ---------------------------------------------------


@pytest.mark.anyio
async def test_charts_made_by_python_are_saved_and_attached(app, tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    context = ToolContext(sandbox=FileSandbox([]), workspace=workspace, library=app.state.library)
    code = (
        "import matplotlib.pyplot as plt\n"
        "plt.plot([1, 2, 3], [2, 4, 3])\n"
        "plt.title('Revenue')\n"
        "plt.savefig('revenue.png')\n"
        "print('saved')\n"
    )
    result = await TOOLS["run_python"].run({"code": code}, context)
    assert result.attachments and result.attachments[0]["name"] == "revenue.png"
    assert "Saved revenue.png to the Library" in result.text
    item = app.state.library.get(result.attachments[0]["id"])
    assert (item["kind"], item["origin"], item["meta"]["tool"]) == ("image", "generated", "run_python")


def test_tool_attachments_are_stored_and_streamed(client, provider, app, tmp_path):
    from backend.nous import ToolCall

    app.state.store.save_settings({"permissions": {"tools_enabled": True, "roots": [], "tool_modes": {"run_python": "allow"}}})
    provider.script = [
        {"tool_calls": [ToolCall("c1", "run_python", {"code": "from PIL import Image\nImage.new('RGB',(10,10)).save('dot.png')"})]},
        {"chunks": ["Made it."]},
    ]
    cid = client.post("/api/conversations").json()["id"]
    events = read_events(send(client, cid, content="make a dot"))
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["message"]["attachments"][0]["name"] == "dot.png"

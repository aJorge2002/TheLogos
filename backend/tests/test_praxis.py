"""Praxis: file sandbox, built-in tools, permission policy, approvals, argument validation."""

import json
import os

import anyio
import pytest

from backend.praxis import (
    ApprovalBroker,
    FileSandbox,
    Permissions,
    ToolContext,
    ToolError,
    decide,
    default_tools,
    offered_tools,
    validate_arguments,
)

TOOLS = {tool.name: tool for tool in default_tools()}


@pytest.fixture
def notes(tmp_path):
    root = tmp_path / "Notes"
    (root / "ethics").mkdir(parents=True)
    (root / "meditations.md").write_text("# Meditations\nThe impediment to action advances action.", encoding="utf-8")
    (root / "ethics" / "virtue.md").write_text("Virtue is a mean.", encoding="utf-8")
    (root / ".env").write_text("SECRET=1", encoding="utf-8")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]", encoding="utf-8")
    (root / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00")
    (tmp_path / "outside.txt").write_text("not yours", encoding="utf-8")
    return root


def ctx(*roots):
    return ToolContext(sandbox=FileSandbox([str(r) for r in roots]))


async def run(name, args, context):
    return await TOOLS[name].run(args, context)


# --- sandbox --------------------------------------------------------------------------


def test_sandbox_resolves_inside_roots(notes):
    sandbox = FileSandbox([str(notes)])
    assert sandbox.resolve(str(notes / "meditations.md")) == (notes / "meditations.md").resolve()
    # A relative path is taken relative to the only allowed folder.
    assert sandbox.resolve("ethics/virtue.md") == (notes / "ethics" / "virtue.md").resolve()


@pytest.mark.parametrize("escape", ["../outside.txt", "ethics/../../outside.txt"])
def test_sandbox_blocks_traversal(notes, escape):
    with pytest.raises(ToolError, match="outside the allowed folders"):
        FileSandbox([str(notes)]).resolve(escape)


def test_sandbox_blocks_absolute_paths_elsewhere(notes):
    with pytest.raises(ToolError, match="outside the allowed folders"):
        FileSandbox([str(notes)]).resolve(str(notes.parent / "outside.txt"))


@pytest.mark.parametrize("protected", [".env", ".git/config"])
def test_sandbox_blocks_protected_files(notes, protected):
    with pytest.raises(ToolError, match="protected"):
        FileSandbox([str(notes)]).resolve(protected)


def test_sandbox_without_roots_explains_how_to_allow(notes):
    with pytest.raises(ToolError, match="Settings"):
        FileSandbox([]).resolve(str(notes))


def test_sandbox_missing_file(notes):
    with pytest.raises(ToolError, match="not found"):
        FileSandbox([str(notes)]).resolve("nope.md")


def test_sandbox_blocks_symlink_escape(notes):
    link = notes / "sneaky"
    try:
        os.symlink(notes.parent, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("creating symlinks needs Developer Mode or admin rights on Windows")
    with pytest.raises(ToolError, match="outside the allowed folders"):
        FileSandbox([str(notes)]).resolve("sneaky/outside.txt")


@pytest.mark.skipif(os.name != "nt", reason="directory junctions are a Windows feature")
def test_sandbox_blocks_junction_escape(notes):
    # Junctions need no special rights on Windows, so they are the realistic way out.
    import _winapi

    _winapi.CreateJunction(str(notes.parent), str(notes / "portal"))
    with pytest.raises(ToolError, match="outside the allowed folders"):
        FileSandbox([str(notes)]).resolve("portal/outside.txt")


# --- built-in tools ------------------------------------------------------------------


@pytest.mark.anyio
async def test_current_time():
    result = json.loads(await run("current_time", {}, ctx()))
    assert {"iso", "weekday", "timezone"} <= set(result)


@pytest.mark.anyio
async def test_list_directory_hides_protected_entries(notes):
    result = await run("list_directory", {"path": str(notes)}, ctx(notes))
    assert "ethics/" in result
    assert "meditations.md" in result
    assert ".env" not in result
    assert ".git" not in result
    assert "hidden" in result  # says that protected entries were left out


@pytest.mark.anyio
async def test_read_file(notes):
    result = await run("read_file", {"path": "meditations.md"}, ctx(notes))
    assert "impediment to action" in result


@pytest.mark.anyio
async def test_read_file_refuses_binary(notes):
    with pytest.raises(ToolError, match="binary"):
        await run("read_file", {"path": "image.png"}, ctx(notes))


@pytest.mark.anyio
async def test_read_file_refuses_directories(notes):
    with pytest.raises(ToolError, match="folder"):
        await run("read_file", {"path": "ethics"}, ctx(notes))


@pytest.mark.anyio
async def test_read_file_truncates_large_files(notes):
    (notes / "big.txt").write_text("x" * 200_000, encoding="utf-8")
    result = await run("read_file", {"path": "big.txt"}, ctx(notes))
    assert len(result) < 70_000
    assert "truncated" in result


def test_file_tools_carry_untrusted_output_and_need_folders():
    assert TOOLS["read_file"].untrusted_output and TOOLS["read_file"].needs_roots
    assert TOOLS["list_directory"].untrusted_output and TOOLS["list_directory"].needs_roots
    assert not TOOLS["current_time"].needs_roots
    assert {t.name for t in TOOLS.values() if t.risk == "read"} == {
        "current_time", "list_directory", "read_file", "library_catalog", "search_knowledge", "list_notes", "read_note",
        "find_prospects", "company_status", "more_tools",
    }


@pytest.mark.anyio
async def test_empty_folders_are_named_as_empty(tmp_path):
    # Seen live: the model opened empty folders one by one to find out.
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "bare").mkdir()
    validate_arguments(TOOLS["list_directory"], {})  # the folder itself, which models ask for without a path
    listing = await TOOLS["list_directory"].run({}, ToolContext(FileSandbox([str(tmp_path)])))
    assert "bare/  (empty)" in listing and "full/\n" in listing + "\n"


# --- argument validation ---------------------------------------------------------------


def test_validate_arguments():
    validate_arguments(TOOLS["read_file"], {"path": "a.md"})
    with pytest.raises(ToolError, match="path"):
        validate_arguments(TOOLS["read_file"], {})
    with pytest.raises(ToolError, match="string"):
        validate_arguments(TOOLS["read_file"], {"path": 5})
    with pytest.raises(ToolError, match="Unexpected"):
        validate_arguments(TOOLS["read_file"], {"path": "a", "mode": "w"})


# --- policy ----------------------------------------------------------------------------


def test_read_tools_are_allowed_by_default():
    assert decide(TOOLS["read_file"], Permissions(), tainted=False).mode == "allow"


def test_per_tool_overrides():
    perms = Permissions(tool_modes={"read_file": "ask", "current_time": "deny"})
    assert decide(TOOLS["read_file"], perms, tainted=False).mode == "ask"
    assert decide(TOOLS["current_time"], perms, tainted=False).mode == "deny"


def test_untrusted_content_forces_approval_for_non_read_tools():
    class WriteTool:
        name, risk = "write_file", "write"

    perms = Permissions(tool_modes={"write_file": "allow"})
    assert decide(WriteTool(), perms, tainted=False).mode == "allow"
    decision = decide(WriteTool(), perms, tainted=True)
    assert decision.mode == "ask"
    assert "untrusted" in decision.reason
    # Reading more stays allowed: it cannot change anything or send data anywhere.
    assert decide(TOOLS["read_file"], Permissions(), tainted=True).mode == "allow"


def test_offered_tools():
    tools = list(TOOLS.values())
    # Without a folder, only tools that do not touch files are offered.
    assert [t.name for t in offered_tools(tools, Permissions())] == ["current_time", "library_catalog", "run_python", "run_command", "remember", "propose_plan", "add_prospect", "compose_marketing", "more_tools"]
    with_folder = Permissions(roots=["C:/Notes"])
    assert {t.name for t in offered_tools(tools, with_folder)} == {
        "current_time", "list_directory", "read_file", "library_catalog", "write_file", "run_python", "run_command",
        "remember", "propose_plan", "add_prospect", "compose_marketing", "more_tools",
    }
    # Knowledge tools appear once they can do something: something indexed, a vault, writing allowed.
    every = frozenset({"knowledge", "vault", "vault_write"})
    assert {"search_knowledge", "list_notes", "read_note", "write_note"} <= {t.name for t in offered_tools(tools, Permissions(), available=every)}
    assert "write_note" not in {t.name for t in offered_tools(tools, Permissions(), available=frozenset({"knowledge", "vault"}))}
    denied = Permissions(roots=["C:/Notes"], tool_modes={"read_file": "deny"})
    assert "read_file" not in {t.name for t in offered_tools(tools, denied)}
    assert offered_tools(tools, Permissions(tools_enabled=False, roots=["C:/Notes"])) == []


# --- approvals ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_approval_is_granted():
    broker = ApprovalBroker(timeout_s=5)
    pending = broker.open(tool="read_file", arguments={"path": "a"}, risk="read", reason="", tool_call_id="c1")
    assert [p["id"] for p in broker.pending()] == [pending.id]
    assert broker.resolve(pending.id, approve=True) is True
    assert await broker.wait(pending) == (True, "user")
    assert broker.pending() == []
    assert broker.resolve(pending.id, approve=False) is False  # already settled


@pytest.mark.anyio
async def test_approval_is_denied():
    broker = ApprovalBroker(timeout_s=5)
    pending = broker.open(tool="t", arguments={}, risk="read", reason="", tool_call_id="c1")

    async def deny_soon():
        await anyio.sleep(0.01)
        broker.resolve(pending.id, approve=False)

    async with anyio.create_task_group() as tg:
        tg.start_soon(deny_soon)
        assert await broker.wait(pending) == (False, "user")


@pytest.mark.anyio
async def test_approval_times_out_as_denied():
    broker = ApprovalBroker(timeout_s=0.05)
    pending = broker.open(tool="t", arguments={}, risk="read", reason="", tool_call_id="c1")
    assert await broker.wait(pending) == (False, "timeout")
    assert broker.pending() == []


def test_unknown_approval_cannot_be_resolved():
    assert ApprovalBroker().resolve("nope", approve=True) is False

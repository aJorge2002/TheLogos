"""Stage 3 tools: write_file, run_python, run_command."""

import os
import sys
import time

import pytest

from backend.praxis import FileSandbox, ToolContext, ToolError, default_tools
from backend.praxis.execution import scrubbed_environment

TOOLS = {tool.name: tool for tool in default_tools()}
pytestmark = pytest.mark.anyio


@pytest.fixture
def notes(tmp_path):
    root = tmp_path / "Notes"
    root.mkdir()
    (root / "existing.md").write_text("old", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("keep", encoding="utf-8")
    return root


@pytest.fixture
def ctx(notes, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    return ToolContext(sandbox=FileSandbox([str(notes)]), workspace=workspace)


def test_risk_levels():
    assert TOOLS["write_file"].risk == "write"
    assert TOOLS["run_python"].risk == "execute"
    assert TOOLS["run_command"].risk == "execute"
    assert TOOLS["write_file"].needs_roots
    assert not TOOLS["run_python"].needs_roots


# --- write_file ------------------------------------------------------------------------


async def test_write_creates_a_file_and_parent_folders(ctx, notes):
    result = await TOOLS["write_file"].run({"path": "drafts/essay.md", "content": "# Virtue"}, ctx)
    assert (notes / "drafts" / "essay.md").read_text(encoding="utf-8") == "# Virtue"
    assert "Created" in result


async def test_write_refuses_to_replace_unless_asked(ctx, notes):
    with pytest.raises(ToolError, match="already exists"):
        await TOOLS["write_file"].run({"path": "existing.md", "content": "new"}, ctx)
    await TOOLS["write_file"].run({"path": "existing.md", "content": "new", "mode": "overwrite"}, ctx)
    assert (notes / "existing.md").read_text(encoding="utf-8") == "new"
    await TOOLS["write_file"].run({"path": "existing.md", "content": "+more", "mode": "append"}, ctx)
    assert (notes / "existing.md").read_text(encoding="utf-8") == "new+more"


async def test_write_cannot_leave_the_allowed_folders(ctx, notes):
    for path in ["../outside.txt", "../escape/new.txt", str(notes.parent / "outside.txt")]:
        with pytest.raises(ToolError, match="outside the allowed folders"):
            await TOOLS["write_file"].run({"path": path, "content": "x", "mode": "overwrite"}, ctx)
    assert (notes.parent / "outside.txt").read_text(encoding="utf-8") == "keep"
    assert not (notes.parent / "escape").exists()


@pytest.mark.parametrize("protected", [".env", ".git/config", "data.db", "keys/id_rsa"])
async def test_write_cannot_touch_protected_files(ctx, protected):
    with pytest.raises(ToolError, match="protected"):
        await TOOLS["write_file"].run({"path": protected, "content": "x"}, ctx)


async def test_write_rejects_bad_mode_and_folders(ctx, notes):
    with pytest.raises(ToolError, match="mode"):
        await TOOLS["write_file"].run({"path": "a.md", "content": "x", "mode": "delete"}, ctx)
    (notes / "folder").mkdir()
    with pytest.raises(ToolError, match="folder"):
        await TOOLS["write_file"].run({"path": "folder", "content": "x", "mode": "overwrite"}, ctx)


async def test_write_needs_an_allowed_folder(tmp_path):
    context = ToolContext(sandbox=FileSandbox([]), workspace=tmp_path)
    with pytest.raises(ToolError, match="Settings"):
        await TOOLS["write_file"].run({"path": "a.md", "content": "x"}, context)


# --- run_python ------------------------------------------------------------------------


async def test_python_runs_in_the_workspace(ctx):
    result = (await TOOLS["run_python"].run({"code": "import os\nprint(os.getcwd())\nprint(6 * 7)"}, ctx)).text
    assert "exit code 0" in result
    assert "42" in result
    assert str(ctx.workspace) in result


async def test_python_reports_errors(ctx):
    result = (await TOOLS["run_python"].run({"code": "raise ValueError('boom')"}, ctx)).text
    assert "exit code 1" in result
    assert "ValueError: boom" in result


async def test_python_handles_unicode(ctx):
    result = (await TOOLS["run_python"].run({"code": "print('λόγος ✓')"}, ctx)).text
    assert "λόγος ✓" in result


async def test_python_cannot_wait_for_input(ctx):
    result = (await TOOLS["run_python"].run({"code": "input('name? ')"}, ctx)).text
    assert "EOFError" in result


async def test_python_times_out_and_is_killed(ctx, monkeypatch):
    monkeypatch.setattr("backend.praxis.execution.TIMEOUT_S", 1.5)
    started = time.monotonic()
    result = (await TOOLS["run_python"].run({"code": "import time\nprint('start', flush=True)\ntime.sleep(30)"}, ctx)).text
    assert time.monotonic() - started < 10
    assert "timed out" in result
    assert "start" in result


async def test_python_output_is_capped(ctx):
    result = (await TOOLS["run_python"].run({"code": "print('x' * 200_000)"}, ctx)).text
    assert len(result) < 25_000
    assert "output truncated" in result


async def test_python_does_not_see_secrets(ctx, monkeypatch):
    monkeypatch.setenv("LOGOS_OPENAI_API_KEY", "sk-should-not-leak")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-should-not-leak")
    result = (await TOOLS["run_python"].run({"code": "import os\nprint(sorted(os.environ))"}, ctx)).text
    assert "LOGOS_OPENAI_API_KEY" not in result
    assert "GITHUB_TOKEN" not in result
    assert "PATH" in result


async def test_python_script_file_is_cleaned_up(ctx):
    await TOOLS["run_python"].run({"code": "print(1)"}, ctx)
    leftovers = list((ctx.workspace / ".logos").glob("*.py")) if (ctx.workspace / ".logos").exists() else []
    assert leftovers == []


def test_scrubbed_environment():
    env = scrubbed_environment({"PATH": "x", "MY_API_KEY": "1", "Some_Secret": "2", "PASSWORD": "3", "HOME": "h", "LOGOS_PORT": "8"})
    assert env["PATH"] == "x" and env["HOME"] == "h"
    assert not {"MY_API_KEY", "Some_Secret", "PASSWORD", "LOGOS_PORT"} & set(env)


# --- run_command -----------------------------------------------------------------------


@pytest.mark.skipif(os.name != "nt", reason="run_command uses Windows PowerShell")
async def test_command_runs_powershell_in_the_workspace(ctx):
    result = (await TOOLS["run_command"].run({"command": "(Get-Location).Path; 'λόγος'; 2 + 3"}, ctx)).text
    assert "exit code 0" in result
    assert str(ctx.workspace) in result
    assert "λόγος" in result
    assert "5" in result


@pytest.mark.skipif(os.name != "nt", reason="run_command uses Windows PowerShell")
async def test_command_reports_failures(ctx):
    result = (await TOOLS["run_command"].run({"command": "Get-Item C:\\does-not-exist-logos"}, ctx)).text
    assert "exit code 1" in result
    assert "does-not-exist-logos" in result


@pytest.mark.skipif(os.name != "nt", reason="run_command uses Windows PowerShell")
async def test_command_times_out_and_is_killed(ctx, monkeypatch):
    monkeypatch.setattr("backend.praxis.execution.TIMEOUT_S", 1.5)
    started = time.monotonic()
    result = (await TOOLS["run_command"].run({"command": "Start-Sleep -Seconds 30"}, ctx)).text
    assert time.monotonic() - started < 10
    assert "timed out" in result


async def test_execution_needs_a_workspace(notes):
    context = ToolContext(sandbox=FileSandbox([str(notes)]))
    with pytest.raises(ToolError, match="workspace"):
        await TOOLS["run_python"].run({"code": "print(1)"}, context)


def test_python_interpreter_is_available():
    assert os.path.exists(sys.executable)

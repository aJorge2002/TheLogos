"""Running code: run_python and run_command.

There is no sandbox (Windows 11 Home has no Windows Sandbox): code runs as the user. What
this module guarantees is bounded, observable execution —

- the working folder is the Logos workspace (``data/workspace``), not the app or the user's home;
- secrets are removed from the environment the code sees;
- no input can be awaited (stdin is closed), runs are time-limited, and output is capped;
- a run that times out or is stopped is killed together with any programs it started.

Whether a run may happen at all is decided beforehand by the policy and safeguards.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping

import anyio
from anyio.abc import ByteReceiveStream

from backend.praxis.tools import ToolContext, ToolError, ToolResult

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def _image_snapshot(workspace: Path) -> dict[Path, float]:
    return {
        path: path.stat().st_mtime
        for path in workspace.rglob("*")
        if path.suffix.lower() in IMAGE_SUFFIXES and ".logos" not in path.parts and path.is_file()
    }


def _collect_images(context: ToolContext, before: dict[Path, float], tool: str, report: str) -> ToolResult:
    """Images the run created or changed are saved to the Library and shown in the chat."""
    if context.library is None or context.workspace is None:
        return ToolResult(report)
    attachments, notes = [], []
    for path, mtime in sorted(_image_snapshot(context.workspace).items()):
        if before.get(path) == mtime:
            continue
        try:
            item = context.library.add_generated(path, path.name, {"tool": tool, "source": str(path)})
        except Exception as exc:  # an unreadable image must not hide the run's output
            notes.append(f"Could not save {path.name} to the Library: {exc}")
            continue
        attachments.append(context.library.attachment(item))
        notes.append(f"Saved {path.name} to the Library (library item {item['id']}); it is shown to the user.")
    return ToolResult("\n".join([report, *notes]), attachments)

TIMEOUT_S = 60.0
MAX_OUTPUT_CHARS = 20_000
MAX_CODE_CHARS = 50_000
MAX_COMMAND_CHARS = 8_000

_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL|AUTH|COOKIE|SESSION|^LOGOS_", re.I)


def scrubbed_environment(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment for user code, without anything that looks like a secret."""
    source = os.environ if environ is None else environ
    return {name: value for name, value in source.items() if not _SECRET_NAME.search(name)}


def _kill_tree(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, check=False)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


async def _drain(stream: ByteReceiveStream | None, sink: bytearray, limit: int) -> None:
    if stream is None:
        return
    async for chunk in stream:
        room = limit - len(sink)
        if room > 0:
            sink.extend(chunk[:room])
        # Keep reading past the limit so the program never blocks on a full pipe.


async def run_bounded(argv: list[str], *, cwd: Path, env: dict[str, str], timeout: float) -> str:
    """Run a program to completion (or the time limit) and describe the outcome."""
    limit = MAX_OUTPUT_CHARS * 4  # bytes; trimmed to characters after decoding
    out, err = bytearray(), bytearray()
    timed_out = False
    process = await anyio.open_process(
        argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    try:
        with anyio.move_on_after(timeout) as scope:
            async with anyio.create_task_group() as group:
                group.start_soon(_drain, process.stdout, out, limit)
                group.start_soon(_drain, process.stderr, err, limit)
                await process.wait()
        timed_out = scope.cancelled_caught
    finally:
        if process.returncode is None:  # timed out, or the user pressed Stop
            _kill_tree(process.pid)
            with anyio.CancelScope(shield=True):
                with anyio.move_on_after(5):
                    await process.wait()
        with anyio.CancelScope(shield=True):
            await process.aclose()

    def text(data: bytearray) -> str:
        return data.decode("utf-8", errors="replace").strip()

    stdout, stderr = text(out), text(err)
    header = f"timed out after {timeout:g} s and was stopped" if timed_out else f"exit code {process.returncode}"
    parts = [header]
    if stdout:
        parts.append(f"--- output ---\n{stdout}")
    if stderr:
        parts.append(f"--- errors ---\n{stderr}")
    if not stdout and not stderr:
        parts.append("(no output)")
    report = "\n".join(parts)
    if len(report) > MAX_OUTPUT_CHARS or len(out) >= limit or len(err) >= limit:
        report = report[:MAX_OUTPUT_CHARS] + f"\n[… output truncated to {MAX_OUTPUT_CHARS:,} characters]"
    return report


def _workspace(context: ToolContext) -> Path:
    if context.workspace is None:
        raise ToolError("No workspace folder is configured for running code")
    context.workspace.mkdir(parents=True, exist_ok=True)
    return context.workspace


async def run_python(arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    code: str = arguments["code"]
    if len(code) > MAX_CODE_CHARS:
        raise ToolError(f"The script is longer than {MAX_CODE_CHARS:,} characters")
    workspace = _workspace(context)
    scratch = workspace / ".logos"
    scratch.mkdir(exist_ok=True)
    script = scratch / f"run-{secrets.token_hex(6)}.py"
    script.write_text(code, encoding="utf-8")
    try:
        # -I: isolated (ignores user site-packages and PYTHON* variables); -X utf8: UTF-8 I/O.
        argv = [sys.executable, "-I", "-X", "utf8", str(script)]
        # Agg: matplotlib draws to files (plt.savefig) and plt.show() returns instead of waiting.
        env = {**scrubbed_environment(), "MPLBACKEND": "Agg"}
        before = _image_snapshot(workspace)
        report = await run_bounded(argv, cwd=workspace, env=env, timeout=TIMEOUT_S)
        return _collect_images(context, before, "run_python", report)
    finally:
        script.unlink(missing_ok=True)


async def run_command(arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    command: str = arguments["command"]
    if len(command) > MAX_COMMAND_CHARS:
        raise ToolError(f"The command is longer than {MAX_COMMAND_CHARS:,} characters")
    workspace = _workspace(context)
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    utf8 = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $ProgressPreference = 'SilentlyContinue'; "
    argv = [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", utf8 + command]
    before = _image_snapshot(workspace)
    report = await run_bounded(argv, cwd=workspace, env=scrubbed_environment(), timeout=TIMEOUT_S)
    return _collect_images(context, before, "run_command", report)

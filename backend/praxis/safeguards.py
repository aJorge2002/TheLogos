"""Safeguards: recognise actions that must be approved even when a tool is set to Allow.

These are tripwires, not a sandbox. They catch the ordinary ways a command or script
deletes, overwrites, reaches the network, changes the system or starts other programs, so
that a model's mistake does not run unseen. Code written to disguise its intent can get
past pattern matching; that risk is what "Allow" accepts, and why reading untrusted content
switches the next action back to asking (see policy.py).
"""

from __future__ import annotations

import re

# --- PowerShell / cmd ----------------------------------------------------------------

# First word of a pipeline segment → why it needs approval.
_COMMANDS: dict[str, str] = {}


def _add(reason: str, *names: str) -> None:
    for name in names:
        _COMMANDS[name] = reason


_add(
    "deletes files or folders",
    "remove-item", "rm", "ri", "del", "erase", "rd", "rmdir", "clear-recyclebin", "remove-partition",
)
_add("moves or renames files", "move-item", "mv", "mi", "move", "rename-item", "ren", "rni")
_add("writes or overwrites files", "set-content", "out-file", "add-content", "ac", "copy-item", "cp", "cpi", "copy", "clear-content", "clc", "new-item", "ni", "mkdir", "md")
_add("formats or changes a disk", "format", "format-volume", "clear-disk", "initialize-disk", "diskpart")
_add("changes the Windows registry", "reg", "reg.exe", "remove-itemproperty", "rp", "set-itemproperty", "sp", "new-itemproperty")
_add("shuts down or restarts the computer", "stop-computer", "restart-computer", "shutdown", "shutdown.exe", "logoff")
_add("stops running programs", "stop-process", "spps", "kill", "taskkill", "taskkill.exe")
_add(
    "changes system security settings",
    "set-executionpolicy", "bcdedit", "takeown", "icacls", "cipher", "net", "net.exe", "netsh", "set-mppreference", "sc.exe",
)
_add(
    "reaches the network (could send data out)",
    "invoke-webrequest", "iwr", "invoke-restmethod", "irm", "curl", "curl.exe", "wget", "start-bitstransfer", "ssh", "scp", "ftp",
)
_add("starts another shell", "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "wsl", "bash")
_add("starts another program", "start-process", "saps", "start", "invoke-item", "ii")
_add("runs hidden or generated code", "invoke-expression", "iex", "invoke-command", "icm")

# Dangerous wherever they appear in the text.
_ANYWHERE = [
    (re.compile(r"\b(hklm|hkcu|hkcr|hku|hkcc):|registry::", re.I), "changes or reads the Windows registry"),
    (re.compile(r"-e(nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{8,}|frombase64string", re.I), "runs hidden or encoded code"),
    (re.compile(r"(?<![0-9&])>{1,2}(?!&)"), "writes or overwrites files (output redirection)"),
]

# Shells whose following arguments are themselves a command worth inspecting.
_WRAPPERS = {"cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe"}
_SEGMENT_SPLIT = re.compile(r"\|\||&&|[;|\n\r]|\(|\)|\{|\}")


def _first_word(segment: str) -> tuple[str, str]:
    text = segment.strip()
    # Call operators and quoting: & 'Remove-Item' x  /  . .\script.ps1
    text = re.sub(r"^[&.]\s*", "", text)
    match = re.match(r"""^['"]?([^\s'"]+)['"]?\s*(.*)$""", text, re.S)
    if not match:
        return "", ""
    return match.group(1).lower(), match.group(2)


def command_danger(command: str) -> str | None:
    """Why this command needs approval, or None if it may run automatically."""
    for pattern, reason in _ANYWHERE:
        if pattern.search(command):
            return reason
    for segment in _SEGMENT_SPLIT.split(command):
        word, rest = _first_word(segment)
        if not word:
            continue
        word = word.rsplit("\\", 1)[-1].rsplit("/", 1)[-1]  # C:\Windows\System32\cmd.exe → cmd.exe
        if word in _WRAPPERS:
            inner = re.sub(r"^(/[ck]|-c(ommand)?|-noprofile|-nologo|-noninteractive|\s)+", "", rest, flags=re.I)
            inner_reason = command_danger(inner) if inner else None
            return inner_reason or _COMMANDS[word]
        if word in _COMMANDS:
            return _COMMANDS[word]
    return None


# --- Python ----------------------------------------------------------------------------

_PYTHON = [
    (re.compile(r"\bos\.(remove|unlink|rmdir|removedirs|truncate)\b|\bshutil\.(rmtree|move)\b|\.(unlink|rmdir)\s*\(|send2trash"), "deletes or moves files"),
    (re.compile(r"\b(exec|eval|compile|__import__)\s*\(|\bimportlib\b"), "runs dynamically generated code"),
    (re.compile(r"\bsubprocess\b|\bos\.(system|popen|exec\w*|spawn\w*|startfile)\b|\bctypes\b|\bwin32\w*|\bpty\b|\bmultiprocessing\b"), "starts other programs or calls Windows directly"),
    (re.compile(r"\bwinreg\b|\b_winreg\b"), "changes the Windows registry"),
    (re.compile(r"\b(urllib|requests|httpx|aiohttp|http\.client|socket|ftplib|smtplib|paramiko|webbrowser)\b"), "reaches the network (could send data out)"),
    (
        re.compile(r"""\bopen\s*\([^)]*['"][rb+]*[wax][bt+]*['"]|\.write_(text|bytes)\s*\(|\bshutil\.(copy\w*)\b|\bos\.(rename|replace|makedirs|mkdir)\b|\.(mkdir|touch)\s*\("""),
        # Not ".replace(" / ".rename(": those are overwhelmingly str.replace and DataFrame.rename.
        "writes, copies or overwrites files",
    ),
]


def python_danger(code: str) -> str | None:
    """Why this script needs approval, or None if it may run automatically."""
    for pattern, reason in _PYTHON:
        if pattern.search(code):
            return reason
    return None


# --- per tool ---------------------------------------------------------------------------

# Files that Windows can run: creating one is a step towards running it.
_EXECUTABLE_SUFFIXES = {
    ".exe", ".bat", ".cmd", ".com", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".msi", ".scr", ".lnk", ".reg", ".hta", ".cpl", ".dll", ".py", ".pyw",
}


def assess(tool: str, arguments: dict, sandbox) -> str | None:
    """Why this particular call needs approval regardless of the tool's setting, or None."""
    if tool == "run_command":
        return command_danger(str(arguments.get("command", "")))
    if tool == "run_python":
        return python_danger(str(arguments.get("code", "")))
    if tool == "write_file":
        from backend.praxis.tools import ToolError

        try:
            path = sandbox.resolve_for_write(str(arguments.get("path", "")))
        except ToolError:
            return None  # the tool itself will refuse
        if path.suffix.lower() in _EXECUTABLE_SUFFIXES:
            return "creates a program or script that could be run"
        if arguments.get("mode") == "overwrite" and path.exists():
            return "replaces an existing file"
    if tool == "write_note" and arguments.get("mode") == "replace":
        return "replaces an existing note"
    return None

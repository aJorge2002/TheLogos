"""Safeguards: actions that always need approval, even when a tool is set to Allow."""

import pytest

from backend.praxis.safeguards import command_danger, python_danger


@pytest.mark.parametrize(
    "command, reason",
    [
        ("Remove-Item C:\\Notes -Recurse", "deletes"),
        ("Get-ChildItem *.tmp | Remove-Item", "deletes"),
        ("del notes.txt", "deletes"),
        ("rm -r folder", "deletes"),
        ("cmd /c del /s /q C:\\Notes", "deletes"),
        ("Format-Volume -DriveLetter D", "disk"),
        ("Stop-Computer -Force", "shuts down"),
        ("Stop-Process -Name explorer", "stops running programs"),
        ("taskkill /F /IM notepad.exe", "stops running programs"),
        ("reg delete HKCU\\Software\\X /f", "registry"),
        ("Get-ItemProperty HKLM:\\Software\\X", "registry"),
        ("Set-ExecutionPolicy Unrestricted", "security"),
        ("Invoke-WebRequest https://example.com -OutFile x", "network"),
        ("curl https://example.com", "network"),
        ("powershell -EncodedCommand ZQBjAGgAbwA=", "hidden or encoded"),
        ("powershell -NoProfile -Command Get-Date", "another shell"),
        ("cmd /c dir", "another shell"),
        ("iex (Get-Content script.ps1 -Raw)", "hidden or generated code"),
        ("Start-Process notepad", "another program"),
        ("Get-Process > processes.txt", "writes"),
        ("Set-Content notes.txt 'x'", "writes"),
        ("Move-Item a.txt b.txt", "moves"),
        ("Get-Date; Remove-Item x", "deletes"),
        ("  & 'Remove-Item' x", "deletes"),
    ],
)
def test_dangerous_commands_are_caught(command, reason):
    found = command_danger(command)
    assert found is not None, command
    assert reason in found


@pytest.mark.parametrize(
    "command",
    [
        "Get-Date -Format 'yyyy-MM-dd'",
        "Get-ChildItem C:\\Notes | Sort-Object Length",
        "Get-Process | Select-Object -First 5 Name, CPU",
        "Get-Content notes.txt | Measure-Object -Line",
        "python --version",
        "Get-Volume",
        "Get-ChildItem 2>&1",
        "Write-Output 'remove the item later'",
    ],
)
def test_ordinary_commands_run_automatically(command):
    assert command_danger(command) is None, command


@pytest.mark.parametrize(
    "code, reason",
    [
        ("import os\nos.remove('a.txt')", "deletes"),
        ("import shutil\nshutil.rmtree('C:/Notes')", "deletes"),
        ("from pathlib import Path\nPath('a').unlink()", "deletes"),
        ("import subprocess\nsubprocess.run(['cmd'])", "other programs"),
        ("import os\nos.system('del x')", "other programs"),
        ("import winreg", "registry"),
        ("import urllib.request\nurllib.request.urlopen('https://x')", "network"),
        ("import socket", "network"),
        ("open('out.txt', 'w').write('x')", "writes"),
        ("from pathlib import Path\nPath('o.txt').write_text('x')", "writes"),
        ("exec('print(1)')", "generated code"),
        ("__import__('os').remove('x')", "generated code"),
        ("import ctypes", "other programs"),
    ],
)
def test_dangerous_python_is_caught(code, reason):
    found = python_danger(code)
    assert found is not None, code
    assert reason in found


@pytest.mark.parametrize(
    "code",
    [
        "print(sum(range(10)))",
        "import math\nprint(math.sqrt(2))",
        "import json, statistics\nprint(statistics.mean([1, 2, 3]))",
        "with open('data.csv') as f:\n    print(len(f.readlines()))",
        "import datetime\nprint(datetime.date.today())",
        "text = 'please remove this'\nprint(text.replace('remove', 'keep'))",
    ],
)
def test_ordinary_python_runs_automatically(code):
    assert python_danger(code) is None, code

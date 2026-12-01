<#
.SYNOPSIS
    Create "The Logos" shortcuts on the Desktop and in the Start menu, with the Logos icon.

.DESCRIPTION
    Each shortcut shows the desktop opening sequence, starts the server in a minimized window
    titled "The Logos server" and opens The Logos in its own app window. Closing the app window leaves the server running; close
    the "The Logos server" window (or press Ctrl+C in it) to stop it.

    To pin to the taskbar: right-click the desktop shortcut > Show more options > Pin to taskbar.

.PARAMETER Remove
    Delete the shortcuts instead.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\install-shortcuts.ps1
#>
param([switch]$Remove)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$Icon = Join-Path $Root 'assets\logos.ico'
$Script = Join-Path $Root 'start.ps1'

$targets = @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'The Logos.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'The Logos.lnk')
)

if ($Remove) {
    foreach ($path in $targets) {
        if (Test-Path $path) { Remove-Item $path -Confirm:$false; Write-Host "Removed $path" }
    }
    exit 0
}

if (-not (Test-Path $Icon)) { throw "Icon not found: $Icon (run assets\make-icon.ps1)" }

$shell = New-Object -ComObject WScript.Shell
foreach ($path in $targets) {
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $link.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File `"$Script`" -AppWindow -Splash"
    $link.WorkingDirectory = $Root
    $link.IconLocation = "$Icon,0"
    $link.WindowStyle = 7  # minimized
    $link.Description = 'The Logos - Reason. Wisdom. Action.'
    $link.Save()
    Write-Host "Created $path"
}

<#
.SYNOPSIS
    Start The Logos: prepares dependencies, builds the interface if needed,
    starts the local server on http://127.0.0.1:8000 and opens the browser.

.PARAMETER NoBrowser
    Do not open the browser automatically.

.PARAMETER Rebuild
    Force a rebuild of the frontend.

.PARAMETER AppWindow
    Open The Logos in its own app window (Microsoft Edge app mode: no tabs or address
    bar, its own taskbar button). Falls back to the default browser if Edge is missing.

.PARAMETER Splash
    Show the desktop opening sequence (assets\splash.ps1) while the server starts. The app
    window opens as it fades, and the in-app opening animation is then skipped.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\start.ps1
#>
[CmdletBinding()]
param(
    [switch]$NoBrowser,
    [switch]$Rebuild,
    [switch]$AppWindow,
    [switch]$Splash
)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
Set-Location $Root

function Write-Step([string]$Message) { Write-Host "  - $Message" -ForegroundColor DarkGray }
function Write-Ok([string]$Message) { Write-Host "  + $Message" -ForegroundColor Green }
function Write-Warn([string]$Message) { Write-Host "  ! $Message" -ForegroundColor Yellow }
function Stop-WithError([string]$Message) {
    Write-Host "  x $Message" -ForegroundColor Red
    if ($script:SplashProcess -and -not $script:SplashProcess.HasExited) {
        Stop-Process -Id $script:SplashProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if ($AppWindow) {
        # Launched from the desktop icon with this window minimized: make the error visible.
        $null = (New-Object -ComObject WScript.Shell).Popup($Message, 0, 'The Logos could not start', 16)
    }
    Write-Host ""
    Read-Host "Press Enter to close" | Out-Null
    exit 1
}

function Get-EnvValue([string]$Name, [string]$Default) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if (-not $value -and (Test-Path (Join-Path $Root '.env'))) {
        $line = Get-Content (Join-Path $Root '.env') | Where-Object { $_ -match "^\s*$Name\s*=" } | Select-Object -First 1
        if ($line) { $value = ($line -split '=', 2)[1].Trim().Trim('"').Trim("'") }
    }
    if ($value) { return $value }
    return $Default
}

function Test-Url([string]$Url) {
    try {
        $null = Invoke-RestMethod -Uri $Url -TimeoutSec 3 -UseBasicParsing
        return $true
    } catch {
        return $false
    }
}

$HostName = Get-EnvValue 'LOGOS_HOST' '127.0.0.1'
$Port = Get-EnvValue 'LOGOS_PORT' '8000'
$OllamaUrl = Get-EnvValue 'OLLAMA_URL' 'http://127.0.0.1:11434'
$AppUrl = "http://${HostName}:${Port}"

function Open-Logos {
    if ($NoBrowser) { return }
    $url = $AppUrl
    if ($script:SplashProcess) {
        # Let the desktop opening sequence finish (it waits for the server), then open the app
        # without replaying the in-app animation.
        if (-not $script:SplashProcess.HasExited) { $null = $script:SplashProcess.WaitForExit(20000) }
        $url = "$AppUrl/?intro=0"
    }
    if ($AppWindow) {
        $edge = @(
            "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
            "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1
        if ($edge) {
            Start-Process -FilePath $edge -ArgumentList "--app=$url"
            return
        }
    }
    Start-Process $url
}

$Host.UI.RawUI.WindowTitle = 'The Logos server'

# Desktop opening sequence: started first so it appears the moment the icon is clicked.
# It runs in its own process; if it cannot start, The Logos simply starts without it.
$script:SplashProcess = $null
if ($Splash -and -not $NoBrowser) {
    $splashScript = Join-Path $Root 'assets\splash.ps1'
    if (Test-Path $splashScript) {
        try {
            $script:SplashProcess = Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -PassThru -ArgumentList @(
                '-NoProfile', '-ExecutionPolicy', 'Bypass', '-STA', '-WindowStyle', 'Hidden',
                '-File', "`"$splashScript`"", '-HealthUrl', "$AppUrl/api/health"
            )
        } catch {
            $script:SplashProcess = $null
        }
    }
}

Write-Host ""
Write-Host "  THE LOGOS" -ForegroundColor White
Write-Host "  Reason. Wisdom. Action." -ForegroundColor DarkYellow
Write-Host ""

function Get-CodeChangedAt {
    # Newest modification time (Unix seconds) of anything the running server depends on.
    $files = @(Get-ChildItem -Path (Join-Path $Root 'backend') -Recurse -File -Include *.py -ErrorAction SilentlyContinue)
    $files += @(Get-ChildItem -Path (Join-Path $Root 'frontend\src') -Recurse -File -ErrorAction SilentlyContinue)
    $files += @('pyproject.toml', 'uv.lock', 'frontend\index.html', '.env') |
        ForEach-Object { Get-Item (Join-Path $Root $_) -ErrorAction SilentlyContinue }
    $newest = ($files | Where-Object { $_ } | Measure-Object -Property LastWriteTimeUtc -Maximum).Maximum
    if (-not $newest) { return 0 }
    return ([DateTimeOffset]$newest).ToUnixTimeSeconds()
}

function Stop-LogosServer {
    # Stop the process listening on our port together with the uv / python launchers above it.
    $listener = Get-NetTCPConnection -LocalPort ([int]$Port) -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $listener) { return }
    $top = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)"
    while ($top) {
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($top.ParentProcessId)" -ErrorAction SilentlyContinue
        if ($parent -and $parent.Name -in @('python.exe', 'uv.exe')) { $top = $parent } else { break }
    }
    & taskkill /PID $top.ProcessId /T /F 2>&1 | Out-Null
    for ($i = 0; $i -lt 40; $i++) {
        if (-not (Get-NetTCPConnection -LocalPort ([int]$Port) -State Listen -ErrorAction SilentlyContinue)) { return }
        Start-Sleep -Milliseconds 250
    }
}

# Already running? Open it, unless The Logos was updated after that server started.
$running = $null
try { $running = Invoke-RestMethod -Uri "$AppUrl/api/health" -TimeoutSec 3 -UseBasicParsing } catch { $running = $null }
if ($running -and $running.status -eq 'ok' -and $running.version) {
    $startedAt = 0
    if ($running.PSObject.Properties.Name -contains 'started_at') { $startedAt = [double]$running.started_at }
    if ($startedAt -ge (Get-CodeChangedAt)) {
        Write-Ok "The Logos is already running at $AppUrl"
        Open-Logos
        exit 0
    }
    Write-Step "The Logos was updated since its server started; restarting the server"
    Stop-LogosServer
}

# --- Prerequisites ---------------------------------------------------------
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Stop-WithError "uv was not found. Install it from https://docs.astral.sh/uv/ and try again."
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Stop-WithError "Node.js (npm) was not found. Install Node.js LTS and try again."
}

$busy = Get-NetTCPConnection -LocalPort ([int]$Port) -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    $owner = (Get-Process -Id $busy[0].OwningProcess -ErrorAction SilentlyContinue).ProcessName
    Stop-WithError "Port $Port is already in use by '$owner'. Close it or set LOGOS_PORT in .env."
}

# --- Backend dependencies -------------------------------------------------
Write-Step "Checking Python environment"
& uv sync --frozen --quiet
if ($LASTEXITCODE -ne 0) { Stop-WithError "uv sync failed." }
Write-Ok "Python environment ready"

# --- Frontend ---------------------------------------------------------------
$Frontend = Join-Path $Root 'frontend'
$Index = Join-Path $Frontend 'dist\index.html'

if (-not (Test-Path (Join-Path $Frontend 'node_modules'))) {
    Write-Step "Installing interface dependencies (first run only)"
    Push-Location $Frontend
    & npm ci --no-fund --no-audit --loglevel=error
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { Stop-WithError "npm ci failed." }
}

$needsBuild = $Rebuild -or -not (Test-Path $Index)
if (-not $needsBuild) {
    $built = (Get-Item $Index).LastWriteTimeUtc
    $sources = @(Get-ChildItem (Join-Path $Frontend 'src') -Recurse -File) +
        @(Get-Item (Join-Path $Frontend 'index.html'), (Join-Path $Frontend 'package.json'), (Join-Path $Frontend 'vite.config.ts'))
    $needsBuild = [bool]($sources | Where-Object { $_.LastWriteTimeUtc -gt $built } | Select-Object -First 1)
}
if ($needsBuild) {
    Write-Step "Building interface"
    Push-Location $Frontend
    & npm run build --silent
    $code = $LASTEXITCODE
    Pop-Location
    if ($code -ne 0) { Stop-WithError "Interface build failed." }
}
Write-Ok "Interface ready"

# --- Ollama -----------------------------------------------------------------
if (Test-Url "$OllamaUrl/api/tags") {
    Write-Ok "Ollama reachable at $OllamaUrl"
} else {
    Write-Warn "Ollama is not reachable at $OllamaUrl. Start Ollama; The Logos will connect when it is available."
}

# --- Server -----------------------------------------------------------------
Write-Step "Starting server at $AppUrl"
$server = Start-Process -FilePath 'uv' -ArgumentList @('run', '--frozen', 'python', '-m', 'backend.main') `
    -WorkingDirectory $Root -NoNewWindow -PassThru

$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    if ($server.HasExited) { break }
    if (Test-Url "$AppUrl/api/health") { $ready = $true; break }
    Start-Sleep -Milliseconds 500
}
if (-not $ready) {
    if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
    Stop-WithError "The server did not start. See the messages above."
}

Write-Ok "The Logos is running at $AppUrl"
if ((Get-EnvValue 'LOGOS_PHONE_ACCESS' '0') -match '^(1|true|yes|on)$') {
    $lan = @(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } |
        ForEach-Object { $_.IPv4Address.IPAddress })
    foreach ($address in $lan) { Write-Ok "On your phone (same Wi-Fi): http://${address}:$Port  (passcode in .env)" }
}
Write-Host ""
Write-Host "  Close this window or press Ctrl+C to stop." -ForegroundColor DarkGray
Write-Host ""
Open-Logos

try {
    Wait-Process -Id $server.Id
} finally {
    if (-not $server.HasExited) {
        # Stop the server and its child python process.
        & taskkill /PID $server.Id /T /F 2>$null | Out-Null
    }
}

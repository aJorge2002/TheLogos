<#
.SYNOPSIS
    Turn phone access on or off: use The Logos from a phone (or tablet) on the same Wi-Fi.

.DESCRIPTION
    On: creates a passcode (kept in the git-ignored .env), allows The Logos's port through the
    Windows Firewall on private (home) networks only, and shows the address to open on the phone.
    Changing the firewall asks for administrator approval. Click The Logos icon afterwards: it
    restarts the server with phone access on.

    Plain HTTP: use it only on a home Wi-Fi you trust, never on public or guest Wi-Fi.

.PARAMETER Off
    Turn phone access off and remove the firewall rule.

.PARAMETER NewPasscode
    Replace the passcode (every device has to enter the new one).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\phone-access.ps1
#>
[CmdletBinding()]
param(
    [switch]$Off,
    [switch]$NewPasscode
)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$EnvFile = Join-Path $Root '.env'
$RuleName = 'The Logos (phone access)'

function Get-EnvValue([string]$Name) {
    if (-not (Test-Path $EnvFile)) { return $null }
    $line = Get-Content $EnvFile -Encoding UTF8 | Where-Object { $_ -match "^\s*$Name\s*=" } | Select-Object -Last 1
    if ($line) { return ($line -split '=', 2)[1].Trim().Trim('"').Trim("'") }
    return $null
}

function Set-EnvValue([string]$Name, [string]$Value) {
    $lines = @()
    if (Test-Path $EnvFile) { $lines = @(Get-Content $EnvFile -Encoding UTF8 | Where-Object { $_ -notmatch "^\s*$Name\s*=" }) }
    $lines += "$Name=$Value"
    Set-Content -Path $EnvFile -Value $lines -Encoding UTF8
}

function Invoke-Elevated([string]$Command) {
    # One administrator prompt; the window closes by itself.
    $process = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -WindowStyle Hidden `
        -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $Command)
    return $process.ExitCode -eq 0
}

$Port = Get-EnvValue 'LOGOS_PORT'
if (-not $Port) { $Port = '8000' }

Write-Host ""
Write-Host "  THE LOGOS - phone access" -ForegroundColor White
Write-Host ""

if ($Off) {
    Set-EnvValue 'LOGOS_PHONE_ACCESS' '0'
    if (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue) {
        if (Invoke-Elevated "Remove-NetFirewallRule -DisplayName '$RuleName'") {
            Write-Host "  + Firewall rule removed" -ForegroundColor Green
        } else {
            Write-Host "  ! The firewall rule was not removed (administrator approval declined)." -ForegroundColor Yellow
        }
    }
    Write-Host "  + Phone access is off. Click The Logos icon to restart it." -ForegroundColor Green
    Write-Host ""
    exit 0
}

# --- Passcode -------------------------------------------------------------------------------
$passcode = Get-EnvValue 'LOGOS_PHONE_PASSCODE'
if (-not $passcode -or $passcode.Length -lt 6 -or $NewPasscode) {
    # Eight random digits (easy to type on a phone; repeated wrong guesses lock out).
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $byte = New-Object byte[] 1
    $digits = New-Object System.Collections.Generic.List[int]
    while ($digits.Count -lt 8) {
        $rng.GetBytes($byte)
        if ($byte[0] -lt 250) { $digits.Add($byte[0] % 10) }  # 250 = 25 x 10: no bias
    }
    $rng.Dispose()
    $passcode = -join $digits
    Set-EnvValue 'LOGOS_PHONE_PASSCODE' $passcode
}
Set-EnvValue 'LOGOS_PHONE_ACCESS' '1'

# --- Network: the firewall rule applies to private (home) networks only ------------------------
$public = @(Get-NetConnectionProfile | Where-Object { $_.IPv4Connectivity -ne 'Disconnected' -and $_.NetworkCategory -eq 'Public' })
foreach ($network in $public) {
    Write-Host "  ! Windows treats '$($network.Name)' ($($network.InterfaceAlias)) as a PUBLIC network," -ForegroundColor Yellow
    Write-Host "    so your phone cannot connect over it. Mark it Private only if it is your own home Wi-Fi." -ForegroundColor Yellow
    $answer = Read-Host "    Mark '$($network.Name)' as a Private (home) network now? (y/n)"
    if ($answer -match '^(y|yes)$') {
        if (Invoke-Elevated "Set-NetConnectionProfile -InterfaceIndex $($network.InterfaceIndex) -NetworkCategory Private") {
            Write-Host "  + '$($network.Name)' is now a Private network" -ForegroundColor Green
        } else {
            Write-Host "  ! Not changed (administrator approval declined)." -ForegroundColor Yellow
        }
    } else {
        Write-Host "    Left as Public. Change it later in Settings > Network & internet > Wi-Fi > $($network.Name) > Private network." -ForegroundColor DarkGray
    }
}

if (-not (Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue)) {
    $rule = "New-NetFirewallRule -DisplayName '$RuleName' -Description 'Lets phones on your home Wi-Fi reach The Logos (passcode required). Remove with phone-access.ps1 -Off.' -Direction Inbound -Protocol TCP -LocalPort $Port -Profile Private -Action Allow | Out-Null"
    if (Invoke-Elevated $rule) {
        Write-Host "  + Firewall: port $Port allowed on private networks only" -ForegroundColor Green
    } else {
        Write-Host "  ! The firewall rule was not created (administrator approval declined); phones cannot connect." -ForegroundColor Yellow
    }
} else {
    Write-Host "  + Firewall rule already in place" -ForegroundColor Green
}

# --- Where to connect -------------------------------------------------------------------------
$addresses = @(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } |
    ForEach-Object { $_.IPv4Address.IPAddress })

Write-Host ""
Write-Host "  Phone access is ON. Click The Logos icon to restart it, then on your phone (same Wi-Fi):" -ForegroundColor White
foreach ($address in $addresses) { Write-Host "      http://${address}:$Port" -ForegroundColor Cyan }
Write-Host "  Passcode: $passcode" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Easier: in The Logos on this PC, open Settings > System status > Phone > Show QR code," -ForegroundColor White
Write-Host "  and scan it with the phone's camera (signs the phone in, no typing)." -ForegroundColor White
Write-Host "  The phone asks for the passcode once and remembers it for 30 days." -ForegroundColor DarkGray
Write-Host "  Your PC's address can change when the router restarts; The Logos's window shows the current one." -ForegroundColor DarkGray
Write-Host "  New passcode: .\phone-access.ps1 -NewPasscode    Turn off: .\phone-access.ps1 -Off" -ForegroundColor DarkGray
Write-Host ""

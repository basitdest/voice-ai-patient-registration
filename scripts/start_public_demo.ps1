<#
.SYNOPSIS
Runs the API locally and exposes it on a public HTTPS URL with a Cloudflare quick tunnel.

.DESCRIPTION
Starts uvicorn on a local port and a free Cloudflare quick tunnel (no Cloudflare
account needed). The tunnel gives a random https://<words>.trycloudflare.com URL.
That URL changes whenever the tunnel restarts, so this script writes it to
PUBLIC_BASE_URL in .env and, with -Provision, runs scripts/provision_vapi.py so
the Vapi assistant's webhook points at the new URL.

This is meant for trying the phone agent from your own machine. Your computer
must stay on and both processes running while someone is calling. For a review
window, a permanent deployment is more reliable (see README, "Deployment").

Requires: Python virtualenv at .venv and a .env file (copy .env.example).
The first run downloads cloudflared.exe into .tools/ (git-ignored).

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\start_public_demo.ps1 -Provision

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\start_public_demo.ps1 -Stop
#>
param(
    [int]$Port = 8000,
    [switch]$Provision,
    [switch]$Stop
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$ToolsDir = Join-Path $Root ".tools"
$LogDir = Join-Path $ToolsDir "logs"
$ServerPidFile = Join-Path $ToolsDir "server.pid"
$TunnelPidFile = Join-Path $ToolsDir "tunnel.pid"
$Cloudflared = Join-Path $ToolsDir "cloudflared.exe"
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$EnvFile = Join-Path $Root ".env"

function Test-HttpOk([string]$Url, [int]$TimeoutSeconds = 5) {
    # .NET HTTP client instead of Invoke-WebRequest so TLS 1.2 and timeouts
    # behave the same on Windows PowerShell 5.1 and PowerShell 7.
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    try {
        $request = [System.Net.HttpWebRequest]::Create($Url)
        $request.Method = "GET"
        $request.Timeout = $TimeoutSeconds * 1000
        $response = $request.GetResponse()
        $status = [int]$response.StatusCode
        $response.Close()
        return ($status -eq 200)
    } catch {
        return $false
    }
}

function Stop-ProcessFromPidFile([string]$PidFile, [string]$Label) {
    if (Test-Path $PidFile) {
        $processId = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($processId) {
            $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
            if ($process) {
                Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
                Write-Host "Stopped $Label (PID $processId)."
            }
        }
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
}

if ($Stop) {
    Stop-ProcessFromPidFile $TunnelPidFile "tunnel"
    Stop-ProcessFromPidFile $ServerPidFile "server"
    exit 0
}

if (-not (Test-Path $Python)) {
    Write-Error "Python virtualenv not found at $Python. Run: python -m venv .venv; .venv\Scripts\python -m pip install -r requirements-dev.txt"
}
if (-not (Test-Path $EnvFile)) {
    Write-Error ".env not found. Copy .env.example to .env and fill in the values first."
}

New-Item -ItemType Directory -Force $LogDir | Out-Null

# Clear out a previous run so we do not reuse stale processes or a stale URL.
if ((Test-Path $ServerPidFile) -or (Test-Path $TunnelPidFile)) {
    Stop-ProcessFromPidFile $TunnelPidFile "previous tunnel"
    Stop-ProcessFromPidFile $ServerPidFile "previous server"
}
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    Write-Error "Port $Port is already in use. Stop that process or pass -Port with a free port."
}
Remove-Item (Join-Path $LogDir "*.log") -Force -ErrorAction SilentlyContinue

if (-not (Test-Path $Cloudflared)) {
    Write-Host "Downloading cloudflared..."
    $ErrorActionPreference = "Continue"  # curl progress on stderr must not stop the script
    & curl.exe -sSL --fail -o $Cloudflared "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
    $downloadExit = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($downloadExit -ne 0 -or -not (Test-Path $Cloudflared)) {
        Write-Error "Could not download cloudflared.exe. Download it manually into $ToolsDir."
    }
}

# 1. API server
Write-Host "Starting API on http://127.0.0.1:$Port ..."
$server = Start-Process -FilePath $Python `
    -ArgumentList @("-X", "utf8", "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port") `
    -WorkingDirectory $Root `
    -RedirectStandardOutput (Join-Path $LogDir "server.out.log") `
    -RedirectStandardError (Join-Path $LogDir "server.err.log") `
    -WindowStyle Hidden -PassThru
Set-Content -Path $ServerPidFile -Value $server.Id -Encoding ascii

$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 500
    if (Test-HttpOk "http://127.0.0.1:$Port/health" 2) { $ready = $true; break }
    if ($server.HasExited) { break }
}
if (-not $ready) {
    Write-Host "The API did not start. Last lines of .tools\logs\server.err.log:"
    Get-Content (Join-Path $LogDir "server.err.log") -Tail 20 -ErrorAction SilentlyContinue
    exit 1
}

# 2. Public HTTPS tunnel
Write-Host "Opening a Cloudflare quick tunnel..."
$tunnel = Start-Process -FilePath $Cloudflared `
    -ArgumentList @("tunnel", "--url", "http://127.0.0.1:$Port", "--no-autoupdate", "--logfile", (Join-Path $LogDir "cloudflared.log")) `
    -WorkingDirectory $Root `
    -RedirectStandardOutput (Join-Path $LogDir "cloudflared.out.log") `
    -RedirectStandardError (Join-Path $LogDir "cloudflared.err.log") `
    -WindowStyle Hidden -PassThru
Set-Content -Path $TunnelPidFile -Value $tunnel.Id -Encoding ascii

$tunnelUrl = $null
for ($i = 0; $i -lt 40 -and -not $tunnelUrl; $i++) {
    Start-Sleep -Seconds 1
    foreach ($log in "cloudflared.err.log", "cloudflared.out.log", "cloudflared.log") {
        $path = Join-Path $LogDir $log
        if (Test-Path $path) {
            $match = Select-String -Path $path -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" -ErrorAction SilentlyContinue | Select-Object -First 1
            if ($match) { $tunnelUrl = $match.Matches[0].Value; break }
        }
        if ($tunnel.HasExited) { break }
    }
}
if (-not $tunnelUrl) {
    Write-Host "The tunnel did not report a URL. Last lines of .tools\logs\cloudflared.err.log:"
    Get-Content (Join-Path $LogDir "cloudflared.err.log") -Tail 20 -ErrorAction SilentlyContinue
    exit 1
}

# The URL is reported before Cloudflare's DNS record for it goes live, which
# usually takes under a minute but can take a little longer.
$reachable = $false
for ($i = 0; $i -lt 45 -and -not $reachable; $i++) {
    if (Test-HttpOk "$tunnelUrl/health" 4) { $reachable = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $reachable) {
    Write-Host "The tunnel URL $tunnelUrl did not answer yet. Give it a minute and check $tunnelUrl/health, or re-run the script."
}

# 3. Save the URL so the provisioning script and README stay in sync.
$lines = Get-Content $EnvFile
$updated = $false
$lines = foreach ($line in $lines) {
    if ($line -match "^PUBLIC_BASE_URL=") { "PUBLIC_BASE_URL=$tunnelUrl"; $updated = $true } else { $line }
}
if (-not $updated) { $lines += "PUBLIC_BASE_URL=$tunnelUrl" }
[System.IO.File]::WriteAllLines($EnvFile, [string[]]$lines, (New-Object System.Text.UTF8Encoding($false)))

Write-Host ""
Write-Host "Public API:   $tunnelUrl"
Write-Host "Dashboard:    $tunnelUrl/dashboard"
Write-Host "API docs:     $tunnelUrl/docs"
Write-Host "Webhook:      $tunnelUrl/voice/vapi"
Write-Host "Saved PUBLIC_BASE_URL in .env."
Write-Host "Keep this computer on. Stop both processes with: powershell -ExecutionPolicy Bypass -File scripts\start_public_demo.ps1 -Stop"
Write-Host ""

if ($Provision) {
    Write-Host "Re-pointing the Vapi assistant at the new URL..."
    & $Python -X utf8 (Join-Path $PSScriptRoot "provision_vapi.py")
    exit $LASTEXITCODE
} else {
    Write-Host "Next: run  .venv\Scripts\python -X utf8 scripts\provision_vapi.py  to point Vapi at this URL."
}

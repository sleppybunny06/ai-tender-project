<#
.SYNOPSIS
  Crawl GeM, CPPP and Jharkhand from this PC and send the tenders to the hosted backend.
  Run by the "Tender Desk crawl" scheduled task (see docs/deploy.md, "Local runner").

.DESCRIPTION
  The portals refuse connections from outside India, so the hosted backend can't crawl them.
  This runs the local runner (python -m sources.runner_cli) on an Indian PC instead.
  The runner token comes from $env:RUNNER_TOKEN or the git-ignored secrets file, never from the
  task definition. Output goes to a dated log; logs older than 30 days are deleted.

.PARAMETER Check
  Verify the token, Python and the backend without crawling.
#>
param(
    [string]$Api = "https://tender-api-9erm.onrender.com",
    [string]$SecretsFile = (Join-Path $PSScriptRoot "..\..\..\private-data\deploy-secrets.txt"),
    [string]$LogDir = (Join-Path $PSScriptRoot "..\..\..\private-data\runner-logs"),
    [switch]$Check
)

$ErrorActionPreference = "Continue"
$backend = Resolve-Path (Join-Path $PSScriptRoot "..")
$python = Join-Path $backend ".venv\Scripts\python.exe"
New-Item -ItemType Directory -Force $LogDir | Out-Null
$log = Join-Path $LogDir ("crawl-{0:yyyy-MM-dd_HHmm}.log" -f (Get-Date))
function Write-Log([string]$text) { "{0:HH:mm:ss} {1}" -f (Get-Date), $text | Tee-Object -FilePath $log -Append }

# Token: environment first, then the secrets file.
$token = $env:RUNNER_TOKEN
if (-not $token -and (Test-Path $SecretsFile)) {
    $m = Select-String -Path $SecretsFile -Pattern '^RUNNER_TOKEN=(.+)$' | Select-Object -First 1
    if ($m) { $token = $m.Matches[0].Groups[1].Value.Trim() }
}
if (-not $token) { Write-Log "ERROR: no RUNNER_TOKEN in the environment or $SecretsFile"; exit 2 }
if (-not (Test-Path $python)) { Write-Log "ERROR: Python venv not found at $python"; exit 2 }

# The free host sleeps when idle; the first request wakes it (can take a minute).
$awake = $false
foreach ($i in 1..8) {
    try {
        if ((Invoke-WebRequest -Uri "$Api/health" -UseBasicParsing -TimeoutSec 60).StatusCode -eq 200) { $awake = $true; break }
    } catch { }
    Start-Sleep -Seconds 15
}
if (-not $awake) { Write-Log "ERROR: backend $Api did not answer /health"; exit 3 }
Write-Log "backend is up: $Api"

if ($Check) {
    try {
        Invoke-WebRequest -Uri "$Api/ingest/watchlist" -Headers @{ "X-Runner-Token" = $token } -UseBasicParsing -TimeoutSec 60 | Out-Null
        Write-Log "check OK: token accepted, Python at $python"
        exit 0
    } catch {
        Write-Log "ERROR: backend refused the runner token ($($_.Exception.Message))"
        exit 4
    }
}

$env:RUNNER_TOKEN = $token
$env:PYTHONUNBUFFERED = "1"
Push-Location $backend
Write-Log "crawl started"
& $python -m sources.runner_cli --api $Api --sources gem jharkhand cppp --delay 3 2>&1 | ForEach-Object { Write-Log "$_" }
$code = $LASTEXITCODE
Pop-Location
Write-Log "crawl finished, exit code $code"

Get-ChildItem $LogDir -Filter "crawl-*.log" | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item -Force -ErrorAction SilentlyContinue
exit $code

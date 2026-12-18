$ErrorActionPreference = "Stop"

$RepoRoot = "D:\partslingers-web"
$LogDir = Join-Path $RepoRoot "logs"
$LogFile = Join-Path $LogDir "inventory_sync.log"
$LockFile = Join-Path $LogDir "inventory_sync.lock"

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null

if (Test-Path $LockFile) {
    $existingPidText = (Get-Content $LockFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    $existingPid = 0
    if ([int]::TryParse($existingPidText, [ref]$existingPid) -and $existingPid -gt 0) {
        $proc = Get-Process -Id $existingPid -ErrorAction SilentlyContinue
        if ($proc) {
            $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
            Add-Content -Path $LogFile -Value "[$ts] SKIPPED: Sync already running (PID $existingPid)."
            exit 0
        }
    }
    Remove-Item $LockFile -Force -ErrorAction SilentlyContinue
}

Set-Content -Path $LockFile -Value $PID -Encoding Ascii

try {
    $startTs = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $LogFile -Value "[$startTs] START: eBay inventory sync & deploy"

    Push-Location $RepoRoot
    try {
        $output = & uv run (Join-Path $RepoRoot "scripts\sync_and_deploy.py") --sync-ebay 2>&1
        $exitCode = $LASTEXITCODE
    } finally {
        Pop-Location
    }

    $summaryLines = $output | Where-Object {
        $_ -match "Retrieved \d+ active items|Fetching GetItem|Enrichment up to date|Validated JSON-LD|No changes to deploy|gh-pages -> gh-pages|IndexNow|ERROR|RuntimeError|Traceback"
    }
    foreach ($line in $summaryLines) {
        Add-Content -Path $LogFile -Value "  $line"
    }

    $endTs = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    if ($exitCode -ne 0) {
        Add-Content -Path $LogFile -Value "[$endTs] FAILED (exit $exitCode)"
        exit $exitCode
    }
    Add-Content -Path $LogFile -Value "[$endTs] DONE (exit 0)"
} finally {
    Remove-Item $LockFile -Force -ErrorAction SilentlyContinue
}

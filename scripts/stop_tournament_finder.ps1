# ============================================================
# Tournament Finder - Daemon stoppen
#
# Beendet laufende Tournament-Finder-Prozesse (Launcher + Python)
# und prueft, ob der Web-Port freigegeben ist.
#
# Ausfuehren mit:
#   powershell -ExecutionPolicy Bypass -File scripts\stop_tournament_finder.ps1
# ============================================================

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path $PSScriptRoot -Parent
$ConfigPath  = Join-Path $ProjectRoot "config.yaml"
$VenvScripts = Join-Path $ProjectRoot ".venv\Scripts"

# --- Web-Port aus config.yaml lesen (Fallback 8080) ---
$webPort = 8080
if (Test-Path $ConfigPath) {
    $py = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (Test-Path $py) {
        try {
            $env:TF_CONFIG_PATH = $ConfigPath
            $out = & $py -c @"
import os, yaml
d = yaml.safe_load(open(os.environ['TF_CONFIG_PATH'], encoding='utf-8')) or {}
w = d.get('web') or {}
print(w.get('port', 8080))
"@
            $line = @($out | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) | Select-Object -First 1
            if ($line) { $webPort = [int]$line.Trim() }
        } catch {
            Write-Host "config.yaml konnte nicht gelesen werden, nutze Port $webPort." -ForegroundColor Yellow
        }
    }
}

function Get-ProjectProcesses {
    Get-CimInstance Win32_Process | Where-Object {
        $_.Name -in @("tournament-finder.exe", "python.exe") -and
        $_.CommandLine -and
        $_.CommandLine -like "*$VenvScripts*tournament-finder*"
    }
}

# --- 1) Projekt-Prozesse sammeln ---
$pids = @(Get-ProjectProcesses | Select-Object -ExpandProperty ProcessId)

# --- 2) Zusaetzlich Listener auf dem Web-Port (falls vorhanden) ---
$listener = Get-NetTCPConnection -LocalPort $webPort -State Listen -ErrorAction SilentlyContinue
foreach ($conn in @($listener)) {
    $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
    if ($proc -and $proc.ProcessName -in @("python", "tournament-finder")) {
        $pids += $conn.OwningProcess
    }
}
$pids = @($pids | Sort-Object -Unique)

if ($pids.Count -eq 0) {
    Write-Host "Tournament Finder laeuft nicht." -ForegroundColor Yellow
    exit 0
}

# --- Beenden ---
foreach ($procId in $pids) {
    # Kann durch das Beenden des Elternprozesses bereits weg sein
    if (-not (Get-Process -Id $procId -ErrorAction SilentlyContinue)) { continue }
    try {
        Stop-Process -Id $procId -Force -ErrorAction Stop
        Write-Host "Prozess $procId beendet."
    } catch {
        if (Get-Process -Id $procId -ErrorAction SilentlyContinue) {
            Write-Host "Prozess $procId konnte nicht beendet werden: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
}

# --- Kurz warten und pruefen ---
Start-Sleep -Milliseconds 800
$stillRunning = @(Get-ProjectProcesses)
if ($stillRunning.Count -gt 0) {
    Write-Host "Achtung: Es laufen noch Prozesse: $($stillRunning.ProcessId -join ', ')" -ForegroundColor Red
    exit 1
}

Write-Host "Tournament Finder gestoppt." -ForegroundColor Green
if (Get-NetTCPConnection -LocalPort $webPort -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Hinweis: Port $webPort ist weiterhin belegt (anderer Prozess)." -ForegroundColor Yellow
}
exit 0

# ============================================================
# Tournament Finder - Daemon starten
#
# Startet den Daemon (inkl. Web-Server) versteckt im Hintergrund,
# sofern er nicht bereits laeuft.
#
# Ausfuehren mit:
#   powershell -ExecutionPolicy Bypass -File scripts\start_tournament_finder.ps1
# ============================================================

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path $PSScriptRoot -Parent
$ConfigPath  = Join-Path $ProjectRoot "config.yaml"
$Exe         = Join-Path $ProjectRoot ".venv\Scripts\tournament-finder.exe"
$VenvScripts = Join-Path $ProjectRoot ".venv\Scripts"

# --- Web-Konfiguration lesen (Port/Enabled) ---
$webEnabled = $true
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
print(w.get('enabled', True))
print(w.get('port', 8080))
"@
            $lines = @($out | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
            if ($lines.Count -ge 2) {
                $webEnabled = $lines[0].Trim().ToLower() -notin @("false", "0", "no")
                $webPort = [int]$lines[1].Trim()
            }
        } catch {
            Write-Host "config.yaml konnte nicht gelesen werden, nutze Standardwerte." -ForegroundColor Yellow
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

# --- Laeuft der Daemon schon? ---
$existing = @(Get-ProjectProcesses)
$listener = $null
if ($webEnabled) {
    $listener = Get-NetTCPConnection -LocalPort $webPort -State Listen -ErrorAction SilentlyContinue
}
if ($existing.Count -gt 0 -or $listener) {
    Write-Host "Tournament Finder laeuft bereits." -ForegroundColor Yellow
    if ($listener) {
        Write-Host "Web-Dashboard: http://127.0.0.1:$webPort/"
    }
    exit 0
}

if (-not (Test-Path $Exe)) {
    Write-Host "Fehler: $Exe wurde nicht gefunden." -ForegroundColor Red
    Write-Host "Bitte zuerst die Abhaengigkeiten installieren: uv sync" -ForegroundColor Yellow
    exit 1
}

# --- Starten (versteckt, wie der Autostart) ---
Start-Process -FilePath $Exe -ArgumentList "--daemon" `
    -WorkingDirectory $ProjectRoot -WindowStyle Hidden

# --- Kurz warten und pruefen ---
$started = $false
for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    if (@(Get-ProjectProcesses).Count -gt 0) { $started = $true; break }
}
if (-not $started) {
    Write-Host "Daemon konnte nicht gestartet werden. Siehe tournament-finder.log." -ForegroundColor Red
    exit 1
}

if ($webEnabled) {
    for ($i = 0; $i -lt 20; $i++) {
        if (Get-NetTCPConnection -LocalPort $webPort -State Listen -ErrorAction SilentlyContinue) { break }
        Start-Sleep -Milliseconds 500
    }
    if (Get-NetTCPConnection -LocalPort $webPort -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "Tournament Finder gestartet." -ForegroundColor Green
        Write-Host "Web-Dashboard: http://127.0.0.1:$webPort/"
    } else {
        Write-Host "Tournament Finder gestartet, Web-Server lauscht aber noch nicht auf Port $webPort." -ForegroundColor Yellow
        Write-Host "Siehe tournament-finder.log."
    }
} else {
    Write-Host "Tournament Finder gestartet (Web-Server deaktiviert)." -ForegroundColor Green
}

# ============================================================
# Tournament Finder - Cloudflare-Tunnel fuer Internet-Zugriff
#
# Startet einen Cloudflare-Quick-Tunnel zum lokalen Web-Server,
# wartet auf die oeffentliche URL und oeffnet sie im Browser.
# Der Quick-Tunnel-aufenthalt ist nur solange dieser Prozess laeuft;
# die URL aendert sich bei jedem Neustart (fuer feste URLs einen
# benannten Cloudflare-Tunnel verwenden).
#
# Voraussetzung: cloudflared installiert, z.B.
#   winget install --id Cloudflare.cloudflared
#
# Ausfuehren mit:
#   powershell -ExecutionPolicy Bypass -File scripts\tunnel_cloudflare.ps1
# ============================================================

param(
    [int]$Port = 0,          # 0 = aus config.yaml lesen
    [string]$Secret = ""     # leer = aus config.yaml lesen (Passwort oder Token)
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path $PSScriptRoot -Parent
$ConfigPath  = Join-Path $ProjectRoot "config.yaml"
$VenvPython  = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

# --- Werte aus config.yaml holen (ueber das Projekt-python) ---
if ($Port -eq 0 -or [string]::IsNullOrWhiteSpace($Secret)) {
    if (-not (Test-Path $VenvPython)) {
        Write-Host "Hinweis: .venv nicht gefunden - bitte zuerst 'uv sync' ausfuehren" -ForegroundColor Yellow
        Write-Host "oder Werte per Parameter ueben: -Port 8080 -Secret DEIN-HEIMLICHES-PASSWORT" -ForegroundColor Yellow
    } elseif (Test-Path $ConfigPath) {
        $env:PYYAML_FORCE_LIBYAML = "0"
        $env:TF_CONFIG_PATH = $ConfigPath
        try {
            $lines = & $VenvPython -c @"
import os, yaml
d = yaml.safe_load(open(os.environ['TF_CONFIG_PATH'], encoding='utf-8')) or {}
w = d.get('web') or {}
print(w.get('port', 8080))
print(w.get('password') or w.get('token', ''))
"@
            $lines = @($lines | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
            if ($Port -eq 0 -and $lines.Count -ge 1) { $Port = [int]$lines[0].Trim() }
            if ([string]::IsNullOrWhiteSpace($Secret) -and $lines.Count -ge 2) { $Secret = $lines[1].Trim() }
        } catch {
            Write-Host "config.yaml konnte nicht gelesen werden: $_" -ForegroundColor Yellow
        }
    }
}

if ($Port -eq 0) { $Port = 8080 }

# --- cloudflared vorhanden? ---
$cf = Get-Command cloudflared -ErrorAction SilentlyContinue
if (-not $cf) {
    Write-Host "cloudflared wurde nicht gefunden." -ForegroundColor Red
    Write-Host "Installation z.B. mit:  winget install --id Cloudflare.cloudflared" -ForegroundColor Yellow
    exit 1
}

# --- Daemon laeuft? (nur Hinweis, kein Abbruch) ---
$daemon = Get-Process -Name "tournament-finder" -ErrorAction SilentlyContinue
if (-not $daemon) {
    Write-Host "Hinweis: Der Tournament-Finder-Daemon scheint nicht zu laufen." -ForegroundColor Yellow
    Write-Host "Der Tunnel wird trotzdem gestartet; der Browser zeigt sonst eine Verbindungsfehlerseite." -ForegroundColor Yellow
}

# --- Tunnel starten (stdout/stderr in Temp-Dateien) ---
$outFile = Join-Path $env:TEMP ("tf-cloudflared-out-" + $PID + ".txt")
$errFile = Join-Path $env:TEMP ("tf-cloudflared-err-" + $PID + ".txt")
Remove-Item $outFile, $errFile -ErrorAction SilentlyContinue

Write-Host "Starte Cloudflare-Tunnel zu http://127.0.0.1:$Port ..." -ForegroundColor Cyan
$proc = Start-Process -FilePath "cloudflared" `
    -ArgumentList @("tunnel", "--url", "http://127.0.0.1:$Port") `
    -PassThru -NoNewWindow `
    -RedirectStandardOutput $outFile -RedirectStandardError $errFile

# --- Warten auf die oeffentliche URL (max. 60 Sekunden) ---
$tunnelUrl = $null
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 500
    foreach ($f in @($outFile, $errFile)) {
        if (Test-Path $f) {
            $content = Get-Content $f -Raw -ErrorAction SilentlyContinue
            if ($content) {
                $m = [regex]::Match($content, 'https://[a-z0-9\-]+\.trycloudflare\.com')
                if ($m.Success) { $tunnelUrl = $m.Value; break }
            }
        }
    }
    if ($tunnelUrl) { break }
    if ($proc.HasExited) {
        Write-Host "cloudflared wurde beendet (Exit-Code $($proc.ExitCode)). Ausgabe:" -ForegroundColor Red
        Get-Content $outFile, $errFile -ErrorAction SilentlyContinue | Select-Object -Last 20
        exit 1
    }
}

if (-not $tunnelUrl) {
    Write-Host "Keine Tunnel-URL innerhalb von 60 Sekunden gefunden. Ausgabe:" -ForegroundColor Red
    Get-Content $outFile, $errFile -ErrorAction SilentlyContinue | Select-Object -Last 20
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    exit 1
}

Write-Host ""
Write-Host "=== Tunnel aktiv ===" -ForegroundColor Green
Write-Host "Oeffentliche URL:  $tunnelUrl/" -ForegroundColor Green
if ([string]::IsNullOrWhiteSpace($Secret)) {
    Write-Host "Login-Passwort: siehe config.yaml (web.password bzw. web.token)" -ForegroundColor Yellow
} else {
    Write-Host "Login-Passwort wurde uebergeben - der Browser oeffnet die Login-Seite." -ForegroundColor Green
}
Write-Host ""
Write-Host "Wichtig: Die Quick-Tunnel-URL aendert sich bei jedem Neustart!" -ForegroundColor Yellow
Write-Host "Dieses Fenster geschlossen => Tunnel wird beendet. Mit Strg+C beenden." -ForegroundColor Yellow
Write-Host ""

# --- Browser oeffnen (Root leitet zum Login um) ---
Start-Process "$tunnelUrl/"

try {
    # Bis zum Beenden warten (Strg+C oder Schliessen des Fensters)
    Wait-Process -Id $proc.Id -ErrorAction SilentlyContinue
} finally {
    if (-not $proc.HasExited) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        Write-Host "Cloudflare-Tunnel beendet." -ForegroundColor Yellow
    }
    Remove-Item $outFile, $errFile -ErrorAction SilentlyContinue
}
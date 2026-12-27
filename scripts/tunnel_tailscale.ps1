# ============================================================
# Tournament Finder - Tailscale-Zugriff
#
# Oeffnet die lokale Web-Oberflaeche ueber die Tailscale-IP des
# eigenen Rechners. Tailscale muss installiert sein und der Rechner
# muss im Tailnet sein (sonst einmalig:  tailscale up).
#
# Ausfuehren mit:
#   powershell -ExecutionPolicy Bypass -File scripts\tunnel_tailscale.ps1
# ============================================================

param(
    [int]$Port = 0          # 0 = aus config.yaml lesen
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path $PSScriptRoot -Parent
$ConfigPath  = Join-Path $ProjectRoot "config.yaml"
$VenvPython  = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

# --- Port aus config.yaml holen ---
if ($Port -eq 0 -and (Test-Path $VenvPython) -and (Test-Path $ConfigPath)) {
    $env:PYYAML_FORCE_LIBYAML = "0"
    $env:TF_CONFIG_PATH = $ConfigPath
    try {
        $lines = & $VenvPython -c @"
import os, yaml
d = yaml.safe_load(open(os.environ['TF_CONFIG_PATH'], encoding='utf-8')) or {}
w = d.get('web') or {}
print(w.get('port', 8080))
"@
        $lines = @($lines | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
        if ($lines.Count -ge 1) { $Port = [int]$lines[0].Trim() }
    } catch {
        Write-Host "config.yaml konnte nicht gelesen werden: $_" -ForegroundColor Yellow
    }
}
if ($Port -eq 0) { $Port = 8080 }

# --- Tailscale vorhanden und verbunden? ---
$ts = Get-Command tailscale -ErrorAction SilentlyContinue
if (-not $ts) {
    Write-Host "Tailscale wurde nicht gefunden." -ForegroundColor Red
    Write-Host "Installation: https://tailscale.com/download/windows" -ForegroundColor Yellow
    exit 1
}

$ipOutput = & tailscale ip -4 2>$null
$ip = @($ipOutput | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' }) | Select-Object -First 1
if (-not $ip) {
    Write-Host "Tailscale ist nicht verbunden oder hat keine IPv4-Adresse." -ForegroundColor Red
    Write-Host "Bitte einmalig ausfuehren:  tailscale up" -ForegroundColor Yellow
    exit 1
}

$url = "http://${ip}:$Port/"
Write-Host "Oeffne Tailscale-Web-Oberflaeche: $url" -ForegroundColor Green
Write-Host "Login-Passwort: siehe config.yaml (web.password bzw. web.token)" -ForegroundColor Yellow

# --- Browser oeffnen ---
Start-Process $url
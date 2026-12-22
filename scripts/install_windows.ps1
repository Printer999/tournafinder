# ============================================================
# Tournament Finder - Installation unter Windows
#
# Fragt alle relevanten Einstellungen ab, schreibt die
# config.yaml und registriert einen Task-Scheduler-Eintrag,
# der den Daemon beim Anmelden startet (Hintergrund, versteckt).
#
# Ausfuehren mit:
#   powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
# ============================================================

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path $PSScriptRoot -Parent
$ConfigPath  = Join-Path $ProjectRoot "config.yaml"
$TaskName    = "TournamentFinder"

Write-Host "=== Tournament Finder Installation ===" -ForegroundColor Cyan
Write-Host ""

# --- Einstellungen abfragen (Defaults in eckigen Klammern) ---
function Ask($prompt, $default) {
    $answer = Read-Host "$prompt [$default]"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $default }
    return $answer.Trim()
}

# Vorschlag fuer einen zufaelligen ntfy-Topic-Namen (nur als Default)
$randSuffix = -join ((97..122) | Get-Random -Count 12 | ForEach-Object { [char]$_ })

$postalCode   = Ask "PLZ des Wohnorts"                       "89134"
$locationName = Ask "Ortsname"                                 "Arnegg/Blaustein"
$radiusKm     = Ask "Suchradius in km"                         "50"
$ntfyTopic    = Ask "ntfy.sh Topic (eigener Zufallsname)"       "tf-$randSuffix"
$priority     = Ask "ntfy Prioritaet (1-5)"                    "3"
$reminderDays = Ask "Tage vor Meldeschluss fuer Erinnerung"      "5"
$daysAhead    = Ask "Tage in die Zukunft suchen"                "90"
$scanTimes    = Ask "Scan-Uhrzeiten (Komma-getrennt, HH:MM)"   "09:00,21:00"
$webPort      = Ask "Web-Server Port (leer = Web aus)"          "8080"

# Wochentage optional
$daysInput = Read-Host "Wochentage beschraenken? (Werte wie 0,1,2 oder mon,wed,fri; leer = taeglich)"
$daysYaml = ""
if (-not [string]::IsNullOrWhiteSpace($daysInput)) {
    $map = @{ mon=0; tue=1; wed=2; thu=3; fri=4; sat=5; sun=6 }
    $nums = @()
    foreach ($part in $daysInput.Split(",")) {
        $p = $part.Trim().ToLower()
        if ($map.ContainsKey($p)) { $nums += $map[$p] }
        elseif ($p -match '^\d$') { $nums += [int]$p }
    }
    $nums = @($nums | Sort-Object -Unique)
    if ($nums.Count -gt 0) { $daysYaml = "  days_of_week: [$($nums -join ', ')]" }
}

# Scan-Zeiten als YAML-Liste
$timesYaml = ($scanTimes.Split(",") | ForEach-Object { '"' + $_.Trim() + '"' }) -join ", "

# Sicheres Web-Token generieren
$bytes = New-Object byte[] 24
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$webToken = [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_").TrimEnd("=")

if ([string]::IsNullOrWhiteSpace($ntfyTopic)) {
    Write-Host "Warnung: Kein ntfy-Topic gesetzt - Benachrichtigungen bleiben aus." -ForegroundColor Yellow
}

# Web-Flag und Port als Variablen berechnen (einfacher zu testen)
if ([string]::IsNullOrWhiteSpace($webPort)) {
    $webEnabled = "false"
    $webPortEffective = "8080"
} else {
    $webEnabled = "true"
    $webPortEffective = $webPort.Trim()
}

# --- config.yaml schreiben ---
$yaml = @"
# Tournament Finder Konfiguration (generiert von install_windows.ps1 am $(Get-Date -Format 'dd.MM.yyyy HH:mm'))

location:
  postal_code: "$($postalCode.Trim())"
  name: "$($locationName.Trim())"

search_radius_km: $($radiusKm.Trim())

date_range:
  days_ahead: $($daysAhead.Trim())
  days_behind: 7

ntfy:
  topic: "$($ntfyTopic.Trim())"
  priority: $($priority.Trim())
  tags: ["trophy", "badminton"]
  reminder_days_before: $($reminderDays.Trim())

scan_interval_days: 7

state_file: "state.json"
state_prune_days: 180
geocode_cache_file: "geocache.json"

database_file: "tournaments.db"

schedule:
  times: [$timesYaml]
$daysYaml

web:
  enabled: $webEnabled
  host: "127.0.0.1"
  port: $webPortEffective
  token: "$webToken"

notify_errors: true
error_notify_cooldown_minutes: 60

log_file: "tournament-finder.log"
"@

$yaml | Out-File -FilePath $ConfigPath -Encoding utf8
Write-Host "Konfiguration geschrieben: $ConfigPath" -ForegroundColor Green

# --- Abhaengigkeiten installieren ---
Push-Location $ProjectRoot
try {
    Write-Host "Installiere Abhaengigkeiten (uv sync)..."
    uv sync
} finally {
    Pop-Location
}

$exe = Join-Path $ProjectRoot ".venv\Scripts\tournament-finder.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Fehler: $exe wurde nicht gefunden. Laeuft 'uv' im PATH?" -ForegroundColor Red
    exit 1
}

# --- Task-Scheduler-Eintrag registrieren (Daemon beim Anmelden) ---
Write-Host "Registriere Task-Scheduler-Aufgabe '$TaskName'..."

$psCommand = "& '$exe' --daemon"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -Command $psCommand" `
    -WorkingDirectory $ProjectRoot

$trigger = New-ScheduledTaskTrigger -AtLogOn

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings `
    -Description "Tournament Finder: sucht Badminton-Turniere laut Zeitplan und benachrichtigt per ntfy.sh" `
    -Force | Out-Null

Write-Host ""
Write-Host "=== Installation abgeschlossen ===" -ForegroundColor Green
Write-Host "Der Daemon startet beim naechsten Anmelden automatisch."
Write-Host "Sofort starten mit:  Start-ScheduledTask -TaskName $TaskName"
Write-Host "Logs:                $ProjectRoot\tournament-finder.log"
if ($webEnabled -eq "true") {
    Write-Host "Web-Dashboard:       http://127.0.0.1:$webPortEffective/  (Token siehe config.yaml)"
}
Write-Host ""
Write-Host "Wichtig fuer Internet-Zugriff auf die Datenbank: siehe README-Abschnitt 'Ueber das Internet zugreifen'." -ForegroundColor Yellow
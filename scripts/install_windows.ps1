# ============================================================
# Tournament Finder - Installation unter Windows
#
# Fragt alle relevanten Einstellungen ab, schreibt die
# config.yaml und registriert den Autostart des Daemons:
# - Mit Admin-Rechten:  Task-Scheduler-Aufgabe (bequem, robust)
# - Ohne Admin-Rechte:  Eintrag im Autostart-Ordner (nutzerbezogen)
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

# --- Admin-Rechte feststellen ---
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
$hasAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($hasAdmin) {
    Write-Host "Administrator-Rechte erkannt." -ForegroundColor Green
} else {
    Write-Host "Keine Administrator-Rechte - es wird der Autostart-Ordner verwendet" -ForegroundColor Yellow
    Write-Host "(funktioniert ohne Admin, startet beim Anmelden im Hintergrund)." -ForegroundColor Yellow
}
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

# Browser-Login-Passwort: leer = automatisch zufällig generieren
$webPasswordInput = Read-Host "Web-Login-Passwort (leer = automatisch generieren)"
if ([string]::IsNullOrWhiteSpace($webPasswordInput)) {
    $pwBytes = New-Object byte[] 18
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($pwBytes)
    $webPassword = [Convert]::ToBase64String($pwBytes).Replace("+", "-").Replace("/", "_").TrimEnd("=")
    Write-Host "Zufaelliges Login-Passwort generiert (steht später in der config.yaml)." -ForegroundColor Yellow
} else {
    $webPassword = $webPasswordInput.Trim()
}

# Autostart-Methode: Admin -> Task-Scheduler, sonst Autostart-Ordner.
# Der Nutzer kann bestätigen/überstimmen.
$adminDefault = if ($hasAdmin) { "J" } else { "N" }
$adminAnswer = Read-Host "Autostart per Task-Scheduler (Admin)? $adminDefault/[N]"
if ([string]::IsNullOrWhiteSpace($adminAnswer)) { $adminAnswer = $adminDefault }
$useTaskScheduler = ($adminAnswer.Trim().ToLower() -in @("j", "ja", "y", "yes"))
if ($useTaskScheduler -and -not $hasAdmin) {
    Write-Host "Hinweis: Ohne Admin-Rechte schlage ich auf Autostart-Ordner zurueck." -ForegroundColor Yellow
    $useTaskScheduler = $false
}
$adminModeYaml = if ($useTaskScheduler) { "true" } else { "false" }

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

# Login-Passwort einmalig bereitstellen: bevorzugt in die Zwischenablage,
# falls das nicht moeglich ist (z. B. Session ohne Clipboard), einmal ausgeben.
if ($webEnabled -eq "true" -and -not [string]::IsNullOrWhiteSpace($webPassword)) {
    $clipboardOk = $false
    try {
        Set-Clipboard -Value $webPassword -ErrorAction Stop
        $clipboardOk = ((Get-Clipboard -Raw -ErrorAction Stop) -eq $webPassword)
    } catch {
        $clipboardOk = $false
    }
    if ($clipboardOk) {
        Write-Host "Login-Passwort wurde in die Zwischenablage kopiert." -ForegroundColor Green
    } else {
        Write-Host "Login-Passwort (nur einmal sichtbar, bitte notieren): $webPassword" -ForegroundColor Yellow
    }
}

# --- Vorhandenen Daemon BEENDEN, damit die neue Konfiguration (insb. das
# --- neue Login-Passwort) sofort wirksam wird. Ein laufender Daemon hält
# --- sonst nur das alte Passwort aus dem letzten Start im Speicher.
Write-Host ""
$stoppedSomething = $false

# 1) Task-Scheduler-Aufgabe stoppen (falls vorhanden + aktiv)
$existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existingTask -and $existingTask.State -ne "Disabled") {
    try {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction Stop
        Write-Host "Vorhandene Task-Scheduler-Aufgabe '$TaskName' gestoppt." -ForegroundColor Yellow
        $stoppedSomething = $true
    } catch {
        Write-Host "Task-Scheduler-Aufgabe konnte nicht gestoppt werden: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

# 2) Laufende Daemon-Prozesse beenden (Launcher + Python, nur --daemon)
$venvScripts = Join-Path $ProjectRoot ".venv\Scripts"
$daemonProcs = @(Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and
    $_.CommandLine -like "*--daemon*" -and
    ($_.CommandLine -like "*tournament-finder*" -or $_.CommandLine -like "*tournament_finder*")
})
foreach ($proc in $daemonProcs) {
    try {
        Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop
        Write-Host "Daemon-Prozess $($proc.ProcessId) beendet." -ForegroundColor Yellow
        $stoppedSomething = $true
    } catch {
        Write-Host "Prozess $($proc.ProcessId) konnte nicht beendet werden: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}
if ($stoppedSomething) {
    Start-Sleep -Milliseconds 800
    Write-Host "Alter Daemon gestoppt – nach der Installation wird ein frischer Daemon mit der neuen Konfiguration gestartet." -ForegroundColor Yellow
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
  password: "$webPassword"

notify_errors: true
error_notify_cooldown_minutes: 60

log_file: "tournament-finder.log"

# Autostart-Methode (nur Dokuzweck; die Installation hat schon gewaehlt):
# true = Task-Scheduler, false = Autostart-Ordner (ohne Admin-Rechte)
admin_mode: $adminModeYaml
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

# --- Autostart einrichten (Daemon beim Anmelden) ---
if ($useTaskScheduler) {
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

    Write-Host "Autostart: Task-Scheduler-Aufgabe '$TaskName' (beim Anmelden)." -ForegroundColor Green
} else {
    # Ohne Admin-Rechte: VBS-Starter im nutzerbezogenen Autostart-Ordner.
    # WScript.Shell.Run mit Fensterstyle 0 startet versteckt im Hintergrund.
    $startupDir = [Environment]::GetFolderPath("Startup")
    $vbsPath = Join-Path $startupDir "TournamentFinder.vbs"

    $vbsContent = @"
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = "$ProjectRoot"
shell.Run Chr(34) & "$exe" & Chr(34) & " --daemon", 0, False
"@
    # Unicode (UTF-16LE) schreiben: WSH erkennt das BOM und liest Umlaute
    # im Pfad korrekt.
    [System.IO.File]::WriteAllText($vbsPath, $vbsContent, [System.Text.Encoding]::Unicode)

    Write-Host "Autostart: $vbsPath (beim Anmelden, ohne Admin-Rechte)." -ForegroundColor Green
}

Write-Host ""
Write-Host "=== Installation abgeschlossen ===" -ForegroundColor Green

# --- Daemon direkt starten (nicht nur auf nächste Anmeldung warten) ---
$startNowAnswer = Read-Host "Daemon jetzt starten? [J/n]"
if ([string]::IsNullOrWhiteSpace($startNowAnswer) -or
    $startNowAnswer.Trim().ToLower() -in @("j", "ja", "y", "yes")) {
    try {
        if ($useTaskScheduler) {
            Start-ScheduledTask -TaskName $TaskName
        } else {
            Start-Process -FilePath $exe -ArgumentList "--daemon" `
                -WorkingDirectory $ProjectRoot -WindowStyle Hidden
        }
        Start-Sleep -Seconds 2
        Write-Host "Daemon gestartet." -ForegroundColor Green
    } catch {
        Write-Host "Daemon konnte nicht gestartet werden: $($_.Exception.Message)" -ForegroundColor Red
        if ($useTaskScheduler) {
            Write-Host "Manuell starten mit:  Start-ScheduledTask -TaskName $TaskName"
        } else {
            Write-Host "Manuell starten mit:  & '$exe' --daemon"
        }
    }
} else {
    Write-Host "Der Daemon startet beim naechsten Anmelden automatisch."
    if ($useTaskScheduler) {
        Write-Host "Sofort starten mit:  Start-ScheduledTask -TaskName $TaskName"
    } else {
        Write-Host "Sofort starten mit:  & '$exe' --daemon"
    }
}

Write-Host "Logs:                $ProjectRoot\tournament-finder.log"
if ($webEnabled -eq "true") {
    Write-Host "Web-Dashboard:       http://127.0.0.1:$webPortEffective/  (Login-Passwort siehe config.yaml: web.password)"
    Write-Host "Internet-Zugriff:    scripts\tunnel_cloudflare.ps1 oder scripts\tunnel_tailscale.ps1 ausfuehren"
}
Write-Host ""
Write-Host "Tipp: Konfiguration jederzeit per Terminal anpassen, z.B.:" -ForegroundColor Cyan
Write-Host "  tournament-finder config show          alle Einstellungen anzeigen"
Write-Host "  tournament-finder config set web.password <pw> --restart   Passwort ändern + Daemon neu starten"
Write-Host "  tournament-finder service restart      Daemon neu starten"
Write-Host ""
Write-Host "Wichtig fuer Internet-Zugriff auf die Datenbank: siehe README-Abschnitt 'Ueber das Internet zugreifen'." -ForegroundColor Yellow
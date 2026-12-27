# ============================================================
# Tournament Finder - Deinstallation unter Windows
#
# Entfernt den Autostart-Eintrag (Task-Scheduler-Aufgabe und/oder
# VBS-Starter im Autostart-Ordner). Die Datendateien
# (tournaments.db, config.yaml, Logs) bleiben erhalten.
#
# Ausfuehren mit:
#   powershell -ExecutionPolicy Bypass -File scripts\uninstall_windows.ps1
# ============================================================

$ErrorActionPreference = "Stop"

$TaskName = "TournamentFinder"

# --- Task-Scheduler-Aufgabe entfernen (falls vorhanden) ---
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Task-Scheduler-Aufgabe '$TaskName' entfernt." -ForegroundColor Green
} else {
    Write-Host "Keine Task-Scheduler-Aufgabe '$TaskName' gefunden." -ForegroundColor Yellow
}

# --- VBS-Starter im Autostart-Ordner entfernen (falls vorhanden) ---
$startupDir = [Environment]::GetFolderPath("Startup")
$vbsPath = Join-Path $startupDir "TournamentFinder.vbs"
if (Test-Path $vbsPath) {
    Remove-Item $vbsPath -Force
    Write-Host "Autostart-Starter entfernt: $vbsPath" -ForegroundColor Green
} else {
    Write-Host "Kein Autostart-Starter im Autostart-Ordner gefunden." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Datendateien (tournaments.db, config.yaml, Logs) wurden NICHT geloescht."
Write-Host "Falls aufraeumen gewuenscht: Dateien manuell im Projektverzeichnis loeschen."
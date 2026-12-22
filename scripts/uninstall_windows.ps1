# ============================================================
# Tournament Finder - Deinstallation unter Windows
#
# Entfernt den Task-Scheduler-Eintrag. Die Datendateien
# (tournaments.db, config.yaml, Logs) bleiben erhalten.
#
# Ausfuehren mit:
#   powershell -ExecutionPolicy Bypass -File scripts\uninstall_windows.ps1
# ============================================================

$ErrorActionPreference = "Stop"

$TaskName = "TournamentFinder"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Task-Scheduler-Aufgabe '$TaskName' entfernt." -ForegroundColor Green
} else {
    Write-Host "Keine Task-Scheduler-Aufgabe '$TaskName' gefunden." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Datendateien (tournaments.db, config.yaml, Logs) wurden NICHT geloescht."
Write-Host "Falls aufraeumen gewuenscht: Dateien manuell im Projektverzeichnis loeschen."
"""Daemon-Steuerung des Tournament Finders per Terminal (Windows).

Befehlsgruppe ``tournament-finder service``:

- ``status``   Läuft der Daemon? (Task-Scheduler + Prozesse + Web-Port)
- ``start``    Daemon starten (Task-Scheduler, falls registriert; sonst
               versteckter Hintergrundprozess)
- ``stop``     Task-Scheduler-Aufgabe stoppen und Daemon-Prozesse beenden
- ``restart``  stop + start (nach Konfigurationsänderungen, die einen
               Neustart brauchen – web.token/web.password nicht, die
               werden vom laufenden Daemon hot-reloadet)

Die Autostart-*Registrierung* (Task-Scheduler-Aufgabe bzw. VBS-Starter im
Autostart-Ordner) bleibt Sache von scripts/install_windows.ps1 /
scripts/uninstall_windows.ps1; diese Befehle steuern nur den laufenden
Zustand.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

TASK_NAME = "TournamentFinder"


# ---------------------------------------------------------------------------
# PowerShell-Helfer
# ---------------------------------------------------------------------------


def _ps(command: str, timeout: int = 60) -> subprocess.CompletedProcess:
    """PowerShell-Kommando ausführen (ohne Profil, Bypass)."""
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-Command", command],
        capture_output=True, text=True, timeout=timeout,
    )


def _windows_only() -> int | None:
    """Exit-Code liefern, wenn das Betriebssystem nicht Windows ist."""
    if os.name != "nt":
        print(
            "Die 'service'-Befehte sind nur unter Windows verfügbar "
            "(Task-Scheduler/Prozesssteuerung).\n"
            "Unter Linux/macOS: Daemon z.B. per systemd oder nohup starten.",
            file=sys.stderr,
        )
        return 1
    return None


# ---------------------------------------------------------------------------
# Zustand ermitteln
# ---------------------------------------------------------------------------


def task_exists() -> bool:
    """Ist die Task-Scheduler-Aufgabe registriert?"""
    result = _ps(
        f"if (Get-ScheduledTask -TaskName '{TASK_NAME}' "
        f"-ErrorAction SilentlyContinue) {{ 'YES' }}"
    )
    return result.returncode == 0 and "YES" in result.stdout


def task_state() -> str:
    """State der Task-Scheduler-Aufgabe ('', falls nicht vorhanden)."""
    if not task_exists():
        return ""
    result = _ps(
        f"(Get-ScheduledTask -TaskName '{TASK_NAME}').State"
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def find_daemon_processes() -> list[dict]:
    """Laufende Daemon-Prozesse über Name + Kommandozeile identifizieren.

    Gefiltert wird nach Prozessname (tournament-finder.exe / python.exe)
    UND '--daemon' im Kommandozeilen-Text – so bleiben Einmal-Läufe
    (tournament-finder --force), dieser CLI-Aufruf und die eigenen
    Abfrage-PowerShell-Helfer unberührt.
    """
    command = (
        "$procs = @(Get-CimInstance Win32_Process | Where-Object { "
        "$_.Name -in @('tournament-finder.exe', 'python.exe', 'pythonw.exe') -and "
        "$_.CommandLine -and $_.CommandLine -like '*--daemon*' -and "
        "($_.CommandLine -like '*tournament-finder*' -or "
        "$_.CommandLine -like '*tournament_finder*') "
        "}); "
        "$procs | Select-Object ProcessId, Name, CommandLine | "
        "ConvertTo-Json -Compress"
    )
    result = _ps(command)
    if result.returncode != 0 or not result.stdout.strip():
        return []
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):  # ConvertTo-Json bei einzelnem Objekt
        data = [data]
    return [
        {
            "pid": int(item.get("ProcessId", 0)),
            "name": str(item.get("Name", "")),
            "commandline": str(item.get("CommandLine", "")),
        }
        for item in data
        if item.get("ProcessId")
    ]


def port_listening(port: int) -> bool:
    """Lauscht ein Prozess auf dem angegebenen lokalen Port?"""
    result = _ps(
        f"if (Get-NetTCPConnection -LocalPort {int(port)} -State Listen "
        f"-ErrorAction SilentlyContinue) {{ 'YES' }}"
    )
    return result.returncode == 0 and "YES" in result.stdout


def _web_port() -> int | None:
    """Web-Port aus der Konfiguration lesen (None bei Fehler/deaktiviert)."""
    try:
        from .config import load_config
        config = load_config()
        if not config.web.enabled:
            return None
        return config.web.port
    except Exception:  # noqa: BLE001 – Status soll robust bleiben
        return None


# ---------------------------------------------------------------------------
# Aktionen
# ---------------------------------------------------------------------------


def _daemon_launch_command() -> list[str]:
    """Kommando, mit dem der Daemon gestartet werden kann."""
    scripts_dir = Path(sys.executable).parent
    exe_name = "tournament-finder.exe" if os.name == "nt" else "tournament-finder"
    exe = scripts_dir / exe_name
    if exe.exists():
        return [str(exe), "--daemon"]
    # Fallback: Modul-Start mit dem aktuellen Interpreter
    return [sys.executable, "-m", "tournament_finder", "--daemon"]


def start_daemon() -> tuple[bool, str]:
    """Daemon starten; (ok, meldung) zurückgeben."""
    guard = _windows_only()
    if guard is not None:
        return False, "Nicht unter Windows verfügbar."

    existing = find_daemon_processes()
    if existing:
        pids = ", ".join(str(p["pid"]) for p in existing)
        return True, f"Daemon läuft bereits (PID {pids})."

    if task_exists():
        result = _ps(f"Start-ScheduledTask -TaskName '{TASK_NAME}'")
        if result.returncode != 0:
            return False, (
                f"Task-Scheduler-Start fehlgeschlagen: "
                f"{result.stderr.strip() or 'unbekannter Fehler'}"
            )
        time.sleep(1.0)
        return True, "Daemon über Task-Scheduler gestartet."

    # Ohne Task-Scheduler-Aufgabe: versteckt im Hintergrund starten
    from .config import project_root
    launch = _daemon_launch_command()
    try:
        subprocess.Popen(
            launch,
            cwd=str(project_root()),
            creationflags=(
                subprocess.DETACHED_PROCESS
                | subprocess.CREATE_NEW_PROCESS_GROUP
                | subprocess.CREATE_NO_WINDOW
            ),
            close_fds=True,
        )
    except OSError as e:
        return False, f"Daemon konnte nicht gestartet werden: {e}"
    time.sleep(1.0)
    if find_daemon_processes():
        return True, "Daemon im Hintergrund gestartet."
    return True, ("Start beauftragt – Daemon-Prozess noch nicht sichtbar. "
                  "Log prüfen: tournament-finder.log")


def stop_daemon() -> tuple[bool, str]:
    """Daemon stoppen (Task-Scheduler + Prozesse); (ok, meldung)."""
    guard = _windows_only()
    if guard is not None:
        return False, "Nicht unter Windows verfügbar."

    messages: list[str] = []
    ok = True

    if task_exists():
        result = _ps(f"Stop-ScheduledTask -TaskName '{TASK_NAME}' "
                     f"-ErrorAction SilentlyContinue")
        if result.returncode != 0:
            ok = False
            messages.append(
                f"Task-Scheduler konnte nicht gestoppt werden: "
                f"{result.stderr.strip()}"
            )
        else:
            messages.append("Task-Scheduler-Aufgabe gestoppt.")

    processes = find_daemon_processes()
    for proc in processes:
        _ps(f"Stop-Process -Id {proc['pid']} -Force "
            f"-ErrorAction SilentlyContinue")
        # Nachprüfen, ob der Prozess wirklich noch existiert: Kinder
        # enden mitunter bereits zusammen mit dem Elternprozess – dann
        # schlägt Stop-Process fehl, obwohl das Ziel erledigt ist.
        still_alive = _ps(
            f"if (Get-Process -Id {proc['pid']} -ErrorAction SilentlyContinue) "
            f"{{ exit 1 }} else {{ exit 0 }}"
        ).returncode != 0
        if still_alive:
            ok = False
            messages.append(
                f"Prozess {proc['pid']} ({proc['name']}) konnte nicht "
                f"beendet werden – möglicherweise fehlen Rechte."
            )
        else:
            messages.append(f"Prozess {proc['pid']} beendet.")

    if not processes and not task_exists():
        return True, "Daemon läuft nicht (nichts zu tun)."

    # Kurz warten und nachprüfen
    time.sleep(0.8)
    remaining = find_daemon_processes()
    if remaining:
        ok = False
        messages.append(
            "Achtung: Es laufen noch Prozesse: "
            + ", ".join(str(p["pid"]) for p in remaining)
        )
    else:
        messages.append("Daemon gestoppt.")
    return ok, "\n".join(messages)


def restart_daemon() -> tuple[bool, str]:
    """Daemon neu starten (stop → kurze Pause → start)."""
    guard = _windows_only()
    if guard is not None:
        return False, "Nicht unter Windows verfügbar."

    was_running = bool(find_daemon_processes()) or task_exists()
    ok_stop, msg_stop = stop_daemon()
    time.sleep(0.5)
    ok_start, msg_start = start_daemon()
    messages = [msg_stop, msg_start]
    if not was_running:
        messages.append("(Es war kein Daemon aktiv – jetzt gestartet.)")
    return ok_stop and ok_start, "\n".join(messages)


def status() -> tuple[bool, str]:
    """Menschlich lesbare Statusübersicht."""
    guard = _windows_only()
    if guard is not None:
        return False, "Nicht unter Windows verfügbar."

    lines: list[str] = []
    processes = find_daemon_processes()

    if task_exists():
        state = task_state()
        lines.append(f"Task-Scheduler-Aufgabe '{TASK_NAME}': vorhanden (State: {state or '?'})")
    else:
        lines.append(f"Task-Scheduler-Aufgabe '{TASK_NAME}': nicht installiert "
                     f"(Installation: scripts\\install_windows.ps1)")

    if processes:
        pid_list = ", ".join(str(p["pid"]) for p in processes)
        lines.append(f"Daemon-Prozesse: läuft ({len(processes)}) – PID {pid_list}")
    else:
        lines.append("Daemon-Prozesse: keine")

    port = _web_port()
    if port is None:
        lines.append("Web-Server: deaktiviert (web.enabled=false)")
    elif port_listening(port):
        lines.append(f"Web-Server: lauscht auf http://127.0.0.1:{port}/")
    else:
        lines.append(f"Web-Server: Port {port} lauscht nicht "
                     f"(Daemon gestartet? Konfiguration nach Änderung neu geladen?)")

    return True, "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI-Gruppe
# ---------------------------------------------------------------------------


def run_service_command(argv: list[str]) -> int:
    """CLI-Gruppe 'tournament-finder service …' ausführen; Exit-Code liefern."""
    parser = argparse.ArgumentParser(
        prog="tournament-finder service",
        description="Daemon des Tournament Finders steuern (Windows).",
        epilog=(
            "Beispiele:\n"
            "  tournament-finder service status\n"
            "  tournament-finder service restart\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="BEFEHL")

    p_status = sub.add_parser("status", help="Status anzeigen")
    p_status.set_defaults(func=lambda a: _emit(status()))

    p_start = sub.add_parser("start", help="Daemon starten")
    p_start.set_defaults(func=lambda a: _emit(start_daemon()))

    p_stop = sub.add_parser("stop", help="Daemon stoppen")
    p_stop.set_defaults(func=lambda a: _emit(stop_daemon()))

    p_restart = sub.add_parser("restart", help="Daemon neu starten")
    p_restart.set_defaults(func=lambda a: _emit(restart_daemon()))

    args = parser.parse_args(argv)
    return int(args.func(args))


def _emit(result: tuple[bool, str]) -> int:
    ok, message = result
    if ok:
        print(message)
        return 0
    print(message, file=sys.stderr)
    return 1
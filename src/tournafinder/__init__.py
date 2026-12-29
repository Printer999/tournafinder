"""Hauptmodul fuer Tournafinder.

Unterstuetzt zwei Betriebsarten:
- Einmaliger Lauf:   tournafinder [--force] [--dry-run]
- Daemon (Hintergrundprozess, zeitgesteuert):  tournafinder --daemon
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

# Workaround fuer pyyaml auf Windows mit Python 3.15:
# Erzwingt das pure-Python fallback ohne C-Erweiterung
if sys.platform == "win32" and sys.version_info >= (3, 15):
    os.environ["PYYAML_FORCE_LIBYAML"] = "0"

from .config import AppConfig, load_config
from .db import TournamentDB
from .fetcher import fetch_registration_deadline, fetch_tournaments
from .filter import check_reminder, filter_tournaments
from .geolocation import configure_cache_file
from .ntfy import notify_error, notify_new_tournament, notify_reminder
from .scheduler import next_run, parse_days_of_week, parse_times

logger = logging.getLogger(__name__)

__version__ = "1.0.0"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Kommandozeilen-Argumente auswerten."""
    parser = argparse.ArgumentParser(
        prog="tournafinder",
        description=(
            "Findet Badminton-Turniere im Umkreis (dbv.turnier.de) und "
            "benachrichtigt per ntfy.sh."
        ),
        epilog=(
            "Befehlsgruppen:\n"
            "  tournafinder config …    Konfiguration per Terminal verwalten\n"
            "                                 (show, get, set, unset, wizard,\n"
            "                                  generate-password, generate-token)\n"
            "  tournafinder service …   Daemon steuern (Windows:\n"
            "                                  status, start, stop, restart)\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--config", type=Path, default=None,
        help="Pfad zur config.yaml (Standard: Projektverzeichnis oder cwd)",
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Scan-Intervall ueberspringen (fuer Tests/sofortigen Lauf)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Nur loggen: keine ntfy-Benachrichtigungen senden, Datenbank nicht schreiben",
    )
    parser.add_argument(
        "--daemon", action="store_true",
        help="Als Hintergrundprozess laufen und laut Zeitplan scannen",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Debug-Logging aktivieren",
    )
    parser.add_argument(
        "--version", action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser.parse_args(argv)


def _setup_logging(config: AppConfig | None, verbose: bool) -> None:
    """Logging auf stdout (und optional in Datei) konfigurieren."""
    level = logging.DEBUG if verbose else logging.INFO
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]

    if config is not None and config.log_file:
        try:
            log_path = Path(config.log_file)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            handlers.append(
                logging.FileHandler(log_path, encoding="utf-8")
            )
        except OSError as e:
            print(f"Warnung: Konnte Logdatei {config.log_file} nicht öffnen: {e}",
                  file=sys.stderr)

    logging.basicConfig(level=level, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                        handlers=handlers, force=True)


def _notify_error_with_cooldown(config: AppConfig, db: TournamentDB | None,
                                 error_text: str, context: str = "") -> None:
    """Fehler per ntfy melden – mit Cooldown, damit es nicht spammt."""
    logger.error("Fehler aufgetreten: %s", error_text)

    if not config.notify_errors or not config.ntfy.topic:
        return

    # Cooldown prüfen (Meta in der Datenbank)
    if db is not None:
        try:
            last_raw = db.get_meta("last_error_notify_at")
            if last_raw:
                last = datetime.fromisoformat(last_raw)
                cooldown = timedelta(minutes=config.error_notify_cooldown_minutes)
                if datetime.now() - last < cooldown:
                    logger.info(
                        "Fehler-Benachrichtigung im Cooldown (%d min) – wird übersprungen",
                        config.error_notify_cooldown_minutes,
                    )
                    return
            db.set_meta("last_error_notify_at", datetime.now().isoformat())
        except (ValueError, OSError) as e:
            logger.warning("Cooldown-Prüfung fehlgeschlagen: %s", e)

    notify_error(topic=config.ntfy.topic, error_message=error_text, context=context)


def run_scan(config: AppConfig, dry_run: bool = False,
             check_interval: bool = True, db: TournamentDB | None = None) -> None:
    """Einen kompletten Scan ausführen.

    Args:
        config: Konfiguration
        dry_run: Keine Benachrichtigungen senden, Datenbank nicht schreiben
        check_interval: scan_interval_days berücksichtigen (nur für Einmal-Läufe)
        db: Vorhandene Datenbankverwendung (wird sonst selbst geöffnet/geschlossen)
    """
    own_db = db is None
    if own_db:
        db = TournamentDB(config.database_file)

    started_at = datetime.now()
    today = date.today()

    try:
        logger.info("=== Tournafinder gestartet ===")
        if dry_run:
            logger.info("DRY-RUN-Modus: keine Benachrichtigungen, kein Datenbank-write")
        logger.info("Standort: %s (%s)", config.location.name, config.location.postal_code)
        logger.info("Suchradius: %d km", config.search_radius_km)

        # Suchzeitraum berechnen
        start_date = today - timedelta(days=config.date_range.days_behind)
        end_date = today + timedelta(days=config.date_range.days_ahead)
        logger.info("Suchzeitraum: %s bis %s",
                    start_date.strftime("%d.%m.%Y"), end_date.strftime("%d.%m.%Y"))

        # Scan-Intervall prüfen (nur im Einmal-Modus; der Daemon wird
        # durch den Zeitplan gesteuert)
        if check_interval:
            last_scan_raw = db.get_meta("last_scan")
            if last_scan_raw:
                try:
                    last_scan_date = date.fromisoformat(last_scan_raw)
                    days_since = (today - last_scan_date).days
                    if days_since < config.scan_interval_days:
                        logger.info(
                            "Letzter Scan vor %d Tagen. Intervall: %d Tage. "
                            "Scan uebersprungen. (--force erzwingt einen Scan)",
                            days_since, config.scan_interval_days,
                        )
                        return
                except ValueError:
                    logger.warning("Ungültiges last_scan-Meta (%r) – ignoriere Intervall",
                                   last_scan_raw)

        # Turniere abrufen
        logger.info("Hole Turniere...")
        tournaments = list(fetch_tournaments(
            postal_code=config.location.postal_code,
            distance_km=config.search_radius_km,
            start_date=start_date,
            end_date=end_date,
        ))
        logger.info("%d Turniere insgesamt gefunden", len(tournaments))

        # Filtere nach Standort und Datum (vor dem Deadline-Abruf, damit
        # nur Turniere im Radius einzeln abgefragt werden)
        result = filter_tournaments(
            tournaments=tournaments,
            postal_code=config.location.postal_code,
            radius_km=config.search_radius_km,
            start_date=start_date,
            end_date=end_date,
            reminder_days_before=config.ntfy.reminder_days_before,
            today=today,
        )
        logger.info("%d Turniere im Suchradius", len(result.new_tournaments))

        # Meldeschluesse nur fuer Turniere im Suchradius holen
        logger.info("Hole Meldeschluesse von Detail-Seiten...")
        deadline_count = 0
        for i, tournament in enumerate(result.new_tournaments):
            if not tournament.registration_deadline and tournament.url:
                deadline = fetch_registration_deadline(tournament.url)
                if deadline:
                    tournament.registration_deadline = deadline
                    deadline_count += 1
                    logger.debug("Meldeschluss fuer '%s': %s", tournament.name, deadline)
                # Rate-Limiting: kurze Pause zwischen Detail-Seiten-Abrufen
                if i < len(result.new_tournaments) - 1:
                    time.sleep(0.5)
        logger.info("%d von %d Turnieren mit Meldeschluss gefunden",
                    deadline_count, len(result.new_tournaments))

        # Alle gefundenen Turniere in der Datenbank speichern
        new_in_db = 0
        if not dry_run:
            for tournament in result.new_tournaments:
                if db.upsert_tournament(tournament, today):
                    new_in_db += 1
            logger.info("%d neue Turniere in Datenbank gespeichert (gesamt %d)",
                        new_in_db, db.count_tournaments())

        # Erinnerungen berechnen (Meldeschluss-Fenster)
        reminders: list[tuple] = []
        for tournament in result.new_tournaments:
            reminder = check_reminder(tournament, today, config.ntfy.reminder_days_before)
            if reminder:
                reminders.append(reminder)
        logger.info("%d Erinnerungsbedarf", len(reminders))

        notifications_sent = 0

        # Neue Turniere benachrichtigen (Duplikate über Datenbank filtern)
        for tournament in result.new_tournaments:
            already = db.is_notified(tournament.id) if not dry_run else False
            if already:
                continue

            logger.info("Neues Turnier: %s (%s)", tournament.name, tournament.location)

            if dry_run:
                logger.info("[Dry-Run] Würde benachrichtigen: %s", tournament.name)
                continue

            sent = notify_new_tournament(
                topic=config.ntfy.topic,
                tournament_name=tournament.name,
                location=tournament.location,
                start_date=tournament.start_date,
                url=tournament.url,
                priority=config.ntfy.priority,
                reminder_days_before=config.ntfy.reminder_days_before,
            )

            # Merkmal erst setzen, wenn der Versand erfolgreich war –
            # sonst geht die Benachrichtigung dauerhaft verloren.
            if sent:
                db.mark_notified(tournament.id, today)
                notifications_sent += 1

        # Erinnerungen senden
        for tournament, days_left in reminders:
            already = db.is_reminder_sent(tournament.id) if not dry_run else False
            if already:
                continue

            logger.info("Erinnerung: %s (Meldeschluss in %d Tagen)",
                        tournament.name, days_left)

            if dry_run:
                logger.info("[Dry-Run] Würde erinnern an: %s", tournament.name)
                continue

            sent = notify_reminder(
                topic=config.ntfy.topic,
                tournament_name=tournament.name,
                location=tournament.location,
                deadline=tournament.registration_deadline,
                url=tournament.url,
                days_left=days_left,
                priority=config.ntfy.priority + 1,
            )

            if sent:
                db.mark_reminder_sent(tournament.id, today)
                notifications_sent += 1

        # Erfolg aufzeichnen
        if not dry_run:
            db.set_meta("last_scan", today.isoformat())
            db.record_run(
                started_at=started_at,
                finished_at=datetime.now(),
                status="ok",
                message="",
                tournaments_found=len(tournaments),
                new_tournaments=new_in_db,
                notifications_sent=notifications_sent,
            )

        logger.info("=== Tournafinder beendet ===")

    except Exception as e:
        # Fehler in der Datenbank historisieren und per ntfy melden
        if not dry_run:
            try:
                db.record_run(
                    started_at=started_at,
                    finished_at=datetime.now(),
                    status="error",
                    message=f"{type(e).__name__}: {e}",
                )
            except Exception:  # noqa: BLE001
                logger.exception("Konnte Fehlerlauf nicht in Datenbank schreiben")
        _notify_error_with_cooldown(config, db, f"{type(e).__name__}: {e}")
        raise
    finally:
        if own_db:
            db.close()


def run_daemon(config: AppConfig) -> None:
    """Dauerschleife: scannt laut Zeitplan und startet den Web-Server."""
    times = parse_times(config.schedule.times)
    days = set(config.schedule.days_of_week)

    if not times:
        raise ValueError(
            "Daemon-Modus braucht mindestens eine Scan-Zeit in schedule.times "
            '(z.B. ["09:00", "21:00"])'
        )

    db = TournamentDB(config.database_file)
    web_server = None

    try:
        from .webserver import start_web_server
        web_server = start_web_server(config, db)

        logger.info("Daemon gestartet. Scan-Zeiten: %s | Wochentage: %s",
                    ", ".join(config.schedule.times),
                    "täglich" if not days else sorted(days))

        while True:
            now = datetime.now()
            nxt = next_run(now, times, days)
            if nxt is None:  # sollte wegen obiger Prüfung nicht eintreten
                logger.error("Kein nächster Scan terminierbar – warte 1 Stunde")
                time.sleep(3600)
                continue

            wait_seconds = max((nxt - now).total_seconds(), 1.0)
            logger.info("Nächster Scan: %s (in %.1f h)",
                        nxt.strftime("%d.%m.%Y %H:%M"), wait_seconds / 3600)
            time.sleep(wait_seconds)

            try:
                # check_interval=False: Der Zeitplan steuert die Rhythmik,
                # nicht scan_interval_days.
                run_scan(config, dry_run=False, check_interval=False, db=db)
            except Exception as e:  # noqa: BLE001
                # Fehler überstehen und weiterscanen
                logger.exception("Scan fehlgeschlagen – Daemon läuft weiter")
                _notify_error_with_cooldown(
                    config, db, f"{type(e).__name__}: {e}",
                    context="Daemon-Scan",
                )

    except KeyboardInterrupt:
        logger.info("Daemon durch Strg+C beendet")
    finally:
        if web_server is not None:
            web_server.shutdown()
        db.close()


def main(argv: list[str] | None = None) -> None:
    """Hauptfunktion des Tournafinders."""
    args_list = list(sys.argv[1:] if argv is None else argv)

    # Neue Befehlsgruppen: "config" und "service" werden separat verarbeitet,
    # damit die bestehende CLI (--daemon, --force, …) unverändert bleibt.
    if args_list and args_list[0] == "config":
        from .configcli import run_config_command
        sys.exit(run_config_command(args_list[1:]))
    if args_list and args_list[0] == "service":
        from .service import run_service_command
        sys.exit(run_service_command(args_list[1:]))

    args = _parse_args(args_list)

    # Logging früh konfigurieren, damit Config-Validierung sichtbar ist
    _setup_logging(None, args.verbose)

    config = load_config(args.config)
    _setup_logging(config, args.verbose)

    # Persistentes Geocoding-Cache aktivieren (Nominatim: max. 1 Anfrage/s)
    configure_cache_file(config.geocode_cache_file)

    if args.daemon:
        run_daemon(config)
    else:
        try:
            run_scan(config, dry_run=args.dry_run, check_interval=not args.force)
        except Exception:
            # Fehler wurden in run_scan bereits aufgezeichnet/gemeldet
            sys.exit(1)


if __name__ == "__main__":
    main()
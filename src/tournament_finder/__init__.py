"""Hauptmodul für Tournament Finder."""

from __future__ import annotations

import logging
import os
import sys
from datetime import date, timedelta

# Workaround für pyyaml auf Windows mit Python 3.15:
# Erzwingt das pure-Python fallback ohne C-Erweiterung
if sys.platform == "win32" and sys.version_info >= (3, 15):
    os.environ["PYYAML_FORCE_LIBYAML"] = "0"

from .config import load_config
from .fetcher import fetch_tournaments
from .filter import filter_tournaments
from .ntfy import notify_new_tournament, notify_reminder
from .state import AppState

logger = logging.getLogger(__name__)


def main() -> None:
    """Hauptfunktion des Tournament Finders."""
    # Konfiguration laden
    config = load_config()
    
    # Logging konfigurieren
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    logger.info("=== Tournament Finder gestartet ===")
    logger.info("Standort: %s (%s)", config.location.name, config.location.postal_code)
    logger.info("Suchradius: %d km", config.search_radius_km)
    
    # Suchzeitraum berechnen
    today = date.today()
    start_date = today - timedelta(days=config.date_range.days_behind)
    end_date = today + timedelta(days=config.date_range.days_ahead)
    
    logger.info("Suchzeitraum: %s bis %s", 
                start_date.strftime("%d.%m.%Y"), 
                end_date.strftime("%d.%m.%Y"))

    # State laden
    state = AppState.load(config.state_file)
    
    # Prüfe ob seit dem letzten Scan genug Zeit vergangen ist
    if state.last_scan:
        last_scan_date = date.fromisoformat(state.last_scan)
        days_since = (today - last_scan_date).days
        if days_since < config.scan_interval_days:
            logger.info(
                "Letzter Scan vor %d Tagen. Intervall: %d Tage. "
                "Scan übersprungen.",
                days_since, config.scan_interval_days
            )
            return
    
    # Turniere abrufen
    logger.info("Hole Turniere...")
    tournaments = list(fetch_tournaments(
        postal_code=config.location.postal_code,
        distance_km=config.search_radius_km,
        start_date=start_date,
        end_date=end_date,
    ))
    
    logger.info("%d Turniere insgesamt gefunden", len(tournaments))
    
    # Filtere nach Standort und Datum
    result = filter_tournaments(
        tournaments=tournaments,
        postal_code=config.location.postal_code,
        radius_km=config.search_radius_km,
        start_date=start_date,
        end_date=end_date,
        reminder_days_before=config.ntfy.reminder_days_before,
    )
    
    logger.info("%d Turniere im Suchradius", len(result.new_tournaments))
    logger.info("%d Erinnerungsbedarf", len(result.reminders))
    
    # Neue Turniere benachrichtigen
    for tournament in result.new_tournaments:
        if not state.tournament_notified(tournament.id):
            logger.info("Neues Turnier: %s (%s)", 
                       tournament.name, tournament.location)
            
            notify_new_tournament(
                topic=config.ntfy.topic,
                tournament_name=tournament.name,
                location=tournament.location,
                start_date=tournament.start_date,
                url=tournament.url,
                priority=config.ntfy.priority,
                reminder_days_before=config.ntfy.reminder_days_before,
            )
            
            state.set_tournament_notified(tournament.id, today)
    
    # Erinnerungen senden
    for tournament, days_left in result.reminders:
        if not state.reminder_sent(tournament.id):
            logger.info("Erinnerung: %s (Meldeschluss in %d Tagen)", 
                       tournament.name, days_left)
            
            notify_reminder(
                topic=config.ntfy.topic,
                tournament_name=tournament.name,
                location=tournament.location,
                deadline=tournament.registration_deadline,
                url=tournament.url,
                days_left=days_left,
                priority=config.ntfy.priority + 1,  # Höhere Priorität für Erinnerungen
            )
            
            state.set_reminder_sent(tournament.id, today)
    
    # State speichern
    state.last_scan = today.isoformat()
    state.save(config.state_file)
    
    logger.info("=== Tournament Finder beendet ===")


if __name__ == "__main__":
    main()

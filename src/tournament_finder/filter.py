"""Filterung der Turniere nach Standort und Datum."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta

from .geolocation import distance_km
from .fetcher import Tournament

logger = logging.getLogger(__name__)


@dataclass
class FilterResult:
    """Ergebnis der Filterung."""
    new_tournaments: list[Tournament]
    reminders: list[tuple[Tournament, int]]  # (tournament, days_left)


def filter_tournaments(
    tournaments: list[Tournament],
    postal_code: str,
    radius_km: int,
    start_date: date | None = None,
    end_date: date | None = None,
    reminder_days_before: int = 5,
) -> FilterResult:
    """
    Filtere Turniere nach Standort und Datum.
    
    Args:
        tournaments: Alle gefundenen Turniere
        postal_code: PLZ des Suchstandorts
        radius_km: Maximaler Radius in km
        start_date: Startdatum der Suche
        end_date: Enddatum der Suche
        reminder_days_before: Tage vor Meldeschluss für Erinnerung
    
    Returns:
        FilterResult mit neuen Turnieren und Erinnerungen
    """
    new_tournaments = []
    reminders = []

    for tournament in tournaments:
        # Prüfe ob das Turnier im Suchzeitraum liegt
        if not _is_in_date_range(tournament.start_date, start_date, end_date):
            continue

        # Prüfe ob das Turnier im Radius liegt
        in_radius = _check_distance(tournament.location, postal_code, radius_km)
        
        if in_radius:
            new_tournaments.append(tournament)
            
            # Prüfe auf Erinnerungsbedarf (Meldeschluss)
            reminder = _check_reminder(
                tournament, 
                date.today(), 
                reminder_days_before
            )
            if reminder:
                reminders.append(reminder)

    return FilterResult(
        new_tournaments=new_tournaments,
        reminders=reminders,
    )


def _is_in_date_range(
    tournament_date: date | None,
    start_date: date | None,
    end_date: date | None,
) -> bool:
    """Prüfe ob ein Datum im Suchzeitraum liegt."""
    if tournament_date is None:
        return False
    
    if start_date and tournament_date < start_date:
        return False
    
    if end_date and tournament_date > end_date:
        return False
    
    return True


def _check_distance(location: str, postal_code: str, radius_km: int) -> bool:
    """
    Prüfe ob ein Standort im Radius liegt.
    
    Da wir keine PLZ in den Turnierdaten haben, versuchen wir
    den Ort zu matchen oder die Distanz zu schätzen.
    """
    # Extrahiere die PLZ aus dem Standort-String
    plz_match = re.search(r'(\d{5})', location)
    if not plz_match:
        logger.debug("Keine PLZ im Standort gefunden: %s", location)
        return False
    
    target_plz = plz_match.group(1)
    
    # Berechne Distanz
    dist = distance_km(postal_code, target_plz)
    
    if dist is None:
        logger.debug("Distanz nicht berechenbar für PLZ %s", target_plz)
        return False
    
    in_radius = dist <= radius_km
    if in_radius:
        logger.debug("Turnier im Radius: %.1f km <= %d km", dist, radius_km)
    
    return in_radius


def _check_reminder(
    tournament: Tournament,
    today: date,
    reminder_days_before: int,
) -> tuple[Tournament, int] | None:
    """Prüfe ob eine Erinnerung für ein Turnier nötig ist."""
    if not tournament.registration_deadline:
        return None
    
    days_left = (tournament.registration_deadline - today).days
    
    # Erinnerung wenn der Meldeschluss in reminder_days_before Tagen ist
    if 0 <= days_left <= reminder_days_before:
        return (tournament, days_left)
    
    return None

"""Filterung der Turniere nach Standort und Datum."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta

from .geolocation import distance_km, get_city_coordinates, get_coordinates, haversine_km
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
    today: date | None = None,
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
        today: Referenzdatum für Erinnerungen (Standard: date.today())
    
    Returns:
        FilterResult mit neuen Turnieren und Erinnerungen
    """
    if today is None:
        today = date.today()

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
            reminder = check_reminder(
                tournament, 
                today,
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


def _extract_city(location: str) -> str | None:
    """Extrahiere einen Ortsnamen aus einem Standort-String.

    Das DBV-Format ist typischerweise 'Ausrichter | Ort'
    (z.B. 'BV Berlin-Brandenburg - Spielausschuss | Potsdam').
    """
    if not location:
        return None
    if "|" in location:
        part = location.rsplit("|", 1)[-1].strip()
        if part:
            return part
    cleaned = location.strip()
    return cleaned or None


def _parse_distance_annotation(location: str) -> float | None:
    """Extrahiere die Distanzangabe aus einem Standort-String.

    Wenn auf dbv.turnier.de mit PLZ+Distanz gesucht wird, haengt der
    Suchende die Entfernung direkt an den Standort an, z.B.:
    'Baden-Wuerttemberg Badminton Verband | Dornstadt [05-0006] (5,8 km)'
    """
    match = re.search(r'\(\s*(\d+(?:[.,]\d+)?)\s*km\s*\)', location or "")
    if match:
        return float(match.group(1).replace(",", "."))
    return None


def _check_distance(location: str, postal_code: str, radius_km: int) -> bool:
    """
    Prüfe ob ein Standort im Radius liegt.

    Strategie:
    1. Distanzangabe aus dem Standort-String parsen, wenn DBV sie
       mitliefert ('... (5,8 km)') – das ist genau und kostet keine
       externen Anfragen.
    2. Sonst: 5-stellige PLZ extrahieren und PLZ-zu-PLZ berechnen.
    3. Sonst: Ortsname per Nominatim geokodieren (persistent gecacht).
    4. Wenn nicht auflösbar: fail-open (Turnier behalten + Warning),
       damit nicht alle Turniere verschwinden.
    """
    location = location or ""

    # 1) Vom Server gelieferte Distanzangabe bevorzugen
    annotated_dist = _parse_distance_annotation(location)
    if annotated_dist is not None:
        in_radius = annotated_dist <= radius_km
        logger.debug("Standort-Distanzangabe: %.1f km %s %d km",
                     annotated_dist, "<=" if in_radius else ">", radius_km)
        return in_radius

    # 2) PLZ-basierte Distanz wenn vorhanden
    plz_match = re.search(r'(\d{5})', location)
    if plz_match:
        dist = distance_km(postal_code, plz_match.group(1))
        if dist is not None:
            in_radius = dist <= radius_km
            if in_radius:
                logger.debug("Turnier im Radius: %.1f km <= %d km", dist, radius_km)
            return in_radius
        logger.debug("PLZ %s nicht auflösbar, versuche Ortsname-Fallback", plz_match.group(1))

    # 2) Ortsname-Geocoding als Fallback
    city = _extract_city(location)
    if city:
        city_coords = get_city_coordinates(city)
        home_coords = get_coordinates(postal_code)
        if city_coords is not None and home_coords is not None:
            dist = haversine_km(
                home_coords.latitude, home_coords.longitude,
                city_coords.latitude, city_coords.longitude,
            )
            in_radius = dist <= radius_km
            logger.debug("Ort %r: %.1f km %s %d km",
                         city, dist, "<=" if in_radius else ">", radius_km)
            return in_radius
        logger.debug("Ort %r nicht geokodierbar", city)

    # 3) Fail-open: besser ein zu weit entferntes Turnier zeigen als
    #    ein lokales Turnier verpassen
    logger.warning(
        "Standort '%s' nicht auflösbar – Turnier wird behalten (fail-open)", location
    )
    return True


def check_reminder(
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

"""Geodistanz-Berechnung und PLZ-Koordinaten."""

from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests

logger = logging.getLogger(__name__)

# PLZ-Koordinaten (Mittelpunkt der PLZ-Gebiete)
# Quelle: OpenStreetMap / geonames
_PLZ_COORDINATES: dict[str, tuple[float, float]] = {
    "89134": (48.2833, 9.7667),  # Arnegg/Blaustein
    "79098": (47.9950, 7.8520),  # Freiburg
    "79100": (48.0050, 7.8450),  # Freiburg
    "79111": (47.9850, 7.8350),  # Freiburg
    "79117": (48.0100, 7.8600),  # Freiburg
    "79115": (48.0200, 7.8700),  # Freiburg
    "79108": (48.0300, 7.8800),  # Freiburg
    "79106": (48.0400, 7.8900),  # Freiburg
    "79104": (48.0500, 7.9000),  # Freiburg
    "79102": (48.0600, 7.9100),  # Freiburg
    "89073": (48.4700, 9.9500),  # Ulm
    "89075": (48.4750, 9.9550),  # Ulm
    "89077": (48.4800, 9.9600),  # Ulm
    "89079": (48.4850, 9.9650),  # Ulm
    "89081": (48.4900, 9.9700),  # Ulm
    "89087": (48.5000, 9.9800),  # Ulm
    "89231": (48.3800, 10.1600),  # Illertissen
    "89250": (48.3200, 10.2500),  # Neu-Ulm
    "89264": (48.3500, 10.2000),  # Senden
    "89275": (48.3000, 10.3000),  # Elchingen
    "89150": (48.3500, 10.0500),  # Blaubeuren
    "89129": (48.3700, 10.0800),  # Langenau
    "89155": (48.3800, 10.1000),  # Donzdorf
    "89159": (48.4000, 10.1200),  # Erbach
    "89168": (48.4200, 10.1500),  # Giengen
    "89171": (48.4300, 10.1700),  # Bissingen
    "89175": (48.4400, 10.1800),  # Ehingen
    "88677": (47.7800, 9.1700),   # Konstanz
    "88662": (47.7500, 9.1500),   # Friedrichshafen
    "88045": (47.6800, 9.6800),   # Tettnang
    "88046": (47.6900, 9.6900),   # Tettnang
    "88048": (47.7000, 9.7000),   # Langenargen
    "88074": (47.7200, 9.5500),   # Meersburg
    "88079": (47.7300, 9.5600),   # Überlingen
    "78315": (47.7500, 8.8200),   # Radolfzell
    "78333": (47.7000, 8.8000),   # Hemmenhofen
    "79837": (47.8000, 8.1500),   # Konstanz area
    "72622": (48.4500, 9.3000),   # Tübingen
    "72631": (48.4600, 9.3100),   # Tübingen
    "72644": (48.4700, 9.3200),   # Tübingen
    "72619": (48.4400, 9.2900),   # Tübingen
    "73230": (48.6800, 9.2500),   # Kirchheim unter Teck
    "73240": (48.7000, 9.2700),   # Oberstenfeld
    "73257": (48.7200, 9.2900),   # Leinfelden-Echterdingen
    "73430": (48.8300, 10.0700),  # Aalen
    "73431": (48.8400, 10.0800),  # Aalen
    "73433": (48.8500, 10.0900),  # Aalen
    "73434": (48.8600, 10.1000),  # Aalen
    "73447": (48.8700, 10.1100),  # Giengen an der Brenz
    "73453": (48.8800, 10.1200),  # Neresheim
    "73463": (48.8900, 10.1300),  # Ellwangen
    "73479": (48.9000, 10.1400),  # Schwäbisch Gmünd
    "73525": (48.8000, 9.8500),   # Heidenheim
    "73527": (48.8100, 9.8600),   # Heidenheim
    "73547": (48.8200, 9.8700),   # Herbrechtingen
    "73437": (48.8300, 10.0500),  # Westhausen
}

# Cache für Nominatim-Ergebnisse, um API-Aufrufe zu minimieren
_nominatim_cache: dict[str, tuple[float, float]] = {}

# Persistentes Disk-Cache für Ort-/PLZ-Lookups (überlebt Programmstarts)
_disk_cache_file: Path | None = None
_last_nominatim_request: float = 0.0
# Nominatim-Nutzungsrichtlinie: max. 1 Anfrage/Sekunde
_NOMINATIM_MIN_INTERVAL_S = 1.1


def configure_cache_file(path: str | Path | None) -> None:
    """Setze Datei für das persistente Geocoding-Cache."""
    global _disk_cache_file
    _disk_cache_file = Path(path) if path else None
    _load_disk_cache()


def _load_disk_cache() -> None:
    if _disk_cache_file is None or not _disk_cache_file.exists():
        return
    try:
        with open(_disk_cache_file, encoding="utf-8") as f:
            data = json.load(f)
        for key, value in data.items():
            _nominatim_cache.setdefault(key, (float(value[0]), float(value[1])))
        logger.debug("Geocoding-Cache geladen: %d Einträge aus %s",
                     len(data), _disk_cache_file)
    except (json.JSONDecodeError, OSError, ValueError, TypeError) as e:
        logger.warning("Geocoding-Cache unlesbar (%s): %s", _disk_cache_file, e)


def _save_disk_cache() -> None:
    if _disk_cache_file is None:
        return
    try:
        _disk_cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(_disk_cache_file) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_nominatim_cache, f, ensure_ascii=False, indent=2)
        import os
        os.replace(tmp, str(_disk_cache_file))
    except OSError as e:
        logger.warning("Geocoding-Cache konnte nicht gespeichert werden: %s", e)


def _throttle_nominatim() -> None:
    """Warte mindestens 1 Sekunde zwischen Nominatim-Anfragen (Nutzungsrichtlinie)."""
    global _last_nominatim_request
    now = time.monotonic()
    wait = _NOMINATIM_MIN_INTERVAL_S - (now - _last_nominatim_request)
    if wait > 0:
        time.sleep(wait)
    _last_nominatim_request = time.monotonic()


def _nominatim_lookup(params: dict, cache_key: str) -> tuple[float, float] | None:
    """Gemeinsame Nominatim-Abfrage mit Cache, Throttling und Disk-Persistenz."""
    cached = _nominatim_cache.get(cache_key)
    if cached is not None:
        return cached

    _throttle_nominatim()
    url = "https://nominatim.openstreetmap.org/search"
    headers = {
        "User-Agent": "Tournament-Finder/1.0 (+https://github.com/Printer999/tournament-finder)",
    }

    try:
        response = requests.get(url, params=params, headers=headers, timeout=10)
        response.raise_for_status()
        results = response.json()

        if results:
            lat = float(results[0]["lat"])
            lon = float(results[0]["lon"])
            _nominatim_cache[cache_key] = (lat, lon)
            _save_disk_cache()
            logger.debug("Nominatim-Treffer für %r: (%.4f, %.4f)", cache_key, lat, lon)
            return (lat, lon)

        logger.debug("Keine Nominatim-Ergebnisse für %r", cache_key)
        return None
    except requests.RequestException as e:
        logger.warning("Nominatim-Anfrage fehlgeschlagen für %r: %s", cache_key, e)
        return None


@dataclass(frozen=True)
class Coordinates:
    latitude: float
    longitude: float


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Berechne die Luftliniendistanz zwischen zwei Koordinaten in km."""
    R = 6371.0  # Erdradius in km

    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(dlon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return R * c


def get_coordinates(postal_code: str) -> Coordinates | None:
    """Liefere Koordinaten für eine PLZ (hardcoded oder via Nominatim-Fallback)."""
    coords = _PLZ_COORDINATES.get(postal_code)
    if coords is not None:
        return Coordinates(latitude=coords[0], longitude=coords[1])

    # Fallback: Nominatim-API von OpenStreetMap
    cached = _nominatim_cache.get(postal_code)
    if cached is not None:
        return Coordinates(latitude=cached[0], longitude=cached[1])

    result = _lookup_nominatim(postal_code)
    if result is not None:
        _nominatim_cache[postal_code] = result
        return Coordinates(latitude=result[0], longitude=result[1])

    return None


def _lookup_nominatim(postal_code: str) -> tuple[float, float] | None:
    """Suche Koordinaten für eine PLZ über die Nominatim-API."""
    return _nominatim_lookup(
        {"postalcode": postal_code, "countrycodes": "de", "format": "json", "limit": 1},
        cache_key=f"plz:{postal_code}",
    )


def get_city_coordinates(city: str) -> Coordinates | None:
    """Liefere Koordinaten für einen Ortsnamen (via Nominatim, gecacht)."""
    if not city:
        return None
    key = f"city:{city.strip().lower()}"
    result = _nominatim_lookup(
        {"q": city.strip(), "countrycodes": "de", "format": "json", "limit": 1},
        cache_key=key,
    )
    if result is not None:
        return Coordinates(latitude=result[0], longitude=result[1])
    return None


def distance_km(
    postal_code: str,
    target_postal_code: str | None = None,
    lat: float | None = None,
    lon: float | None = None,
) -> float | None:
    """
    Berechne Distanz zwischen zwei PLZ oder zu einer Koordinate.

    Gibt Distanz in km zurück oder None wenn Koordinaten nicht verfügbar.
    """
    source = get_coordinates(postal_code)
    if source is None:
        return None

    if target_postal_code is not None:
        target = get_coordinates(target_postal_code)
        if target is None:
            return None
        return haversine_km(source.latitude, source.longitude,
                            target.latitude, target.longitude)

    if lat is not None and lon is not None:
        return haversine_km(source.latitude, source.longitude, lat, lon)

    return None

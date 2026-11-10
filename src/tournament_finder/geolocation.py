"""Geodistanz-Berechnung und PLZ-Koordinaten."""

from __future__ import annotations

import math
from dataclasses import dataclass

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
    """Liefere Koordinaten für eine PLZ."""
    coords = _PLZ_COORDINATES.get(postal_code)
    if coords is not None:
        return Coordinates(latitude=coords[0], longitude=coords[1])
    return None


def distance_km(
    postal_code: str, target_postal_code: str | None = None,
    lat: float | None = None, lon: float | None = None,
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

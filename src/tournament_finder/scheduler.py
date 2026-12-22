"""Berechnung der nächsten Scan-Zeitpunkte aus einer Konfiguration.

Die Konfiguration liefert Uhrzeiten als "HH:MM"-Strings (z.B.
["09:00", "21:30"]) und optional eine Wochentags-Beschränkung
(0=Montag ... 6=Sonntag; leer = täglich).
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

DAY_NAMES = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
}


def parse_time(value: str) -> tuple[int, int]:
    """'HH:MM' -> (stunde, minute). Raise ValueError bei ungültigem Format."""
    match = _TIME_RE.match(str(value).strip())
    if not match:
        raise ValueError(
            f"Ungültige Zeitangabe '{value}' – erwartet wird HH:MM (z.B. 09:30)"
        )
    return int(match.group(1)), int(match.group(2))


def parse_times(values: list) -> list[tuple[int, int]]:
    """Liste von 'HH:MM'-Angaben validieren und parsen."""
    if not values:
        return []
    parsed = []
    for value in values:
        hour, minute = parse_time(value)
        pair = (hour, minute)
        if pair not in parsed:
            parsed.append(pair)
    parsed.sort()
    return parsed


def parse_days_of_week(values: list) -> set[int]:
    """Wochentage normalisieren.

    Akzeptiert ints (0=Mo..6=So) oder englische Kürzel
    ("mon".."sun"). Leere Liste = täglich (leeres Set wird als
    'alle Tage' interpretiert – siehe next_run).
    """
    days: set[int] = set()
    for value in values or []:
        if isinstance(value, bool):
            raise ValueError(f"Ungültiger Wochentag: {value!r}")
        if isinstance(value, int):
            day = value
        else:
            key = str(value).strip().lower()[:3]
            if key not in DAY_NAMES:
                raise ValueError(
                    f"Ungültiger Wochentag '{value}' – erwartet 0-6 oder mon..sun"
                )
            day = DAY_NAMES[key]
        if not 0 <= day <= 6:
            raise ValueError(f"Wochentag muss 0-6 sein, erhielt {value!r}")
        days.add(day)
    return days


def next_run(
    now: datetime,
    times: list[tuple[int, int]],
    days_of_week: set[int],
) -> datetime | None:
    """Nächsten Zeitpunkt berechnen, an dem gescannt werden soll.

    Args:
        now: Referenzzeit (lokale Zeit)
        times: Liste von (stunde, minute)-Paaren
        days_of_week: Erlaubte Wochentage (0=Mo..6=So); leer = täglich

    Returns:
        Der nächste fällige Zeitpunkt oder None wenn keine Zeiten konfiguriert sind.
    """
    if not times:
        return None

    # Keine Beschränkung? Dann alle Wochentage erlauben.
    allowed = days_of_week if days_of_week else set(range(7))

    candidates: list[datetime] = []
    for hour, minute in times:
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        # Maximal 8 Tage weit suchen (heute + 7 Folgetage deckt alles ab)
        for day_offset in range(8):
            if candidate.weekday() in allowed and candidate > now:
                candidates.append(candidate)
                break
            candidate += timedelta(days=1)

    if not candidates:
        return None
    return min(candidates)


def describe_next(now: datetime, times: list[tuple[int, int]],
                  days_of_week: set[int]) -> str:
    """Menschlich lesbare Beschreibung des nächsten Scans."""
    nxt = next_run(now, times, days_of_week)
    if nxt is None:
        return "keine Scan-Zeiten konfiguriert"
    delta = nxt - now
    hours = delta.total_seconds() / 3600.0
    return f"{nxt.strftime('%d.%m.%Y %H:%M')} (in {hours:.1f} h)"
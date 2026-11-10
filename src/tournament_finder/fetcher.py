"""Abruf und Parsing der Turnierdaten von dbv.turnier.de."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterator

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


@dataclass
class Tournament:
    id: str  # UUID
    name: str
    location: str  # Ort / Ausrichter
    start_date: date | None
    end_date: date | None
    registration_deadline: date | None
    categories: list[str] = field(default_factory=list)
    levels: list[str] = field(default_factory=list)
    url: str = ""


def _parse_date(text: str) -> date | None:
    """Versuche, ein deutsches Datum (DD.MM.YYYY) zu parsen."""
    if not text:
        return None
    try:
        return datetime.strptime(text.strip(), "%d.%m.%Y").date()
    except ValueError:
        pass
    # Versuche ISO-Format
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_deadline(soup: BeautifulSoup) -> date | None:
    """Versuche, den Meldeschluss aus dem HTML zu extrahieren."""
    # Suche nach "Meldeschluss" oder "Anmeldeschluss"
    patterns = [
        r'Meldeschlus[sz]\s*[:\-]?\s*(\d{2}\.\d{2}\.\d{4})',
        r'Anmeldeschlus[sz]\s*[:\-]?\s*(\d{2}\.\d{2}\.\d{4})',
        r'Deadline\s*[:\-]?\s*(\d{2}\.\d{2}\.\d{4})',
        r'(?:bis|before)\s+(\d{2}\.\d{2}\.\d{4})',
    ]
    full_text = soup.get_text()
    for pattern in patterns:
        match = re.search(pattern, full_text, re.IGNORECASE)
        if match:
            return _parse_date(match.group(1))
    return None


def _extract_categories_and_levels(soup: BeautifulSoup) -> tuple[list[str], list[str]]:
    """Extrahiere Kategorien (z.B. D1-RLT) und Spielstärken (z.B. Open C)."""
    categories = []
    levels = []

    # Kategorien sind oft in <span class="tag tag--soft">
    for tag in soup.find_all("span", class_=re.compile(r"tag--soft")):
        text = tag.get_text(strip=True)
        if text and re.match(r'^[A-Z]\d', text):  # z.B. D1-RLT, E-KM
            categories.append(text)

    # Spielstärken in <span class="tag-duo__value"> oder <span class="tag">
    for tag in soup.find_all("span", class_="tag-duo__value"):
        text = tag.get_text(strip=True)
        if text:
            levels.append(text)

    # Alternative: direkt in <span class="tag"> nach Level suchen
    for tag in soup.find_all("span", class_="tag"):
        text = tag.get_text(strip=True)
        if text and text not in categories and re.match(r'^[A-Z0-9]', text):
            # Prüfe ob es ein Level sein könnte (Open, A, B, C, D, etc.)
            if text in ("Open", "A", "B", "C", "D", "E", "F", "G", "H", "J"):
                levels.append(text)

    return categories, levels


def fetch_tournaments(
    postal_code: str = "89134",
    distance_km: int = 50,
    start_date: date | None = None,
    end_date: date | None = None,
    max_pages: int = 50,
) -> Iterator[Tournament]:
    """
    Hole Turniere von dbv.turnier.de.
    
    Args:
        postal_code: PLZ für die Radius-Suche
        distance_km: Suchradius in km
        start_date: Startdatum der Suche (None = heute)
        end_date: Enddatum der Suche (None = 90 Tage ab jetzt)
        max_pages: Maximale Anzahl zu durchsuchender Seiten
    
    Yields:
        Tournament-Objekte für jedes gefundene Turnier
    """
    if start_date is None:
        start_date = date.today()
    if end_date is None:
        end_date = date.today() + timedelta(days=90)

    session = requests.Session()
    session.headers.update({
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) '
            'Chrome/120.0.0.0 Safari/537.36'
        ),
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7',
    })

    # Cookies akzeptieren (Cookie-Wall umgehen)
    try:
        session.post(
            'https://dbv.turnier.de/cookiewall/Save',
            data={
                'CookiePurposes': ['1', '2', '4', '16'],
                'SettingsOpen': 'false',
                'ReturnUrl': '/find/tournament',
            },
            allow_redirects=True,
            timeout=15,
        )
    except requests.RequestException as e:
        logger.warning("Cookie-Wall konnte nicht akzeptiert werden: %s", e)

    page = 1
    has_more = True

    while has_more and page <= max_pages:
        search_data = {
            'TournamentFilter.Q': '',
            'TournamentFilter.PostalCode': postal_code,
            'TournamentFilter.Distance': str(distance_km),
            'TournamentFilter.StartDate': start_date.strftime('%Y-%m-%d'),
            'TournamentFilter.EndDate': end_date.strftime('%Y-%m-%d'),
            'TournamentFilter.YearNr': str(start_date.year),
            'TournamentFilter.MonthNr': '',
            'TournamentFilter.DateFilterType': 'StartDate',
            'Page': str(page),
        }

        try:
            response = session.post(
                'https://dbv.turnier.de/find/tournament/DoSearch',
                data=search_data,
                headers={'X-Requested-With': 'XMLHttpRequest'},
                timeout=20,
            )
            response.raise_for_status()
        except requests.RequestException as e:
            logger.error("Fehler beim Abruf (Seite %d): %s", page, e)
            break

        # Prüfe ob noch mehr Ergebnisse da sind
        has_more = response.headers.get('HasMoreResults', 'false').lower() == 'true'
        total = response.headers.get('TotalResultCount', '0')
        logger.info("Seite %d / Total: %s", page, total)

        # HTML parsen
        soup = BeautifulSoup(response.text, 'html.parser')
        items = soup.select('.list__item')

        if not items:
            logger.warning("Keine Turniere auf Seite %d gefunden", page)
            break

        for item in items:
            tournament = _parse_tournament_item(item)
            if tournament:
                yield tournament

        page += 1


def _parse_tournament_item(item) -> Tournament | None:
    """Parsen eines einzelnen Turnier-HTML-Elements."""
    # Titel und ID aus dem Link extrahieren
    link = item.select_one('a.media__link')
    if not link:
        return None

    title = link.get('title', '') or link.get_text(strip=True)
    href = link.get('href', '')

    # UUID aus der URL extrahieren
    id_match = re.search(r'id=([A-F0-9\-]+)', href, re.IGNORECASE)
    tournament_id = id_match.group(1) if id_match else ''

    # Ort / Ausrichter
    location_elem = item.select_one('.icon-marker + .nav-link__value')
    if not location_elem:
        # Alternative Suche
        location_elems = item.select('small.media__subheading .nav-link__value')
        location = location_elems[1].get_text(strip=True) if len(location_elems) > 1 else ''
    else:
        location = location_elem.get_text(strip=True)

    # Datum
    time_elem = item.select_one('.icon-calendar + .nav-link__value time')
    start_date = None
    end_date = None
    if time_elem:
        datetime_attr = time_elem.get('datetime', '')
        if datetime_attr:
            start_date = _parse_date(datetime_attr)

    # URL zusammenbauen
    url = f"https://dbv.turnier.de{href}" if href.startswith('/') else href

    # Kategorien und Spielstärken
    categories, levels = _extract_categories_and_levels(item)

    # Meldeschluss (muss vom Detail-Seite geholt werden)
    registration_deadline = None

    return Tournament(
        id=tournament_id,
        name=title,
        location=location,
        start_date=start_date,
        end_date=end_date,
        registration_deadline=registration_deadline,
        categories=categories,
        levels=levels,
        url=url,
    )


def fetch_registration_deadline(tournament_url: str) -> date | None:
    """
    Hole den Meldeschluss von der Detail-Seite eines Turniers.
    
    Dies ist ein separater Aufruf, da der Meldeschluss nicht in der Suchliste steht.
    """
    try:
        session = requests.Session()
        session.headers.update({
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/120.0.0.0 Safari/537.36'
            ),
        })

        response = session.get(tournament_url, timeout=15)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, 'html.parser')
        return _parse_deadline(soup)
    except requests.RequestException as e:
        logger.warning("Konnte Meldeschluss nicht holen (%s): %s", tournament_url, e)
        return None

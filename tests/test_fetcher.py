"""Tests fuer das Fetcher-Modul (Parsing, ohne Netzwerk)."""

from __future__ import annotations

from datetime import date

from bs4 import BeautifulSoup

from tournament_finder.fetcher import (
    _parse_date,
    _parse_deadline,
    _parse_tournament_item,
)


class TestParseDate:
    def test_deutsches_format(self):
        assert _parse_date("15.03.2026") == date(2026, 3, 15)

    def test_iso_format(self):
        assert _parse_date("2026-03-15") == date(2026, 3, 15)

    def test_iso_mit_zeit(self):
        assert _parse_date("2026-01-02 00:00") == date(2026, 1, 2)
        assert _parse_date("2026-03-15T14:30:00") == date(2026, 3, 15)

    def test_leerer_eingabe(self):
        assert _parse_date("") is None
        assert _parse_date(None) is None  # type: ignore[arg-type]

    def test_ungueltiges_format(self):
        assert _parse_date("irgendwas") is None
        assert _parse_date("31.31.2026") is None


class TestParseDeadline:
    def test_meldeschluss_mit_doppelpunkt(self):
        soup = BeautifulSoup("<div>Meldeschluss: 15.03.2026</div>", "html.parser")
        assert _parse_deadline(soup) == date(2026, 3, 15)

    def test_anmeldeschluss_mit_bindestrich(self):
        soup = BeautifulSoup("<p>Anmeldeschluss - 01.04.2026</p>", "html.parser")
        assert _parse_deadline(soup) == date(2026, 4, 1)

    def test_anmeldezeiten_mit_bindestrich(self):
        # DBV nutzt auf Detailseiten teils DD-MM-YYYY
        soup = BeautifulSoup(
            "<div>Anmeldezeiten (das Turnier startet ca.15 min später): Freitag 02-01-2026</div>",
            "html.parser",
        )
        assert _parse_deadline(soup) == date(2026, 1, 2)

    def test_kein_meldeschluss(self):
        soup = BeautifulSoup("<div>Kein Datum hier</div>", "html.parser")
        assert _parse_deadline(soup) is None


SAMPLE_ITEM_HTML = """
<div class="list__item">
  <a class="media__link" title="Offene Meisterschaft Blaustein"
     href="/tournament/Details?id=550e8400-e29b-41d4-a716-446655440000">
    Offene Meisterschaft Blaustein
  </a>
  <small class="media__subheading">
    <span class="nav-link"><i class="icon-marker"></i><span class="nav-link__value">89134 Blaustein</span></span>
    <span class="nav-link"><i class="icon-calendar"></i><span class="nav-link__value"><time datetime="2026-03-15">15.03.2026</time></span></span>
  </small>
  <span class="tag tag--soft">D1-RLT</span>
  <span class="tag-duo__value">Open</span>
</div>
"""


class TestParseTournamentItem:
    def test_vollstaendiges_element(self):
        soup = BeautifulSoup(SAMPLE_ITEM_HTML, "html.parser")
        item = soup.select_one(".list__item")
        t = _parse_tournament_item(item)

        assert t is not None
        assert t.id == "550e8400-e29b-41d4-a716-446655440000"
        assert t.name == "Offene Meisterschaft Blaustein"
        assert t.location == "89134 Blaustein"
        assert t.start_date == date(2026, 3, 15)
        assert t.url.startswith("https://dbv.turnier.de/")
        assert "D1-RLT" in t.categories
        assert "Open" in t.levels

    def test_ohne_link(self):
        soup = BeautifulSoup("<div class='list__item'><span>kein Link</span></div>", "html.parser")
        assert _parse_tournament_item(soup.select_one(".list__item")) is None

    def test_link_ohne_id(self):
        soup = BeautifulSoup(
            "<div class='list__item'><a class='media__link' href='/foo'>x</a></div>",
            "html.parser",
        )
        assert _parse_tournament_item(soup.select_one(".list__item")) is None
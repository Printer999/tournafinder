"""Tests fuer die Filterlogik."""

from __future__ import annotations

from datetime import date, timedelta

from tournament_finder.fetcher import Tournament
from tournament_finder.filter import filter_tournaments


def _make_tournament(
    tid: str = "id-1",
    location: str = "89134 Blaustein",
    start_date: date | None = None,
    deadline: date | None = None,
) -> Tournament:
    return Tournament(
        id=tid,
        name=f"Turnier {tid}",
        location=location,
        start_date=start_date,
        end_date=None,
        registration_deadline=deadline,
        url="https://dbv.turnier.de/x",
    )


class TestDateRange:
    def test_innerhalb_zeitraum(self):
        today = date(2026, 3, 1)
        t = _make_tournament(start_date=today + timedelta(days=30))
        result = filter_tournaments([t], "89134", 50, today, today + timedelta(days=90))
        assert len(result.new_tournaments) == 1

    def test_vor_zeitraum_wird_gefiltert(self):
        today = date(2026, 3, 1)
        t = _make_tournament(start_date=today - timedelta(days=30))
        result = filter_tournaments([t], "89134", 50, today, today + timedelta(days=90))
        assert result.new_tournaments == []

    def test_nach_zeitraum_wird_gefiltert(self):
        today = date(2026, 3, 1)
        t = _make_tournament(start_date=today + timedelta(days=200))
        result = filter_tournaments([t], "89134", 50, today, today + timedelta(days=90))
        assert result.new_tournaments == []

    def test_ohne_startdatum_wird_gefiltert(self):
        today = date(2026, 3, 1)
        t = _make_tournament(start_date=None)
        result = filter_tournaments([t], "89134", 50, today, today + timedelta(days=90))
        assert result.new_tournaments == []


class TestDistance:
    def test_im_radius(self):
        # Blaustein (89134) -> Neu-Ulm (89250) liegt ca. 36 km entfernt
        t = _make_tournament(location="89250 Neu-Ulm", start_date=date(2026, 3, 15))
        result = filter_tournaments([t], "89134", 50, None, None)
        assert len(result.new_tournaments) == 1

    def test_ausserhalb_radius(self):
        # Freiburg (79098) liegt weit ueber 50 km von Blaustein entfernt
        t = _make_tournament(location="79098 Freiburg", start_date=date(2026, 3, 15))
        result = filter_tournaments([t], "89134", 50, None, None)
        assert result.new_tournaments == []

    def test_ohne_plz_fail_open(self, monkeypatch):
        # Ort nicht geokodierbar -> fail-open: Turnier bleibt erhalten
        monkeypatch.setattr("tournament_finder.filter.get_city_coordinates", lambda city: None)
        t = _make_tournament(location="Blaustein", start_date=date(2026, 3, 15))
        result = filter_tournaments([t], "89134", 50, None, None)
        assert len(result.new_tournaments) == 1

    def test_geocodierter_ort_ausserhalb_radius(self, monkeypatch):
        # Ort per Geocoding weit entfernt (Freiburg ~146 km) -> wird gefiltert
        from tournament_finder.geolocation import Coordinates
        monkeypatch.setattr(
            "tournament_finder.filter.get_city_coordinates",
            lambda city: Coordinates(latitude=47.995, longitude=7.852),
        )
        t = _make_tournament(location="TV Freiburg | Freiburg", start_date=date(2026, 3, 15))
        result = filter_tournaments([t], "89134", 50, None, None)
        assert result.new_tournaments == []

    def test_geocodierter_ort_im_radius(self, monkeypatch):
        # Ort per Geocoding in der Nähe (Neu-Ulm ~36 km) -> bleibt erhalten
        from tournament_finder.geolocation import Coordinates
        monkeypatch.setattr(
            "tournament_finder.filter.get_city_coordinates",
            lambda city: Coordinates(latitude=48.32, longitude=10.25),
        )
        t = _make_tournament(location="BSV Neu-Ulm | Neu-Ulm", start_date=date(2026, 3, 15))
        result = filter_tournaments([t], "89134", 50, None, None)
        assert len(result.new_tournaments) == 1


class TestDistanceAnnotation:
    """DBV haengt bei PLZ+Distanz-Suche die Entfernung an den Standort an."""

    def test_annotation_im_radius(self):
        t = _make_tournament(
            location="BBV | Dornstadt [05-0006] (5,8 km)",
            start_date=date(2026, 3, 15),
        )
        result = filter_tournaments([t], "89134", 50, None, None)
        assert len(result.new_tournaments) == 1

    def test_annotation_ausserhalb_radius(self):
        t = _make_tournament(
            location="BBV | Potsdam [05-0006] (120,3 km)",
            start_date=date(2026, 3, 15),
        )
        result = filter_tournaments([t], "89134", 50, None, None)
        assert result.new_tournaments == []

    def test_annotation_komma_dezimal(self):
        t = _make_tournament(
            location="BBV | Syrgenstein (38 km)",
            start_date=date(2026, 3, 15),
        )
        result = filter_tournaments([t], "89134", 50, None, None)
        assert len(result.new_tournaments) == 1


class TestReminder:
    def test_erinnerung_innerhalb_frist(self):
        today = date(2026, 3, 1)
        t = _make_tournament(deadline=today + timedelta(days=3), start_date=today + timedelta(days=30))
        result = filter_tournaments([t], "89134", 50, None, None, reminder_days_before=5, today=today)
        assert len(result.reminders) == 1
        assert result.reminders[0][1] == 3

    def test_keine_erinnerung_ausserhalb_frist(self):
        today = date(2026, 3, 1)
        t = _make_tournament(deadline=today + timedelta(days=30), start_date=today + timedelta(days=60))
        result = filter_tournaments([t], "89134", 50, None, None, reminder_days_before=5, today=today)
        assert result.reminders == []

    def test_erinnerung_bereits_abgelaufener_meldeschluss(self):
        today = date(2026, 3, 1)
        t = _make_tournament(deadline=today - timedelta(days=1), start_date=today + timedelta(days=30))
        result = filter_tournaments([t], "89134", 50, None, None, reminder_days_before=5, today=today)
        assert result.reminders == []

    def test_ohne_meldeschluss_keine_erinnerung(self):
        t = _make_tournament(deadline=None, start_date=date(2026, 3, 15))
        result = filter_tournaments([t], "89134", 50, None, None)
        assert result.reminders == []
"""Tests fuer die Zeitplan-Berechnung."""

from __future__ import annotations

from datetime import datetime

import pytest

from tournament_finder.scheduler import (
    describe_next,
    next_run,
    parse_days_of_week,
    parse_time,
    parse_times,
)


class TestParseTime:
    @pytest.mark.parametrize("value,expected", [
        ("09:00", (9, 0)),
        ("00:00", (0, 0)),
        ("23:59", (23, 59)),
        ("9:30", (9, 30)),
        (" 14:05 ", (14, 5)),
    ])
    def test_gueltig(self, value, expected):
        assert parse_time(value) == expected

    @pytest.mark.parametrize("value", [
        "24:00", "25:00", "12:60", "abc", "", "12", "12:1:2", "-1:00",
    ])
    def test_ungueltig(self, value):
        with pytest.raises(ValueError):
            parse_time(value)


class TestParseTimes:
    def test_leer(self):
        assert parse_times([]) == []

    def test_sortiert_und_dedupliziert(self):
        assert parse_times(["21:00", "09:00", "09:00"]) == [(9, 0), (21, 0)]

    def test_fehler_wird_propagiert(self):
        with pytest.raises(ValueError):
            parse_times(["09:00", "kaputt"])


class TestParseDaysOfWeek:
    def test_leer_ist_alle_tage(self):
        assert parse_days_of_week([]) == set()

    def test_ints(self):
        assert parse_days_of_week([0, 4]) == {0, 4}

    def test_kuerzel(self):
        assert parse_days_of_week(["mon", "FRI"]) == {0, 4}

    def test_mischung(self):
        assert parse_days_of_week([0, "sun"]) == {0, 6}

    @pytest.mark.parametrize("value", [7, -1, "foo", True])
    def test_ungueltig(self, value):
        with pytest.raises(ValueError):
            parse_days_of_week([value])


class TestNextRun:
    # Mittwoch, 04.02.2026 10:00 lokale Zeit
    NOW = datetime(2026, 2, 4, 10, 0, 0)

    def test_keine_zeiten_liefert_none(self):
        assert next_run(self.NOW, [], set()) is None

    def test_heute_noetig_nach_morgen(self):
        # 09:00 heute ist vorbei -> naechster Scan morgen 09:00
        nxt = next_run(self.NOW, [(9, 0)], set())
        assert nxt == datetime(2026, 2, 5, 9, 0)

    def test_heute_noetig_spater_am_selben_tag(self):
        nxt = next_run(self.NOW, [(9, 0), (21, 0)], set())
        assert nxt == datetime(2026, 2, 4, 21, 0)

    def test_zeit_genau_now_gilt_nicht_als_zukunft(self):
        # next_run liefert strikt jetzt-punktliche Zeiten nicht zurueck
        now = datetime(2026, 2, 4, 9, 0)
        nxt = next_run(now, [(9, 0)], set())
        assert nxt == datetime(2026, 2, 5, 9, 0)

    def test_wochentagsbeschraenkung(self):
        # Nur Montag (0): NOW ist Mittwoch -> naechster Montag ist 09.02.
        nxt = next_run(self.NOW, [(9, 0)], {0})
        assert nxt == datetime(2026, 2, 9, 9, 0)

    def test_wochentagsbeschraenkung_mehrfach(self):
        # Mo + Fr: NOW Mi -> naechster Fri 06.02.
        nxt = next_run(self.NOW, [(8, 30)], {0, 4})
        assert nxt == datetime(2026, 2, 6, 8, 30)

    def test_fruehere_zeit_wird_gewaehlt(self):
        # NOW ist Mi 10:00. 21:00 heute liegt in der Zukunft,
        # 09:00 heute liegt in der Vergangenheit (-> morgen 09:00).
        # Fruehster zukuenftiger Zeitpunkt ist heute 21:00.
        nxt = next_run(self.NOW, [(21, 0), (9, 0)], set())
        assert nxt == datetime(2026, 2, 4, 21, 0)


class TestDescribeNext:
    def test_beschreibung_enthalt_zeit(self):
        text = describe_next(datetime(2026, 2, 4, 10, 0), [(21, 0)], set())
        assert "04.02.2026" in text
        assert "21:00" in text

    def test_ohne_zeiten(self):
        assert "keine" in describe_next(datetime(2026, 2, 4), [], set())
"""Tests fuer das State-Management."""

from __future__ import annotations

import json
from datetime import date, timedelta

from tournament_finder.state import AppState, TournamentState


class TestNotifiedTracking:
    def test_neues_turnier_nicht_benachrichtigt(self):
        state = AppState()
        assert not state.tournament_notified("id-1")

    def test_setzen_und_abfragen(self):
        state = AppState()
        state.set_tournament_notified("id-1", date(2026, 3, 1))
        assert state.tournament_notified("id-1")
        assert state.tournaments["id-1"].notified_date == "2026-03-01"

    def test_erinnerung_tracking(self):
        state = AppState()
        assert not state.reminder_sent("id-1")
        state.set_reminder_sent("id-1", date(2026, 3, 1))
        assert state.reminder_sent("id-1")


class TestSaveLoad:
    def test_roundtrip(self, tmp_path):
        path = tmp_path / "state.json"
        state = AppState()
        state.last_scan = "2026-03-01"
        state.set_tournament_notified("id-1", date(2026, 3, 1))
        state.set_reminder_sent("id-2", date(2026, 3, 2))
        state.save(path)

        loaded = AppState.load(path)
        assert loaded.last_scan == "2026-03-01"
        assert loaded.tournament_notified("id-1")
        assert loaded.reminder_sent("id-2")

    def test_laden_von_nicht_vorhanden(self, tmp_path):
        state = AppState.load(tmp_path / "gibts_nicht.json")
        assert state.last_scan == ""
        assert state.tournaments == {}

    def test_korruptes_file_erzeugt_backup(self, tmp_path):
        path = tmp_path / "state.json"
        path.write_text("{kein json", encoding="utf-8")

        state = AppState.load(path)
        # Funktioniert weiter mit leerem Zustand
        assert state.tournaments == {}
        # Backup wurde erstellt
        assert (tmp_path / "state.json.bak").exists()


class TestPrune:
    def test_alte_eintraege_werden_entfernt(self):
        state = AppState()
        today = date(2026, 6, 1)

        state.set_tournament_notified("alt", today - timedelta(days=200))
        state.set_tournament_notified("neu", today - timedelta(days=10))

        removed = state.prune(today, max_age_days=180)
        assert removed == 1
        assert not state.tournament_notified("alt")
        assert state.tournament_notified("neu")

    def test_eintrag_mit_beiden_datumern_nutzt_max(self):
        state = AppState()
        today = date(2026, 6, 1)

        # notified ist alt, reminder ist neu -> darf nicht entfernt werden
        state.tournaments["gemischt"] = TournamentState(
            tournament_id="gemischt",
            notified_date=(today - timedelta(days=200)).isoformat(),
            reminder_date=(today - timedelta(days=5)).isoformat(),
        )

        removed = state.prune(today, max_age_days=180)
        assert removed == 0
        assert "gemischt" in state.tournaments

    def test_max_age_ungueltig_ist_noop(self):
        state = AppState()
        state.set_tournament_notified("x", date(2000, 1, 1))
        assert state.prune(date(2026, 6, 1), max_age_days=0) == 0
        assert state.tournament_notified("x")
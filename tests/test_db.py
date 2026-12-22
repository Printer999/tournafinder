"""Tests fuer die SQLite-Datenbankschicht."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from tournament_finder.db import TournamentDB
from tournament_finder.fetcher import Tournament


def _tournament(tid: str = "t-1", name: str = "Offenes Turnier",
                location: str = "Ulm", start: date | None = None) -> Tournament:
    return Tournament(
        id=tid,
        name=name,
        location=location,
        start_date=start or date(2026, 6, 1),
        end_date=date(2026, 6, 2),
        registration_deadline=date(2026, 5, 15),
        categories=["HE", "DE"],
        levels=["OL"],
        url="https://dbv.turnier.de/x",
    )


@pytest.fixture()
def db(tmp_path):
    with TournamentDB(tmp_path / "test.db") as database:
        yield database


class TestUpsert:
    def test_neues_turnier_liefert_true(self, db):
        assert db.upsert_tournament(_tournament(), date(2026, 1, 1)) is True

    def test_bestehendes_turnier_liefert_false(self, db):
        db.upsert_tournament(_tournament(), date(2026, 1, 1))
        assert db.upsert_tournament(_tournament(), date(2026, 1, 2)) is False

    def test_upsert_aktualisiert_last_seen(self, db):
        db.upsert_tournament(_tournament(name="Alt"), date(2026, 1, 1))
        db.upsert_tournament(_tournament(name="Neu"), date(2026, 2, 1))
        rows = db.list_tournaments()
        assert len(rows) == 1
        assert rows[0]["name"] == "Neu"
        assert rows[0]["last_seen"] == "2026-02-01"
        assert rows[0]["first_seen"] == "2026-01-01"

    def test_count_tournaments(self, db):
        db.upsert_tournament(_tournament("a"), date(2026, 1, 1))
        db.upsert_tournament(_tournament("b"), date(2026, 1, 1))
        assert db.count_tournaments() == 2


class TestNotifiedFlags:
    def test_is_notified_default_false(self, db):
        db.upsert_tournament(_tournament(), date(2026, 1, 1))
        assert db.is_notified("t-1") is False

    def test_mark_notified(self, db):
        db.upsert_tournament(_tournament(), date(2026, 1, 1))
        db.mark_notified("t-1", date(2026, 1, 5))
        assert db.is_notified("t-1") is True

    def test_is_reminder_sent_default_false(self, db):
        db.upsert_tournament(_tournament(), date(2026, 1, 1))
        assert db.is_reminder_sent("t-1") is False

    def test_mark_reminder_sent(self, db):
        db.upsert_tournament(_tournament(), date(2026, 1, 1))
        db.mark_reminder_sent("t-1", date(2026, 1, 5))
        assert db.is_reminder_sent("t-1") is True

    def test_flags_von_unbekannter_id(self, db):
        assert db.is_notified("gibt-es-nicht") is False
        assert db.is_reminder_sent("gibt-es-nicht") is False


class TestListTournaments:
    @pytest.fixture()
    def befuellt(self, db):
        db.upsert_tournament(
            _tournament("zukunft", "Zukunftscup", "Ulm", date(2026, 8, 1)),
            date(2026, 1, 1),
        )
        db.upsert_tournament(
            _tournament("vergangen", "Vergangenes", "Metzingen", date(2025, 1, 1)),
            date(2026, 1, 1),
        )
        db.upsert_tournament(
            _tournament("ohne_datum", "Ohne Datum", "Syrgenstein", None),
            date(2026, 1, 1),
        )
        return db

    def test_alle_turniere(self, befuellt):
        assert len(befuellt.list_tournaments()) == 3

    def test_upcoming_filtert_vergangene(self, befuellt):
        rows = befuellt.list_tournaments(upcoming_only=True, today=date(2026, 3, 1))
        ids = {r["id"] for r in rows}
        assert "zukunft" in ids
        assert "vergangen" not in ids
        # Turniere ohne Datum bleiben erhalten (koennen kommen)
        assert "ohne_datum" in ids

    def test_q_sucht_in_name_und_ort(self, befuellt):
        rows = befuellt.list_tournaments(q="Metzingen")
        assert len(rows) == 1
        assert rows[0]["id"] == "vergangen"

    def test_limit_und_offset(self, befuellt):
        rows = befuellt.list_tournaments(limit=1, offset=1)
        assert len(rows) == 1

    def test_json_felder_werden_geparst(self, befuellt):
        rows = befuellt.list_tournaments(q="Zukunftscup")
        assert rows[0]["categories"] == ["HE", "DE"]
        assert rows[0]["levels"] == ["OL"]


class TestRuns:
    def test_record_und_recent_runs(self, db):
        now = datetime(2026, 1, 1, 9, 0)
        db.record_run(now, now, "ok", "", tournaments_found=5,
                      new_tournaments=2, notifications_sent=1)
        db.record_run(now, None, "error", "Boom")
        runs = db.recent_runs(limit=10)
        assert len(runs) == 2
        # Neuester zuerst
        assert runs[0]["status"] == "error"
        assert runs[1]["status"] == "ok"
        assert runs[1]["tournaments_found"] == 5

    def test_message_wird_abgekuerzt(self, db):
        now = datetime(2026, 1, 1)
        db.record_run(now, None, "error", "x" * 5000)
        runs = db.recent_runs()
        assert len(runs[0]["message"]) <= 2000


class TestMeta:
    def test_get_set_meta(self, db):
        assert db.get_meta("nicht_da") == ""
        db.set_meta("last_scan", "2026-01-01")
        assert db.get_meta("last_scan") == "2026-01-01"

    def test_set_meta_ueberschreibt(self, db):
        db.set_meta("k", "a")
        db.set_meta("k", "b")
        assert db.get_meta("k") == "b"


class TestPersistence:
    def test_daten_ueberleben_neoeffnung(self, tmp_path):
        path = tmp_path / "persist.db"
        with TournamentDB(path) as db1:
            db1.upsert_tournament(_tournament(), date(2026, 1, 1))
            db1.set_meta("k", "v")
        with TournamentDB(path) as db2:
            assert db2.count_tournaments() == 1
            assert db2.get_meta("k") == "v"
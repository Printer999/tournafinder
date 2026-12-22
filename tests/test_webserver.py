"""Tests fuer den eingebetteten Web-Server (Auth, Routing, JSON)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer

import pytest

from tournament_finder.config import AppConfig, WebConfig
from tournament_finder.db import TournamentDB
from tournament_finder.fetcher import Tournament
from tournament_finder.webserver import _make_handler

TOKEN = "test-token-123"

# Ein garantiert zukuenftiges Startdatum, unabhaengig vom Systemdatum
FUTURE_START = date.today() + timedelta(days=180)


@pytest.fixture()
def db(tmp_path):
    database = TournamentDB(tmp_path / "web-test.db")
    database.upsert_tournament(
        Tournament(
            id="t-1", name="Test-Cup", location="Ulm",
            start_date=FUTURE_START, end_date=FUTURE_START + timedelta(days=1),
            registration_deadline=date(2026, 7, 1),
            categories=["HE"], levels=["OL"], url="https://example.com",
        ),
        date(2026, 1, 1),
    )
    database.mark_notified("t-1", date(2026, 1, 2))
    yield database
    database.close()


@pytest.fixture()
def server(db):
    """Echten HTTP-Server auf einem freien Port starten."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(db, TOKEN))
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def _url(server, path: str) -> str:
    host, port = server.server_address[:2]
    return f"http://{host}:{port}{path}"


def _get(url: str, headers: dict | None = None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = {"raw": body}
        return e.code, payload


class TestHealth:
    def test_health_ohne_token(self, server):
        status, payload = _get(_url(server, "/health"))
        assert status == 200
        assert payload["status"] == "ok"


class TestAuth:
    def test_api_ohne_token_liefert_401(self, server):
        status, payload = _get(_url(server, "/api/tournaments"))
        assert status == 401
        assert "error" in payload

    def test_falsches_token_liefert_401(self, server):
        status, _ = _get(_url(server, "/api/tournaments"),
                         headers={"Authorization": "Bearer falsch"})
        assert status == 401

    def test_bearer_token_funktioniert(self, server):
        status, payload = _get(
            _url(server, "/api/tournaments"),
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert status == 200
        assert payload["count"] == 1

    def test_query_token_funktioniert(self, server):
        status, payload = _get(_url(server, f"/api/tournaments?token={TOKEN}"))
        assert status == 200
        assert payload["count"] == 1


class TestTournamentsApi:
    def test_liste_mit_token(self, server):
        status, payload = _get(
            _url(server, "/api/tournaments"),
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert status == 200
        assert payload["count"] == 1
        t = payload["tournaments"][0]
        assert t["id"] == "t-1"
        assert t["name"] == "Test-Cup"
        assert t["notified_at"] == "2026-01-02"

    def test_q_filter(self, server):
        status, payload = _get(
            _url(server, f"/api/tournaments?q=Test&token={TOKEN}"),
        )
        assert status == 200
        assert payload["count"] == 1

    def test_q_filter_ohne_treffer(self, server):
        status, payload = _get(
            _url(server, f"/api/tournaments?q=xyz&token={TOKEN}"),
        )
        assert status == 200
        assert payload["count"] == 0

    def test_upcoming_filter(self, server):
        status, payload = _get(
            _url(server, f"/api/tournaments?upcoming=1&token={TOKEN}"),
        )
        assert status == 200
        assert payload["count"] == 1

    def test_ungueltiges_limit_liefert_400(self, server):
        status, payload = _get(
            _url(server, f"/api/tournaments?limit=abc&token={TOKEN}"),
        )
        assert status == 400


class TestRunsApi:
    def test_runs_ohne_eintraege(self, server):
        status, payload = _get(
            _url(server, "/api/runs"),
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert status == 200
        assert payload["runs"] == []


class TestDashboard:
    def test_dashboard_html_mit_token(self, server):
        req = urllib.request.Request(
            _url(server, "/"),
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            assert "text/html" in resp.headers.get("Content-Type", "")
            body = resp.read().decode("utf-8")
            assert "Tournament Finder" in body
            assert "Test-Cup" in body

    def test_dashboard_ohne_token_401(self, server):
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(_url(server, "/"), timeout=5)
        assert excinfo.value.code == 401


class TestNotFound:
    def test_unbekannter_pfad_404(self, server):
        status, payload = _get(
            _url(server, "/gibts-nicht"),
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert status == 404


class TestWebConfigDefaults:
    def test_start_web_server_deaktiviert_liefert_none(self):
        from tournament_finder.webserver import start_web_server
        config = AppConfig()
        config.web = WebConfig(enabled=False)
        # db wird nicht gebraucht, wenn disabled
        assert start_web_server(config, None) is None
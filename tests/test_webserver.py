"""Tests fuer den eingebetteten Web-Server (Auth, Login, Routing, JSON)."""

from __future__ import annotations

import http.cookiejar
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer

import pytest

from tournament_finder.config import AppConfig, WebConfig
from tournament_finder.db import TournamentDB
from tournament_finder.fetcher import Tournament
from tournament_finder.webserver import _make_handler

TOKEN = "test-token-123"
PASSWORD = "test-passwort-456"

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
    """Echten HTTP-Server auf einem freien Port starten (nur Token-Auth)."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(db, TOKEN))
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture()
def server_pw(db):
    """Server mit zusaetzlichem Browser-Login-Passwort."""
    httpd = ThreadingHTTPServer(
        ("127.0.0.1", 0), _make_handler(db, TOKEN, PASSWORD)
    )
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


def _get_raw(url: str, headers: dict | None = None):
    """GET ohne JSON-Dekodierung (für HTML/Redirect-Prüfung)."""
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8"), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8"), dict(e.headers)


def _post_form(url: str, fields: dict, opener=None):
    """POST als x-www-form-urlencoded; gibt (status, body, headers) zurück."""
    data = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    handler = opener or urllib.request.build_opener(
        urllib.request.HTTPRedirectHandler()  # Redirects folgen wie ein Browser
    )
    try:
        with handler.open(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8"), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8"), dict(e.headers)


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
            assert '<link rel="stylesheet" href="/style.css">' in body

    def test_stylesheet_ohne_auth_erreichbar(self, server):
        status, body, headers = _get_raw(_url(server, "/style.css"))
        assert status == 200
        assert "text/css" in headers.get("Content-Type", "")
        assert "table" in body
        assert "--accent" in body

    def test_dashboard_ohne_login_leitet_zu_login_weiter(self, server):
        # Browser follows Redirects: / -> /login (200, Passwort-Formular)
        status, body, _headers = _get_raw(_url(server, "/"))
        assert status == 200
        assert 'name="password"' in body


class TestBrowserLogin:
    def test_login_seite_zeigt_formular(self, server_pw):
        status, body, headers = _get_raw(_url(server_pw, "/login"))
        assert status == 200
        assert "text/html" in headers.get("Content-Type", "")
        assert 'type="password"' in body

    def test_falsches_passwort_liefert_401(self, server_pw):
        status, body, _h = _post_form(_url(server_pw, "/login"), {"password": "falsch"})
        assert status == 401
        assert "Falsches Passwort" in body

    def test_richtiges_passwort_setzt_cookie_und_gibt_dashboard(self, server_pw):
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        status, body, headers = _post_form(
            _url(server_pw, "/login"), {"password": PASSWORD}, opener=opener
        )
        # Nach Redirect auf / landet man im Dashboard
        assert status == 200
        assert "Test-Cup" in body
        # Session-Cookie wurde gesetzt
        names = [c.name for c in jar]
        assert "tf_session" in names

    def test_token_dient_als_passwort_wenn_kein_password_gesetzt(self, server):
        # Der Server-Fixture ohne separates Passwort: Token funktioniert
        # als Login-Passwort.
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        status, body, _h = _post_form(
            _url(server, "/login"), {"password": TOKEN}, opener=opener
        )
        assert status == 200
        assert "Test-Cup" in body

    def test_rate_limit_nach_vielen_fehlversuchen(self, server_pw):
        last_status = None
        for i in range(15):
            last_status, _body, _h = _post_form(
                _url(server_pw, "/login"), {"password": "falsch"}
            )
        # Nach 10 Fehlschlägen muss ab Attempt 11+ geblockt werden
        assert last_status == 429

    def test_logout_entfernt_session(self, server_pw):
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        # Einloggen
        status, body, _h = _post_form(
            _url(server_pw, "/login"), {"password": PASSWORD}, opener=opener
        )
        assert status == 200 and "Test-Cup" in body
        # Ausloggen: /logout leitet auf /login um und löscht das Cookie
        req = urllib.request.Request(_url(server_pw, "/logout"))
        with opener.open(req, timeout=5) as resp:
            final_body = resp.read().decode("utf-8")
        assert 'name="password"' in final_body or "Anmelden" in final_body
        # Ohne Cookie wieder Zugriff auf Dashboard -> Redirect zum Login
        jar.clear()
        status2, body2, _h2 = _get_raw(_url(server_pw, "/"))
        assert 'name="password"' in body2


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


class TestSecretHotReload:
    """web.token/web.password werden bei Dateiänderung live nachgeladen.

    Das ist die Korrektur des Problems: Nach erneuter Installation oder
    'config set web.password …' stimmt das Login-Passwort der Seite jetzt,
    ohne dass der Daemon neu gestartet werden muss.
    """

    @pytest.fixture()
    def secret_file(self, tmp_path):
        p = tmp_path / "hotreload-config.yaml"
        p.write_text(
            'web:\n  enabled: true\n  token: "alt-token"\n  password: "alt-pass"\n',
            encoding="utf-8",
        )
        return p

    @pytest.fixture()
    def hot_server(self, db, secret_file):
        from tournament_finder.webserver import SecretWatcher
        watcher = SecretWatcher(secret_file)
        httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), _make_handler(db, "", "", secret_watcher=watcher)
        )
        httpd.daemon_threads = True
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        yield httpd
        httpd.shutdown()
        httpd.server_close()

    def test_login_mit_datei_passwort_funktioniert(self, hot_server, secret_file):
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        status, body, _h = _post_form(
            _url(hot_server, "/login"), {"password": "alt-pass"}, opener=opener
        )
        assert status == 200
        assert "Test-Cup" in body

    def test_neues_passwort_in_datei_wird_uebernommen(self, hot_server, secret_file):
        # Altes Passwort funktioniert …
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        status, _body, _h = _post_form(
            _url(hot_server, "/login"), {"password": "alt-pass"}, opener=opener
        )
        assert status == 200

        # … Datei wird geändert (wie bei neuer Installation / config set) …
        secret_file.write_text(
            'web:\n  enabled: true\n  token: "neu-token"\n  password: "neu-pass"\n',
            encoding="utf-8",
        )

        # Altes Passwort schlägt jetzt fehl …
        status, _body, _h = _post_form(
            _url(hot_server, "/login"), {"password": "alt-pass"}
        )
        assert status == 401

        # … neues Passwort funktioniert sofort – OHNE Daemon-Neustart.
        jar2 = http.cookiejar.CookieJar()
        opener2 = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar2))
        status, body, _h = _post_form(
            _url(hot_server, "/login"), {"password": "neu-pass"}, opener=opener2
        )
        assert status == 200
        assert "Test-Cup" in body

    def test_neues_api_token_wird_uebernommen(self, hot_server, secret_file):
        # Altes Token funktioniert …
        status, payload = _get(
            _url(hot_server, "/api/tournaments"),
            headers={"Authorization": "Bearer alt-token"},
        )
        assert status == 200

        # Datei ändern …
        secret_file.write_text(
            'web:\n  enabled: true\n  token: "neu-token"\n  password: "neu-pass"\n',
            encoding="utf-8",
        )

        # Altes Token wird abgelehnt …
        status, _payload = _get(
            _url(hot_server, "/api/tournaments"),
            headers={"Authorization": "Bearer alt-token"},
        )
        assert status == 401

        # … neues funktioniert.
        status, payload = _get(
            _url(hot_server, "/api/tournaments"),
            headers={"Authorization": "Bearer neu-token"},
        )
        assert status == 200
        assert payload["count"] == 1

    def test_ungueltige_yaml_datei_laesst_service_nicht_davon_abbringen(
        self, hot_server, secret_file
    ):
        # Erst einen erfolgreichen Load bewirken (gültiger Zustand gecacht) …
        status, _payload = _get(
            _url(hot_server, "/api/tournaments"),
            headers={"Authorization": "Bearer alt-token"},
        )
        assert status == 200

        # … dann wird die Datei während des "Editierens" ungültig: Der Server
        # muss mit dem letzten gültigen Wert weiterlaufen.
        secret_file.write_text("web:\n  enabled: true\n  token: [kaputt", encoding="utf-8")
        status, _payload = _get(
            _url(hot_server, "/api/tournaments"),
            headers={"Authorization": "Bearer alt-token"},
        )
        assert status == 200

        # Sobald die Datei wieder gültig ist, wird sie erneut übernommen.
        secret_file.write_text(
            'web:\n  enabled: true\n  token: "heil-again"\n', encoding="utf-8"
        )
        status, _payload = _get(
            _url(hot_server, "/api/tournaments"),
            headers={"Authorization": "Bearer heil-again"},
        )
        assert status == 200

    def test_ohne_watcher_gelten_startwerte_fest(self, db):
        # Ohne SecretWatcher (z.B. Tests) bleibt das übergebene Passwort fest.
        httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), _make_handler(db, TOKEN, PASSWORD)
        )
        httpd.daemon_threads = True
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            jar = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
            status, body, _h = _post_form(
                _url(httpd, "/login"), {"password": PASSWORD}, opener=opener
            )
            assert status == 200
            assert "Test-Cup" in body
        finally:
            httpd.shutdown()
            httpd.server_close()
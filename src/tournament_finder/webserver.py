"""Kleiner Weboberfläche-Zugriff auf die Turnier-Datenbank.

Bereitgestellt werden:
- GET  /style.css        -> gemeinsames Stylesheet (ohne Auth)
- GET  /login            -> Passwort-Login-Seite (Browser)
- POST /login             -> Passwort prüfen, Session-Cookie setzen
- GET  /logout            -> Session beenden
- GET  /                  -> HTML-Dashboard (Login/Token nötig)
- GET  /api/tournaments  -> JSON-Liste der Turniere (Login/Token nötig)
- GET  /api/runs         -> JSON-Liste der letzten Scans (Login/Token nötig)
- GET  /health            -> Liveness-Check (ohne Auth)

Authentifizierung (in dieser Reihenfolge geprüft):
1. Session-Cookie nach Browser-Login (HttpOnly, SameSite=Strict)
2. Authorization: Bearer <token>
3. ?token=<token> in der Query

web.token und web.password werden bei jeder Login-Prüfung aus der
config.yaml nachgeladen, sobald sich die Datei ändert (Hot-Reload über
SecretWatcher). Ein neues Passwort ist damit sofort wirksam – auch wenn
der Daemon bereits läuft.

Der Server ist für den persönlichen Gebrauch gedacht und sollte über
einen Tunnel (z.B. Cloudflare Tunnel / Tailscale) ans Internet
gestellt werden – siehe README.
"""

from __future__ import annotations

import hmac
import json
import logging
import secrets
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

from .config import AppConfig
from .db import TournamentDB

logger = logging.getLogger(__name__)

# Session- und Sicherheits-Einstellungen
SESSION_COOKIE = "tf_session"
SESSION_TTL_SECONDS = 12 * 3600        # 12 Stunden gültig
LOGIN_MAX_ATTEMPTS = 10                # Fehlanmeldungen ...
LOGIN_WINDOW_SECONDS = 300              # ... pro 5 Minuten je IP
MAX_BODY_BYTES = 4096                   # Login-POST-Körper begrenzen


class SecretWatcher:
    """Liest web.token/web.password bei Änderungen der config.yaml neu.

    Hintergrund: Ein laufender Daemon hält Secrets sonst nur einmalig beim
    Start im Speicher – eine neue Installation oder ein manuelles Ändern des
    Passworts in der config.yaml hätte dann erst nach dem Neustart gewirkt.
    Mit diesemWatcher wird die Datei bei jeder Login-Prüfung auf Änderung
    geprüft (st_mtime_ns) und der Wert neu gelesen, falls sie sich geändert
    hat. Bei Lese-/Parse-Fehlern (z.B. halbfertige Datei während des
    Editierens) bleibt der letzte gültige Wert wirksam.
    """

    def __init__(self, path: str | Path | None):
        self._path = Path(path) if path else None
        self._last_mtime_ns: int | None = None
        self._token = ""
        self._password = ""
        self._loaded = False

    @property
    def active(self) -> bool:
        return self._path is not None

    def secrets(self) -> tuple[str, str]:
        """Aktuelles (token, password) liefern; neu laden bei Dateiänderung."""
        if self._path is None:
            return self._token, self._password
        try:
            mtime_ns = self._path.stat().st_mtime_ns
        except OSError:
            # Datei nicht vorhanden/ungelesen: letzten bekannten Wert behalten
            return self._token, self._password

        if not self._loaded or mtime_ns != self._last_mtime_ns:
            try:
                with open(self._path, encoding="utf-8-sig") as f:
                    data = yaml.safe_load(f) or {}
                web = data.get("web") or {}
                self._token = str(web.get("token", "") or "")
                self._password = str(web.get("password", "") or "")
                self._last_mtime_ns = mtime_ns
                self._loaded = True
                logger.debug("Web-Secrets aus %s (neu) geladen", self._path)
            except (OSError, yaml.YAMLError) as e:
                # Datei gerade unlesbar/ungültig: letzten Wert behalten und
                # beim nächsten Versuch erneut lesen (mtime nicht setzen).
                logger.warning(
                    "Secret-Reload fehlgeschlagen (%s) – verwende letzten gültigen Wert", e
                )
        return self._token, self._password


def _make_handler(db: TournamentDB, token: str, password: str = "",
                  secret_watcher: SecretWatcher | None = None):
    """Handler-Klasse mit Zugriff auf Datenbank und Secrets erzeugen.

    Args:
        secret_watcher: Optionaler Datei-Watcher für web.token/web.password.
            Wenn gesetzt, werden die Secrets bei jeder Auth-Prüfung aus der
            config.yaml nachgeladen (Hot-Reload); sonst gelten die beim
            Start übergebenen Werte fest.
    """

    # Sitzungen: Session-ID -> Ablaufzeit (monotonic). In-Memory:
    # Ein Neustart des Daemons meldet alle Nutzer neu ab – okay für
    # den persönlichen Gebrauch.
    sessions: dict[str, float] = {}
    # Fehlanmeldungen pro IP-Adresse (für einfaches Rate-Limiting)
    login_failures: dict[str, list[float]] = {}
    state_lock = threading.Lock()

    def _current_secrets() -> tuple[str, str]:
        """Aktuelles (token, password); mit Watcher live aus der Datei."""
        if secret_watcher is not None and secret_watcher.active:
            return secret_watcher.secrets()
        return token, password

    def _create_session() -> str:
        sid = secrets.token_urlsafe(32)
        with state_lock:
            now = time.monotonic()
            # Abgelaufene Einträge gelegentlich wegräumen
            for key in [k for k, exp in sessions.items() if exp < now]:
                sessions.pop(key, None)
            sessions[sid] = now + SESSION_TTL_SECONDS
        return sid

    def _session_valid(sid: str) -> bool:
        with state_lock:
            expiry = sessions.get(sid)
            if expiry is None:
                return False
            if time.monotonic() > expiry:
                sessions.pop(sid, None)
                return False
            return True

    def _drop_session(sid: str) -> None:
        with state_lock:
            sessions.pop(sid, None)

    def _sid_from_cookie(handler) -> str:
        raw = handler.headers.get("Cookie", "")
        if not raw:
            return ""
        try:
            jar = SimpleCookie(raw)
        except Exception:  # noqa: BLE001
            return ""
        morsel = jar.get(SESSION_COOKIE)
        return morsel.value if morsel else ""

    def _login_allowed(ip: str) -> bool:
        now = time.monotonic()
        with state_lock:
            attempts = [t for t in login_failures.get(ip, [])
                        if now - t < LOGIN_WINDOW_SECONDS]
            login_failures[ip] = attempts
            return len(attempts) < LOGIN_MAX_ATTEMPTS

    def _record_login_failure(ip: str) -> None:
        with state_lock:
            login_failures.setdefault(ip, []).append(time.monotonic())

    class Handler(BaseHTTPRequestHandler):
        server_version = "TournamentFinder/0.3"

        def log_message(self, fmt, *args):  # noqa: A003
            logger.debug("web: %s - %s", self.address_string(), fmt % args)

        # ---- Auth ----------------------------------------------------
        def _authorized(self) -> bool:
            cur_token, cur_password = _current_secrets()
            # Für den Browser-Login gilt: Passwort wenn gesetzt, sonst Token.
            login_secret = cur_password if cur_password else cur_token
            if not cur_token and not login_secret:
                return False
            # 1) Session-Cookie (Browser-Login)
            sid = _sid_from_cookie(self)
            if sid and _session_valid(sid):
                return True
            # 2) Bearer-Token (API)
            header = self.headers.get("Authorization", "")
            if cur_token and header.startswith("Bearer "):
                if hmac.compare_digest(header[7:].strip(), cur_token):
                    return True
            # 3) Token als Query-Parameter (API / Lesezeichen)
            if cur_token:
                query = parse_qs(urlparse(self.path).query)
                values = query.get("token", [])
                if values and hmac.compare_digest(values[0], cur_token):
                    return True
            return False

        # ---- Antwort-Helfer ----------------------------------------------
        def _send_json(self, status: int, payload) -> None:
            body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, status: int, html: str, extra_headers=None) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for name, value in (extra_headers or []):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _send_css(self, css: str) -> None:
            body = css.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _redirect(self, location: str, extra_headers=None) -> None:
            self.send_response(303)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            for name, value in (extra_headers or []):
                self.send_header(name, value)
            self.end_headers()

        def _unauthorized(self) -> None:
            self._send_json(401, {"error": "Unauthorized – gültiges Token oder Login erforderlich"})

        # ---- Routing ---------------------------------------------------
        def do_GET(self) -> None:  # noqa: N802
            try:
                path = urlparse(self.path).path.rstrip("/") or "/"

                if path == "/health":
                    self._send_json(200, {"status": "ok"})
                    return

                if path == "/style.css":
                    self._send_css(_CSS)
                    return

                if path == "/login":
                    self._handle_login_page()
                    return

                if path == "/logout":
                    self._handle_logout()
                    return

                if not self._authorized():
                    # Browser soll zum Login geleitet werden, API bekommt 401
                    if path in ("/", "/index.html"):
                        self._redirect("/login")
                    else:
                        self._unauthorized()
                    return

                if path == "/api/tournaments":
                    self._handle_tournaments()
                elif path == "/api/runs":
                    self._handle_runs()
                elif path in ("/", "/index.html"):
                    self._handle_dashboard()
                else:
                    self._send_json(404, {"error": "Not found"})
            except Exception as e:  # noqa: BLE001
                logger.exception("Web-Fehler bei %s", self.path)
                try:
                    self._send_json(500, {"error": f"Interner Fehler: {e}"})
                except Exception:
                    pass

        def do_POST(self) -> None:  # noqa: N802
            try:
                path = urlparse(self.path).path.rstrip("/") or "/"
                if path != "/login":
                    self._send_json(404, {"error": "Not found"})
                    return
                self._handle_login_post()
            except Exception as e:  # noqa: BLE001
                logger.exception("Web-Fehler bei POST %s", self.path)
                try:
                    self._send_json(500, {"error": f"Interner Fehler: {e}"})
                except Exception:
                    pass

        # ---- Login -----------------------------------------------------
        def _handle_login_page(self) -> None:
            if self._authorized():
                self._redirect("/")
                return
            self._send_html(200, _render_login_page(error=""))

        def _handle_login_post(self) -> None:
            ip = self.client_address[0] if self.client_address else "?"

            if not _login_allowed(ip):
                logger.warning("Login-Rate-Limit für %s erreicht", ip)
                self._send_html(
                    429,
                    _render_login_page(error="Zu viele Fehlversuche – bitte 5 Minuten warten."),
                    extra_headers=[("Retry-After", str(LOGIN_WINDOW_SECONDS))],
                )
                return

            # Body lesen (begrenzt)
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
            except ValueError:
                length = 0
            length = max(0, min(length, MAX_BODY_BYTES))
            body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
            form = parse_qs(body)
            submitted = form.get("password", [""])[0]

            # Secrets live aus der config.yaml holen (Hot-Reload): So wirkt
            # ein neues Passwort sofort, auch wenn der Daemon schon läuft.
            cur_token, cur_password = _current_secrets()
            login_secret = cur_password if cur_password else cur_token

            if not login_secret or not hmac.compare_digest(submitted, login_secret):
                _record_login_failure(ip)
                logger.warning("Fehlgeschlagener Login-Versuch von %s", ip)
                self._send_html(401, _render_login_page(error="Falsches Passwort."))
                return

            # Erfolg: Fehlzählung löschen, Session setzen
            with state_lock:
                login_failures.pop(ip, None)
            sid = _create_session()
            cookie = (
                f"{SESSION_COOKIE}={sid}; Path=/; HttpOnly; "
                f"SameSite=Strict; Max-Age={SESSION_TTL_SECONDS}"
            )
            logger.info("Erfolgreicher Login von %s", ip)
            self._redirect("/", extra_headers=[("Set-Cookie", cookie)])

        def _handle_logout(self) -> None:
            sid = _sid_from_cookie(self)
            if sid:
                _drop_session(sid)
            cookie = f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
            self._redirect("/login", extra_headers=[("Set-Cookie", cookie)])

        # ---- API -----------------------------------------------------
        def _handle_tournaments(self) -> None:
            query = parse_qs(urlparse(self.path).query)
            q = query.get("q", [None])[0]
            upcoming = query.get("upcoming", ["0"])[0] not in ("0", "false", "")
            try:
                limit = min(int(query.get("limit", ["500"])[0]), 5000)
                offset = max(int(query.get("offset", ["0"])[0]), 0)
            except ValueError:
                self._send_json(400, {"error": "limit/offset müssen Zahlen sein"})
                return

            from datetime import date
            tournaments = db.list_tournaments(
                limit=limit, offset=offset, q=q,
                upcoming_only=upcoming, today=date.today(),
            )
            self._send_json(200, {"count": len(tournaments), "tournaments": tournaments})

        def _handle_runs(self) -> None:
            query = parse_qs(urlparse(self.path).query)
            try:
                limit = min(int(query.get("limit", ["20"])[0]), 500)
            except ValueError:
                limit = 20
            self._send_json(200, {"runs": db.recent_runs(limit=limit)})

        def _handle_dashboard(self) -> None:
            from datetime import date
            tournaments = db.list_tournaments(limit=500, upcoming_only=True, today=date.today())
            runs = db.recent_runs(limit=10)
            self._send_html(200, _render_dashboard(tournaments, runs))

    return Handler


_CSS = """
:root {
  --bg: #eef1f6;
  --surface: #ffffff;
  --surface-alt: #f7f9fc;
  --border: #d9e0ea;
  --text: #1c2430;
  --muted: #5d6b7e;
  --accent: #2a6df4;
  --accent-hover: #1b5cd7;
  --accent-soft: #e8f0fe;
  --ok-bg: #e7f6ec;
  --ok-fg: #1b7a3d;
  --warn-bg: #fff3e0;
  --warn-fg: #a15c00;
  --err-bg: #fdecea;
  --err-fg: #b3261e;
  --shadow: 0 2px 10px rgba(20, 35, 60, .08);
  --radius: 12px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #10151c;
    --surface: #18202b;
    --surface-alt: #1e2937;
    --border: #2b3949;
    --text: #e7edf5;
    --muted: #9aa8ba;
    --accent: #4d8dff;
    --accent-hover: #6a9fff;
    --accent-soft: #1d2f4f;
    --ok-bg: #16311f;
    --ok-fg: #6bd68f;
    --warn-bg: #3a2a12;
    --warn-fg: #ffc46b;
    --err-bg: #3b1a18;
    --err-fg: #ff8f87;
    --shadow: 0 2px 12px rgba(0, 0, 0, .35);
  }
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  padding: 2rem 1.25rem 3rem;
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  font-size: 15px;
  line-height: 1.5;
  background: var(--bg);
  color: var(--text);
  min-height: 100vh;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
h1 { font-size: 1.55rem; line-height: 1.25; margin: 0; }
h2 { font-size: 1.1rem; margin: 0; }
.muted { color: var(--muted); font-size: .85rem; }

/* ---- Layout ---- */
.page { max-width: 1180px; margin: 0 auto; }
.page-header {
  display: flex; flex-wrap: wrap; gap: 1rem;
  align-items: center; justify-content: space-between;
  margin-bottom: 1.5rem;
}
.subtitle { margin: .25rem 0 0; color: var(--muted); font-size: .95rem; }
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  margin-bottom: 1.5rem;
  overflow: hidden;
}
.card-head {
  display: flex; align-items: center; gap: .65rem;
  padding: .9rem 1.15rem;
  border-bottom: 1px solid var(--border);
  background: var(--surface-alt);
}
.count {
  display: inline-block; min-width: 1.6rem; padding: .05rem .5rem;
  border-radius: 999px; background: var(--accent-soft); color: var(--accent);
  font-size: .8rem; font-weight: 600; text-align: center;
}

/* ---- Buttons ---- */
.btn {
  display: inline-flex; align-items: center; justify-content: center;
  padding: .5rem .95rem;
  border: 1px solid var(--border); border-radius: 8px;
  background: var(--surface); color: var(--text);
  font-size: .9rem; font-weight: 500; cursor: pointer;
  transition: background .15s, border-color .15s;
}
.btn:hover { background: var(--surface-alt); text-decoration: none; }
.btn.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
.btn.primary:hover { background: var(--accent-hover); border-color: var(--accent-hover); }
.btn.small { padding: .28rem .6rem; font-size: .8rem; }

/* ---- Tables ---- */
.table-wrap { width: 100%; overflow-x: auto; }
table { width: 100%; border-collapse: collapse; }
th, td {
  padding: .65rem 1rem;
  text-align: left;
  vertical-align: top;
  border-bottom: 1px solid var(--border);
  font-size: .9rem;
}
thead th {
  position: sticky; top: 0; z-index: 1;
  background: var(--surface);
  color: var(--muted);
  font-size: .75rem; font-weight: 600;
  letter-spacing: .04em; text-transform: uppercase;
  white-space: nowrap;
}
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: var(--surface-alt); }
tbody tr.empty:hover { background: transparent; }
td.name { font-weight: 600; min-width: 14rem; }
td.date { white-space: nowrap; font-variant-numeric: tabular-nums; }
td.message { max-width: 32rem; word-break: break-word; }
td.col-link { white-space: nowrap; }

/* ---- Badges ---- */
.badge {
  display: inline-block; padding: .12rem .55rem;
  border-radius: 999px; font-size: .78rem; font-weight: 600;
  white-space: nowrap;
  background: var(--surface-alt); color: var(--muted);
  border: 1px solid var(--border);
}
.badge.ok { background: var(--ok-bg); color: var(--ok-fg); border-color: transparent; }
.badge.warn { background: var(--warn-bg); color: var(--warn-fg); border-color: transparent; }
.badge.err { background: var(--err-bg); color: var(--err-fg); border-color: transparent; }

/* ---- Login ---- */
.login-body {
  display: flex; align-items: center; justify-content: center;
  padding: 1.25rem;
}
.login-card { width: min(22rem, 100%); padding: 1.75rem; margin: 0; }
.login-card h1 { font-size: 1.3rem; margin-bottom: 1.1rem; }
label { display: block; font-size: .85rem; font-weight: 500; margin-bottom: .35rem; }
input[type=password] {
  width: 100%; padding: .6rem .7rem; margin-bottom: 1rem;
  border: 1px solid var(--border); border-radius: 8px;
  background: var(--surface); color: var(--text);
  font-size: 1rem;
}
input[type=password]:focus { outline: 2px solid var(--accent); outline-offset: 1px; border-color: transparent; }
.login-card .btn { width: 100%; }
.error {
  margin: 0 0 .9rem; padding: .55rem .7rem;
  border-radius: 8px;
  background: var(--err-bg); color: var(--err-fg);
  font-size: .88rem;
}
.login-card .muted { margin: .9rem 0 0; }

/* ---- Footer ---- */
.page-foot { color: var(--muted); font-size: .82rem; text-align: center; margin-top: 1.5rem; }
@media (max-width: 600px) {
  body { padding: 1.1rem .7rem 2rem; }
  h1 { font-size: 1.3rem; }
  th, td { padding: .55rem .65rem; }
}
"""


def _render_login_page(error: str) -> str:
    """Einfaches Login-Formular (dependency-frei)."""
    error_html = (
        f'<p class="error">{_escape(error)}</p>' if error else ""
    )
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Tournament Finder – Login</title>
<link rel="stylesheet" href="/style.css">
</head>
<body class="login-body">
<div class="card login-card">
<h1>🏸 Tournament Finder</h1>
{error_html}
<form method="post" action="/login">
  <label for="password">Passwort</label>
  <input type="password" id="password" name="password" autofocus required>
  <button class="btn primary" type="submit">Anmelden</button>
</form>
<p class="muted">Das Passwort steht in der config.yaml (web.password bzw. web.token).</p>
</div>
</body>
</html>"""


def _render_dashboard(tournaments: list[dict], runs: list[dict]) -> str:
    """Einfaches, dependency-freies HTML-Dashboard mit CSS-Styling."""
    rows = []
    for t in tournaments:
        notified = bool(t.get("notified_at"))
        notified_html = (
            '<span class="badge ok">ja</span>' if notified
            else '<span class="badge warn">nein</span>'
        )
        deadline = _escape(t.get("registration_deadline") or "–")
        start = _escape(t.get("start_date") or "–")
        name = _escape(t.get("name", ""))
        location = _escape(t.get("location", ""))
        url = t.get("url") or ""
        link = (
            f'<a class="btn small" href="{_escape(url)}" target="_blank" '
            f'rel="noopener noreferrer">Öffnen</a>'
            if url else "–"
        )
        rows.append(
            f'<tr><td class="name">{name}</td><td>{location}</td>'
            f'<td class="date">{start}</td><td class="date">{deadline}</td>'
            f'<td>{notified_html}</td><td class="col-link">{link}</td></tr>'
        )

    run_rows = []
    for r in runs:
        raw_status = str(r.get("status", ""))
        status = _escape(raw_status)
        lowered = raw_status.lower()
        if any(w in lowered for w in ("ok", "erfolg", "success")):
            badge_cls = "ok"
        elif any(w in lowered for w in ("fehl", "error", "err", "fail")):
            badge_cls = "err"
        else:
            badge_cls = "warn"
        started = _escape(str(r.get("started_at", ""))[:19].replace("T", " "))
        message = _escape((r.get("message") or "")[:120])
        run_rows.append(
            f'<tr><td class="date">{started}</td>'
            f'<td><span class="badge {badge_cls}">{status}</span></td>'
            f'<td class="message">{message}</td></tr>'
        )

    count = len(tournaments)
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="60">
<meta name="robots" content="noindex, nofollow">
<title>Tournament Finder</title>
<link rel="stylesheet" href="/style.css">
</head>
<body>
<div class="page">
<header class="page-header">
  <div>
    <h1>🏸 Tournament Finder</h1>
    <p class="subtitle">{count} kommende Turniere in der Datenbank</p>
  </div>
  <a class="btn" href="/logout">Abmelden</a>
</header>

<section class="card">
  <div class="card-head">
    <h2>Kommende Turniere</h2>
    <span class="count">{count}</span>
  </div>
  <div class="table-wrap">
  <table>
  <thead><tr><th>Turnier</th><th>Ort</th><th>Start</th><th>Meldeschluss</th><th>benachrichtigt</th><th></th></tr></thead>
  <tbody>{''.join(rows) or '<tr class="empty"><td colspan="6" class="muted">Keine Turniere in der Datenbank.</td></tr>'}</tbody>
  </table>
  </div>
</section>

<section class="card">
  <div class="card-head">
    <h2>Letzte Scans</h2>
    <span class="count">{len(runs)}</span>
  </div>
  <div class="table-wrap">
  <table>
  <thead><tr><th>Gestartet</th><th>Status</th><th>Meldung</th></tr></thead>
  <tbody>{''.join(run_rows) or '<tr class="empty"><td colspan="3" class="muted">Keine Scans aufgezeichnet.</td></tr>'}</tbody>
  </table>
  </div>
</section>

<p class="page-foot">Aktualisiert sich automatisch jede Minute. API-Zugriff auch per ?token=... oder Authorization-Header möglich.</p>
</div>
</body>
</html>"""


def _escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def start_web_server(config: AppConfig, db: TournamentDB) -> ThreadingHTTPServer | None:
    """Web-Server im Hintergrund starten (Daemon-Thread).

    Returns:
        Den laufenden Server oder None wenn web.enabled=false.
    """
    if not config.web.enabled:
        return None

    # Secret-Watcher: lädt web.token/web.password bei Dateiänderung neu,
    # damit ein neues Passwort (z.B. nach erneuter Installation oder
    # 'config set web.password ...') sofort am Login wirkt.
    watcher = SecretWatcher(config.config_path) if config.config_path else None

    handler = _make_handler(
        db, config.web.token, config.web.password, secret_watcher=watcher
    )
    server = ThreadingHTTPServer((config.web.host, config.web.port), handler)
    # Damit der Server den Prozess nicht hält (Daemon-Modus endet sauber)
    server.daemon_threads = True

    thread = threading.Thread(
        target=server.serve_forever,
        name="tournament-finder-web",
        daemon=True,
    )
    thread.start()
    logger.info(
        "Web-Server gestartet auf http://%s:%d (Login/Token-Auth aktiv%s)",
        config.web.host, config.web.port,
        ", Secret-Hot-Reload aktiv" if watcher is not None else "",
    )
    return server
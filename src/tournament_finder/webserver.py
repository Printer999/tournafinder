"""Kleiner Weboberfläche-Zugriff auf die Turnier-Datenbank.

Bereitgestellt werden:
- GET /                 -> einfaches HTML-Dashboard (Token nötig)
- GET /api/tournaments  -> JSON-Liste der Turniere (Token nötig)
- GET /api/runs         -> JSON-Liste der letzten Scans (Token nötig)
- GET /health           -> Liveness-Check (ohne Token)

Authentifizierung per Bearer-Token (Header) oder ?token=... (Query).
Der Server ist für den persönlichen Gebrauch gedacht und sollte über
einen Tunnel (z.B. Cloudflare Tunnel / Tailscale) ans Internet
gestellt werden – siehe README.
"""

from __future__ import annotations

import hmac
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .config import AppConfig
from .db import TournamentDB

logger = logging.getLogger(__name__)


def _make_handler(db: TournamentDB, token: str):
    """Handler-Klasse mit Zugriff auf Datenbank und Token erzeugen."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "TournamentFinder/0.2"

        def log_message(self, fmt, *args):  # noqa: A003
            logger.debug("web: %s - %s", self.address_string(), fmt % args)

        # ---- Auth ----------------------------------------------------
        def _authorized(self) -> bool:
            if not token:
                return False
            header = self.headers.get("Authorization", "")
            if header.startswith("Bearer "):
                if hmac.compare_digest(header[7:].strip(), token):
                    return True
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            values = query.get("token", [])
            if values and hmac.compare_digest(values[0], token):
                return True
            return False

        def _send_json(self, status: int, payload) -> None:
            body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, status: int, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _unauthorized(self) -> None:
            self._send_json(401, {"error": "Unauthorized – gültiges Token erforderlich"})

        # ---- Routing ---------------------------------------------------
        def do_GET(self) -> None:  # noqa: N802
            try:
                parsed = urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"

                if path == "/health":
                    self._send_json(200, {"status": "ok"})
                    return

                if not self._authorized():
                    self._unauthorized()
                    return

                if path == "/api/tournaments":
                    self._handle_tournaments(parsed)
                elif path == "/api/runs":
                    self._handle_runs(parsed)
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

        def _handle_tournaments(self, parsed) -> None:
            query = parse_qs(parsed.query)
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

        def _handle_runs(self, parsed) -> None:
            query = parse_qs(parsed.query)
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


def _render_dashboard(tournaments: list[dict], runs: list[dict]) -> str:
    """Einfaches, dependency-freies HTML-Dashboard."""
    rows = []
    for t in tournaments:
        notified = "ja" if t.get("notified_at") else "nein"
        deadline = t.get("registration_deadline") or "–"
        start = t.get("start_date") or "–"
        name = _escape(t.get("name", ""))
        location = _escape(t.get("location", ""))
        url = t.get("url") or ""
        link = f'<a href="{_escape(url)}">Link</a>' if url else "–"
        rows.append(
            f"<tr><td>{name}</td><td>{location}</td><td>{start}</td>"
            f"<td>{deadline}</td><td>{notified}</td><td>{link}</td></tr>"
        )

    run_rows = []
    for r in runs:
        status = _escape(r.get("status", ""))
        started = _escape(str(r.get("started_at", ""))[:19].replace("T", " "))
        message = _escape((r.get("message") or "")[:120])
        run_rows.append(f"<tr><td>{started}</td><td>{status}</td><td>{message}</td></tr>")

    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="60">
<title>Tournament Finder</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 2rem; background: #f5f5f5; color: #222; }}
  h1 {{ font-size: 1.4rem; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; margin-bottom: 2rem; }}
  th, td {{ border: 1px solid #ddd; padding: 0.5rem 0.75rem; text-align: left; font-size: 0.9rem; }}
  th {{ background: #eee; }}
  .muted {{ color: #666; font-size: 0.85rem; }}
</style>
</head>
<body>
<h1>🏸 Tournament Finder – {len(tournaments)} kommende Turniere</h1>
<table>
<thead><tr><th>Turnier</th><th>Ort</th><th>Start</th><th>Meldeschluss</th><th>benachrichtigt</th><th></th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="6" class="muted">Keine Turniere in der Datenbank.</td></tr>'}</tbody>
</table>
<h1>Letzte Scans</h1>
<table>
<thead><tr><th>Gestartet</th><th>Status</th><th>Meldung</th></tr></thead>
<tbody>{''.join(run_rows) or '<tr><td colspan="3" class="muted">Keine Scans aufgezeichnet.</td></tr>'}</tbody>
</table>
<p class="muted">Aktualisiert sich automatisch jede Minute. Token-Zugriff über ?token=... oder Authorization-Header.</p>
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

    handler = _make_handler(db, config.web.token)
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
        "Web-Server gestartet auf http://%s:%d (Token-Auth aktiv)",
        config.web.host, config.web.port,
    )
    return server
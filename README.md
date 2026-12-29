# Tournafinder

**Badminton-Turniere finden – automatisch, zuverlässig, mit Push-Benachrichtigungen.**

Tournafinder durchsucht [dbv.turnier.de](https://dbv.turnier.de) nach Badminton-Turnieren
in einem konfigurierbaren Umkreis, merkt sich alle gefundenen Turniere dauerhaft in einer
SQLite-Datenbank und schickt dir neue Turniere sowie Erinnerungen an Meldeschlüsse als
Push-Nachricht auf dein Handy (via [ntfy.sh](https://ntfy.sh)). Dazu stellt es die
Datenbank als Web-Dashboard und JSON-API bereit.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## Funktionen

- 🏟️ **Standortbasierte Suche**: Turniere innerhalb eines konfigurierbaren Radius (Standard: 50 km) um deinen Standort
- 📅 **Datumsfilter**: nur Turniere in einem konfigurierbaren Zeitraum (Standard: 90 Tage in die Zukunft)
- 📱 **Push-Benachrichtigungen** via ntfy.sh: neue Turniere sofort, plus Erinnerung X Tage vor dem Meldeschluss
- 💾 **SQLite-Datenbank**: alle gefundenen Turniere werden persistent gespeichert; bereits benachrichtigte Turniere erscheinen nie wieder doppelt; jede Lauf-Historie (Erfolg/Fehler) wird aufgezeichnet
- 🌐 **Web-Dashboard + JSON-API**: der Daemon macht die Datenbank im Browser verfügbar (Login mit Passwort, abgesichert per Token)
- ⏰ **Daemon-Modus**: läuft als Hintergrundprozess und scannt automatisch zu den konfigurierten Uhrzeiten – auch über Neustarts hinweg
- 🛡️ **Fehler-Toleranz**: ein fehlgeschlagener Scan beendet den Daemon nicht; Fehler werden mit Cooldown per ntfy gemeldet, der nächste planmäßige Scan läuft normal weiter

## Installation

### Voraussetzungen

- Windows 10/11 (getestet); Linux/macOS funktioniert grundsätzlich ebenfalls (Daemon-Steuerung `service` ist Windows-spezifisch)
- [uv](https://docs.astral.sh/uv/) (bringt Python 3.15+ automatisch mit) – oder ein manuell installiertes Python 3.15+

### Schnellstart unter Windows (empfohlen)

Das Installationsskript fragt alle Einstellungen interaktiv ab (Standort, Suchradius,
ntfy-Topic, Scan-Zeiten, Web-Login), schreibt die `config.yaml`, installiert die
Abhängigkeiten und richtet den Autostart ein:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
```

Das Skript beendet einen eventuell laufenden alten Daemon **vor** dem Schreiben der
Konfiguration und startet nach der Installation automatisch einen frischen Daemon mit
der neuen Konfiguration. Das generierte Web-Login-Passwort wird in die Zwischenablage
kopiert – dort ist es sofort gültig (kein Neustart nötig).

Deinstallation (Datendateien bleiben erhalten):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\uninstall_windows.ps1
```

### Manuelle Installation (alle Plattformen)

```bash
git clone https://github.com/Printer999/tournafinder.git
cd tournafinder
uv sync                      # installiert Abhängigkeiten + Projekt selbst
uv run tournafinder --help    # fertig
```

Ohne uv (klassisches pip/virtualenv):

```bash
python -m venv .venv
.venv\Scripts\activate        # unter Windows;  Linux/macOS: source .venv/bin/activate
pip install -e .
tournafinder --help
```

## Erste Schritte

1. **Konfiguration prüfen**: `uv run tournafinder config show` zeigt alle aktuellen
   Werte (Geheimnisse maskiert). Das Wichtigste: `location.postal_code` (deine PLZ),
   `search_radius_km` und `ntfy.topic`.
2. **ntfy-Topic einrichten**: Installiere die ntfy-App ([Android](https://ntfy.sh/app)/
   [iOS](https://apps.apple.com/us/app/ntfy/id1625396347)) oder nutze
   [ntfy.sh im Browser](https://ntfy.sh). Wähle einen **geheimen, schwer ratbaren**
   Topic-Namen und trage ihn in `config.yaml` ein (`ntfy.topic`).
3. **Ersten Scan starten**: `uv run tournafinder --force` – findet Turniere sofort
   (ohne Scan-Intervall-Sperre) und sendet Benachrichtigungen.
4. **Dauerbetrieb**: `uv run tournafinder --daemon` startet den Hintergrundprozess,
   der zu den konfigurierten Zeiten scannt und das Web-Dashboard bereitstellt.

## Konfiguration

Alle Einstellungen liegen in der `config.yaml` im Projektverzeichnis
(Vorlage: `config.example.yaml`). Die Datei ist bewusst **nicht** versioniert,
da sie persönliche Daten enthält (Standort, ntfy-Topic, Web-Token/Passwort).

```yaml
# Standort für die Radius-Suche
location:
  postal_code: "89134"
  name: "Arnegg/Blaustein"

search_radius_km: 50            # Suchradius in Kilometern

date_range:
  days_ahead: 90                # Tage in die Zukunft suchen
  days_behind: 7                # Tage zurück einbeziehen (Nachschau)

ntfy:
  topic: "DEIN-GEHEIMES-TOPIC"  # leer = keine Benachrichtigungen
  priority: 3                   # 1=min … 5=max
  tags: ["trophy", "badminton"]
  reminder_days_before: 5        # Erinnerung X Tage vor Meldeschluss

scan_interval_days: 7            # nur für Einmal-Läufe (Daemon: schedule.times)

database_file: "tournaments.db"  # SQLite-Datenbank (Duplikat-Vermeidung)
geocode_cache_file: "geocache.json"

schedule:
  times: ["09:00", "21:00"]     # Daemon-Scanzeiten (HH:MM)
  # days_of_week: [0,1,2,3,4]   # optional: nur an Wochentagen (0=Mo … 6=So)

web:
  enabled: true
  host: "127.0.0.1"             # nur lokal binden – Exponierung über Tunnel!
  port: 8080
  token: "SICHERES-ZUFALLSTOKEN"        # für API-Zugriff
  password: ""                          # Browser-Login; leer = Token als Passwort

notify_errors: true               # Fehler per ntfy melden (mit Cooldown)
log_file: "tournafinder.log"      # Dauerbetrieb-Log (leer = nur Konsole)
```

## Verwendung

### Einmaliger Lauf

```bash
uv run tournafinder                  # respektiert scan_interval_days
uv run tournafinder --force          # Scan-Intervall ignorieren (sofort suchen)
uv run tournafinder --dry-run        # nur loggen: keine Pushes, kein DB-Write
uv run tournafinder --verbose        # Debug-Logging
uv run tournafinder --config pfad/zur/config.yaml
```

### Daemon (Hintergrundprozess, zeitgesteuert)

```bash
uv run tournafinder --daemon
```

Der Daemon startet den Web-Server (falls `web.enabled: true`) und scannt zu den
Zeiten aus `schedule.times`. Unter Windows gibt es dafür auch die Befehle
`tournafinder service start/stop/status/restart` (siehe „Für Entwickler:innen").

### Web-Dashboard & API

| Pfad | Auth | Beschreibung |
|------|------|-------------|
| `GET /` | Login/Token | HTML-Dashboard (Turniere + letzte Scans, Auto-Refresh 60 s) |
| `POST /login` | – | Browser-Login mit `web.password` (falls leer: `web.token`) |
| `GET /api/tournaments` | Token | JSON-Liste; Parameter: `q` (Suchtext), `upcoming=1`, `limit`, `offset` |
| `GET /api/runs` | Token | JSON der letzten Scans; Parameter: `limit` |
| `GET /health` | nein | reiner Liveness-Check |

API-Zugriff per Header `Authorization: Bearer <token>` oder `?token=<token>`.

**Passwort-/Token-Änderungen wirken sofort:** `web.token` und `web.password`
werden vom laufenden Daemon bei jeder Login-Prüfung neu aus der `config.yaml`
geladen (Hot-Reload). Ein neues Passwort gilt also **sofort** – auch ohne
Daemon-Neustart, z. B. nach `tournafinder config set web.password <neues-passwort>`.

### Über das Internet zugreifen

Der Web-Server bindet standardmäßig nur `127.0.0.1` – das ist bewusst so.
Für Zugriff von unterwegs **kein Portforwarding** einrichten, sondern einen Tunnel verwenden:

**Variante 1: Tailscale (empfohlen, privat & sicher)**

Rechner mit Tailscale versehen; dann ist der Web-Server von allen eigenen
Geräten über die Tailscale-IP erreichbar, ohne öffentlich exponiert zu werden.
Hilfsskript: `scripts\tunnel_tailscale.ps1`.

**Variante 2: Cloudflare Tunnel (quick tunnel, ohne Account)**

```bash
cloudflared tunnel --url http://127.0.0.1:8080
```

Cloudflare zeigt eine öffentliche URL der Form `https://<zufällig>.trycloudflare.com`
an (ändert sich bei jedem Neustart; für feste URL einen benannten Tunnel anlegen).
Hilfsskript: `scripts\tunnel_cloudflare.ps1`.

**Sicherheit:** Der Token/das Passwort in `config.yaml` ist der einzige Schutz vor
unbefugtem Zugriff – nicht weitergeben und bei Verdacht rotieren
(`tournafinder config generate-password --apply`). `/health` ist bewusst ohne
Auth erreichbar (reiner Liveness-Check).

## Für Entwickler:innen / Fortgeschrittene

### Terminal-Management (optional, Windows)

Bequeme Konfiguration und Daemon-Steuerung direkt per Kommandozeile – ohne die
YAML-Datei von Hand zu bearbeiten:

```bash
tournafinder config keys                     # verfügbare Schlüssel + Typen
tournafinder config show                      # alle Werte (Geheimnisse ••••)
tournafinder config show --secrets            # … inkl. Klartext
tournafinder config get web.port              # einzelner Wert als JSON
tournafinder config set search_radius_km 75   # Wert setzen (validiert!)
tournafinder config set web.password <pw>     # Login-Passwort ändern (wirkt sofort)
tournafinder config unset ntfy.topic          # Wert entfernen (Default wirkt)
tournafinder config generate-password --apply  # sicheres Passwort erzeugen + übernehmen
tournafinder config generate-token --apply     # sicheres API-Token erzeugen + übernehmen
tournafinder config wizard                     # interaktiver Assistent durch alles

tournafinder service status    # Task-Scheduler, laufende Prozesse, Web-Port
tournafinder service start     # Daemon starten
tournafinder service stop      # Daemon stoppen
tournafinder service restart   # neu starten (nach Konfigurationsänderung)
```

Eigenschaften der Schreibbefehle (`set`/`unset`/`generate-* --apply`):

- **Validierung vor dem Schreiben**: Die komplette Konfiguration wird gegen dieselben
  Regeln geprüft wie beim Laden (z. B. `web.token` Pflicht bei aktivem Web-Server,
  Zeitformate, Bereichswerte). Bei einem Fehler bleibt die Datei unverändert.
- **Sicherung**: Vor dem Überschreiben wird `config.yaml.bak` angelegt
  (abschaltbar mit `--no-backup`).
- **Unbekannte Schlüssel** in der Datei bleiben erhalten.
- `web.token`/`web.password`: Hot-Reload (sofort wirksam). Alle anderen Änderungen
  brauchen einen Daemon-Neustart; mit `--restart` passiert das direkt:
  `tournafinder config set web.port 9090 --restart`.

### Tests ausführen

```bash
uv sync --group dev
uv run pytest
```

Die Testsuite läuft vollständig offline (kein Netzwerkzugriff).

### Architektur

- **config.py**: Lädt und validiert die Konfiguration aus `config.yaml`
  (inkl. Zeitplan-Formate, Web-Token-Pflicht bei aktivem Web-Server)
- **configcli.py**: Terminal-Konfiguration (`tournafinder config …`) mit
  Typ-Umwandlung und Validierung vor dem Schreiben
- **service.py**: Daemon-Steuerung per Terminal (`tournafinder service …`,
  Windows: Task-Scheduler + Prozesssteuerung)
- **fetcher.py**: Ruft Turnierdaten von dbv.turnier.de ab (DoSearch-AJAX-Endpunkt
  mit serverseitigem PLZ/Distanzfilter)
- **geolocation.py**: Haversine-Distanzberechnung, Nominatim-Fallback mit
  persistentem Cache und Throttling (max. 1 Anfrage/s gemäß Nutzungsrichtlinie)
- **filter.py**: Filtert nach Standort und Datum; fail-open bei nicht auflösbaren Standorten
- **db.py**: SQLite (WAL-Modus, thread-sicher): Turniere (Duplikat-Vermeidung),
  Lauf-Historie, Meta-Werte
- **scheduler.py**: Berechnet den nächsten Scan-Zeitpunkt aus `schedule.times`
- **webserver.py**: Eingebetteter HTTP-Server (stdlib) mit Token-/Passwort-Auth;
  Hot-Reload der Login-Secrets (SecretWatcher)
- **ntfy.py**: Benachrichtigungen über ntfy.sh (neue Turniere, Erinnerungen, Fehler)
- **__init__.py**: Orchestriert alles (CLI: `--force`, `--dry-run`, `--daemon`, `--config`, `--verbose`)

### Datenquelle & Nutzungsrichtlinien

Die Turnierdaten stammen von dbv.turnier.de; die Geocoding-Fallbacks nutzen
[Nominatim/OpenStreetMap](https://operations.osmfoundation.org/policies/nominatim/)
(max. 1 Anfrage/Sekunde, persistent gecacht). Bitte responsibly nutzen und die
Anbieter-AGBs respektieren.

## Lizenz

[MIT](LICENSE) © 2026 Printer999
# Tournament Finder

Ein Python-Tool zum Finden von Badminton-Turnieren in der Umgebung,
Benachrichtigung via ntfy.sh, dauerhafter Speicherung aller gefundenen
Turniere in einer SQLite-Datenbank (Duplikat-Vermeidung), Web-Zugriff
auf diese Datenbank und zeitgesteuerter Dauerbetrieb als Hintergrundprozess.

## Funktionen

- **Standortbasierte Suche**: Findet Turniere innerhalb eines konfigurierbaren Radius (standardmäßig 50 km) um einen gegebenen Standort
- **Datumsfilterung**: Sucht Turniere in einem konfigurierbaren Zeitraum (standardmäßig 90 Tage in die Zukunft)
- **ntfy.sh Benachrichtigungen**: Sendet Push-Benachrichtigungen für neue Turniere und Erinnerungen an den Meldeschluss
- **SQLite-Datenbank**: Alle gefundenen Turniere werden persistent gespeichert (`tournaments.db`); bereits benachrichtigte Turniere werden nie erneut vorgeschlagen. Lauf-Historie (Erfolg/Fehler) wird ebenfalls aufgezeichnet.
- **Web-API + Dashboard**: Der Daemon stellt die Datenbank über HTTP bereit (JSON-API und einfaches HTML-Dashboard), abgesichert per Token
- **Daemon-Modus**: Läuft als Hintergrundprozess und scannt zu den konfigurierten Uhrzeiten (`schedule.times`, optional nur an bestimmten Wochentagen)
- **Fehlerbenachrichtigung**: Fehler werden dynamisch per ntfy gemeldet (mit Cooldown, damit es nicht spammt); der Daemon läuft nach einem Fehler weiter

## Installation

1. Python 3.15+ installieren
2. Abhängigkeiten installieren:
   ```bash
   uv sync
   ```

### Windows: Komplette Installation (Daemon + Task-Scheduler)

Das mitgelieferte Skript fragt alle Einstellungen interaktiv ab, schreibt
die `config.yaml`, installiert die Abhängigkeiten und registriert eine
Task-Scheduler-Aufgabe „TournamentFinder", die den Daemon beim Anmelden
versteckt im Hintergrund startet:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
```

Entfernen des Tasks (Datendateien bleiben erhalten):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\uninstall_windows.ps1
```

## Konfiguration

Die Konfiguration erfolgt über die `config.yaml` im Projektverzeichnis
(Vorlage: `config.example.yaml`). Die Datei ist bewusst nicht versioniert,
da sie persönliche Daten (ntfy-Topic, Standort, Web-Token) enthält.

### Bequem per Terminal: `tournament-finder config`

Alle Einstellungen lassen sich auch direkt per Terminal anzeigen und
ändern – ohne die YAML-Datei von Hand zu bearbeiten:

```bash
tournament-finder config keys                     # verfügbare Schlüssel + Typen
tournament-finder config show                      # alle Werte (Geheimnisse ••••)
tournament-finder config show --secrets            # … inkl. Klartext
tournament-finder config get web.port              # einzelner Wert als JSON
tournament-finder config set search_radius_km 75   # Wert setzen (validiert!)
tournament-finder config set web.password <pw>     # Login-Passwort ändern
tournament-finder config unset ntfy.topic          # Wert entfernen (Default wirkt)
tournament-finder config generate-password --apply  # sicheres Passwort erzeugen + übernehmen
tournament-finder config generate-token --apply     # sicheres API-Token erzeugen + übernehmen
tournament-finder config wizard                     # interaktiver Assistent durch alles
```

Eigenschaften der Schreibbefehle (`set`/`unset`/`generate-* --apply`):

- **Validierung vor dem Schreiben**: Die komplette Konfiguration wird gegen
  dieselben Regeln geprüft wie beim Laden (z.B. `web.token` Pflicht bei
  aktivem Web-Server, Zeitformate, Bereichswerte). Bei einem Fehler bleibt
  die Datei unverändert.
- **Sicherung**: Vor dem Überschreiben wird `config.yaml.bak` angelegt
  (abschaltbar mit `--no-backup`).
- **Unbekannte Schlüssel** in der Datei bleiben erhalten.
- **Hinweis zur Wirksamkeit**: `web.token`/`web.password` werden vom
  laufenden Daemon beim nächsten Login automatisch nachgeladen
  (Hot-Reload – kein Neustart nötig). Alle anderen Änderungen brauchen
  einen Daemon-Neustart; mit `--restart` passiert das direkt:
  `tournament-finder config set web.port 9090 --restart`.

### Daemon steuern per Terminal: `tournament-finder service` (Windows)

```bash
tournament-finder service status    # Task-Scheduler, laufende Prozesse, Web-Port
tournament-finder service start     # Daemon starten
tournament-finder service stop      # Daemon stoppen
tournament-finder service restart   # neu starten (nach Konfigurationsänderung)
```

### config.yaml im Detail

```yaml
# Standort für Radius-Suche (PLZ, Ort)
location:
  postal_code: "89134"
  name: "Arnegg/Blaustein"

# Suchradius in Kilometern
search_radius_km: 50

# Datumspanne für die Suche (relativ zum aktuellen Tag)
date_range:
  days_ahead: 90    # Wie viele Tage in die Zukunft suchen?
  days_behind: 7    # Wie viele Tage zurück (für Nachschau)?

# ntfy.sh Benachrichtigungen
ntfy:
  topic: "DEIN-GEHEIMES-TOPIC"
  priority: 3       # 1=min, 2=low, 3=normal, 4=high, 5=max
  tags: ["trophy", "badminton"]
  # Erinnerung an den Meldeschluss (Tage vorher)
  reminder_days_before: 5

# Scan-Intervall (in Tagen) – gilt nur für Einmal-Läufe,
# nicht für den Daemon (der wird vom Zeitplan gesteuert)
scan_interval_days: 7

# Pfad zum State-File (veraltet, wird von main() nicht mehr verwendet)
state_file: "state.json"

# State-Einträge älter als X Tage werden automatisch entfernt
state_prune_days: 180

# Persistentes Cache-File für Orts-Geocoding (Nominatim/OpenStreetMap)
geocode_cache_file: "geocache.json"

# SQLite-Datenbank: speichert alle gefundenen Turniere (Duplikat-Vermeidung)
database_file: "tournaments.db"

# Zeitplan für den Daemon-Modus (--daemon): Uhrzeiten im Format HH:MM.
# days_of_week optional einschränken, z.B. [0,1,2,3,4] = Mo–Fr;
# leer weglassen = täglich. Auch ["mon","fri"] wird akzeptiert.
schedule:
  times: ["09:00", "21:00"]
  # days_of_week: []

# Web-Zugriff auf die Datenbank (läuft im Daemon-Modus).
web:
  enabled: true
  host: "127.0.0.1"     # nur lokal binden; Exponierung über Tunnel
  port: 8080
  token: "HIER-EIN-SICHERES-ZUFALLSTOKEN-EINTRAGEN"
  password: ""           # Browser-Login-Passwort; leer = Token dient als Passwort

# Fehlerbenachrichtigungen per ntfy
notify_errors: true
error_notify_cooldown_minutes: 60   # max. 1 Fehler-Push pro Stunde

# Logdatei für den Dauerbetrieb (leer = nur Konsole)
log_file: "tournament-finder.log"
```

## Verwendung

### Einmaliger Lauf

```bash
uv run tournament-finder                  # normaler Lauf (respektiert Scan-Intervall)
uv run tournament-finder --force          # Scan-Intervall ignorieren
uv run tournament-finder --dry-run        # nur loggen, keine Pushes, kein DB-Write
uv run tournament-finder --verbose         # Debug-Logging
uv run tournament-finder --config pfad/zur/config.yaml
```

### Daemon (Hintergrundprozess, zeitgesteuert)

```bash
uv run tournament-finder --daemon
```

Der Daemon startet den Web-Server (falls `web.enabled: true`) und scannt
zu den in `schedule.times` konfigurierten Uhrzeiten. Fehler bei einem Scan
beenden den Daemon nicht; er wird per ntfy gemeldet (mit Cooldown) und
der nächste planmäßige Scan läuft wie gewohnt.

### Über das Internet zugreifen

Der Web-Server bindet standardmäßig nur `127.0.0.1` – das ist bewusst so.
Für Zugriff von unterwegs **kein Portforwarding** am Router einrichten,
sondern einen der folgenden Tunnel verwenden:

**Variante 1: Cloudflare Tunnel (quick tunnel, ohne Account)**

```bash
cloudflared tunnel --url http://127.0.0.1:8080
```

Cloudflare zeigt dann eine öffentliche URL der Form
`https://<zufällig>.trycloudflare.com` an. Zugriff mit Token, z.B.
`https://.../api/tournaments?token=DEIN-TOKEN` oder per Header
`Authorization: Bearer DEIN-TOKEN`. Hinweis: Der Quick-URL-Bereich ändert
sich bei jedem Neustart; für eine feste URL einen benannten Tunnel mit
Cloudflare-Account anlegen.

**Variante 2: Tailscale (empfohlen, privat)**

Rechner mit Tailscale versehen; dann ist der Web-Server von allen eigenen
Geräten über die Tailscale-IP erreichbar, ohne öffentlich exponiert zu
werden. Dies ist die sicherste Variante.

**Sicherheit:** Der Token in `config.yaml` ist der einzige Schutz vor
unbefugtem Zugriff. ihn nicht weitergeben und bei Verdacht rotieren
(einfach neuen Zufallswert eintragen und den Daemon neu starten).
`/health` ist bewusst ohne Token erreichbar (reiner Liveness-Check).

### Web-API

| Pfad | Auth | Beschreibung |
|------|------|-------------|
| `GET /` | Token | HTML-Dashboard (Turniere + letzte Scans, Auto-Refresh 60 s) |
| `GET /api/tournaments` | Token | JSON-Liste; Parameter: `q` (Suchtext), `upcoming=1`, `limit`, `offset` |
| `GET /api/runs` | Token | JSON der letzten Scans; Parameter: `limit` |
| `GET /health` | nein | Liveness-Check |

Authentifizierung per `Authorization: Bearer <token>`-Header oder
`?token=<token>`-Query-Parameter. Der Browser-Dashboard-Login (`/login`)
verwendet `web.password` (falls gesetzt, sonst `web.token`).

**Wichtig – Passwort-Änderungen:** `web.token` und `web.password` werden
vom laufenden Daemon bei jeder Login-Prüfung neu aus der `config.yaml`
geladen (Hot-Reload). Ein neues Passwort ist also **sofort** wirksam –
auch ohne Daemon-Neustart, z.B. nach `tournament-finder config set
web.password <neues-passwort>` oder nach einer erneuten Installation.

## Architektur

Das Tool besteht aus mehreren Modulen:

- **config.py**: Lädt und validiert die Konfiguration aus config.yaml
  (inkl. Zeitplan-Formate, Web-Token-Pflicht bei aktivem Web-Server)
- **configcli.py**: Terminal-Konfiguration (`tournament-finder config …`):
  show/get/set/unset/keys/wizard/generate-password/generate-token mit
  Typ-Umwandlung und Validierung vor dem Schreiben
- **service.py**: Daemon-Steuerung per Terminal (`tournament-finder
  service status/start/stop/restart`, Windows: Task-Scheduler +
  Prozesssteuerung)
- **fetcher.py**: Ruft Turnierdaten von dbv.turnier.de ab und parst sie.
  Die Suche nutzt den DoSearch-AJAX-Endpunkt mit serverseitigem
  PLZ/Distanzfilter (Parameter müssen exakt dem echten Formular
  entsprechen: `DateFilterType=0`, `SportID=2`).
- **geolocation.py**: Haversine-Distanzberechnung, PLZ-Tabelle für die
  Region um Blaustein, Nominatim-Fallback mit persistentem Disk-Cache
  und Throttling (max. 1 Anfrage/s gemäß Nutzungsrichtlinie)
- **filter.py**: Filtert Turniere nach Standort und Datum.
  Distanz-Quellen (in Priorität): vom Server gelieferte Distanzangabe
  im Standort-String (`... (5,8 km)`) → PLZ-zu-PLZ → Orts-Geocoding →
  fail-open (Turnier bleibt bei nicht auflösbarem Standort erhalten)
- **db.py**: SQLite-Datenbank (WAL-Modus, thread-sicher): Turniere
  (Duplikat-Vermeidung via `is_notified`/`mark_notified`), Lauf-Historie
  (`runs`) und Meta-Werte (`last_scan`, Fehler-Cooldown)
- **scheduler.py**: Berechnet aus `schedule.times`/`days_of_week` den
  nächsten Scan-Zeitpunkt (Daemon-Rhythmus)
- **webserver.py**: Eingebetteter HTTP-Server (stdlib `ThreadingHTTPServer`)
  mit Token-/Passwort-Auth für Dashboard und JSON-API; lädt
  web.token/web.password bei Dateiänderung hot neu (SecretWatcher)
- **state.py**: Älterer Zustands-Manager (JSON-Datei). bleibt als Modul
  erhalten, wird aber im Hauptablauf nicht mehr verwendet – die SQLite-DB
  ist die einzige Quelle der Wahrheit.
- **ntfy.py**: Sendet Benachrichtigungen über ntfy.sh (neue Turniere,
  Erinnerungen, Fehler)
- **__init__.py**: Hauptmodul das alle Module orchestriert (CLI:
  `--force`, `--dry-run`, `--daemon`, `--config`, `--verbose`)

## Entwicklung

### Tests ausführen

```bash
uv sync --group dev
uv run pytest
```

Die Testsuite läuft vollständig offline (kein Netzwerkzugriff).

### Probe-Skripte für die API-Erkennung

Die folgenden Skripte wurden während der Entwicklung verwendet um die API von dbv.turnier.de zu analysieren:

- `probe.py`: Basis-HTTP-Anfragen und Cookie-Wall-Umgehung
- `probe2.py`: Analyse der HTML-Struktur und JavaScript-Funktionen
- `probe3.py`: BeautifulSoup-basierte HTML-Parsing-Analyse
- `probe4.py`: Extraktion der AJAX-Endpunkte und URL-Muster
- `probe5.py`: Direkte POST-Anfragen an die DoSearch-API

Diese Skripte können für zukünftige Änderungen an der Turnier-Website hilfreich sein.

## Lizenz

MIT
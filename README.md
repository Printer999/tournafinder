# Tournament Finder

Ein Python-Tool zum Finden von Badminton-Turnieren in der Umgebung und Benachrichtigung via ntfy.sh.

## Funktionen

- **Standortbasierte Suche**: Findet Turniere innerhalb eines konfigurierbaren Radius (standardmäßig 50 km) um einen gegebenen Standort
- **Datumsfilterung**: Sucht Turniere in einem konfigurierbaren Zeitraum (standardmäßig 90 Tage in die Zukunft)
- **ntfy.sh Benachrichtigungen**: Sendet Push-Benachrichtigungen für neue Turniere und Erinnerungen an den Meldeschluss
- **State-Management**: Speichert bereits benachrichtigte Turniere um Duplikate zu vermeiden
- **Wöchentliche Scans**: Läuft standardmäßig nur einmal pro Woche um unnötige API-Aufrufe zu vermeiden

## Installation

1. Python 3.15+ installieren
2. Abhängigkeiten installieren:
   ```bash
   uv sync
   ```

## Konfiguration

Die Konfiguration erfolgt über die `config.yaml` im Projektverzeichnis:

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
  topic: "2YMYODIyGBWP1BNK"
  priority: 3       # 1=min, 2=low, 3=normal, 4=high, 5=max
  tags: ["trophy", "badminton"]
  # Erinnerung an den Meldeschluss (Tage vorher)
  reminder_days_before: 5

# Scan-Intervall (in Tagen)
scan_interval_days: 7

# Pfad zum State-File (speichert bereits benachrichtigte Turniere)
state_file: "state.json"
```

## Verwendung

### Manuelles Ausführen

```bash
uv run tournament-finder
```

### Als Cron-Job (wöchentlich)

Unter Linux/macOS (`crontab -e`):
```cron
0 9 * * 0 /pfad/zu/.venv/bin/python -m tournament_finder >> /var/log/tournament-finder.log 2>&1
```

Unter Windows (Aufgabenplanung):
- Erstelle eine neue Aufgabe die wöchentlich läuft
- Aktion: `uv run tournament-finder`

## Architektur

Das Tool besteht aus mehreren Modulen:

- **config.py**: Lädt und validiert die Konfiguration aus config.yaml
- **fetcher.py**: Ruft Turnierdaten von dbv.turnier.de ab und parst sie
- **geolocation.py**: Berechnet Distanzen zwischen PLZ-Koordinaten
- **filter.py**: Filtert Turniere nach Standort und Datum
- **state.py**: Verwaltet den Zustand (bereits benachrichtigte Turniere)
- **ntfy.py**: Sendet Benachrichtigungen über ntfy.sh
- **__init__.py**: Hauptmodul das alle Module orchestriert

## Entwicklung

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

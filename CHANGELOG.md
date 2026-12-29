# Changelog

Alle relevanten Änderungen dieses Projekts werden in dieser Datei dokumentiert.

Format orientiert sich an [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
die Versionshaltung an [Semantic Versioning](https://semver.org/lang/de/).

## [1.0.0] – 2026-12-29

Erste öffentliche V1-Version (Projekt umbenannt von „Tournament Finder" zu
„tournafinder").

### Hinzugefügt
- MIT-Lizenz
- Web-Dashboard mit Browser-Login (`web.password`) und Hot-Reload:
  `web.token`/`web.password` werden bei Dateiänderung live übernommen –
  ein neues Passwort gilt sofort, ohne Daemon-Neustart
- Terminal-Konfiguration `tournafinder config` (show/get/set/unset/keys/
  wizard/generate-password/generate-token) mit Validierung vor dem Schreiben
  und automatischem Backup
- Daemon-Steuerung `tournafinder service status/start/stop/restart` (Windows)
- Installationsskript stoppt einen alten Daemon vor dem Config-Write und
  startet nach der Installation neu
- `--version`-Flag

### Geändert
- Projekt, Python-Paket, CLI-Befehl und Task-Scheduler-Aufgabe einheitlich
  zu `tournafinder` umbenannt
- Standard-Logdatei: `tournafinder.log`

## [0.2.0] – Earlier Development

- SQLite-Datenbank mit Duplikat-Vermeidung, Lauf-Historie
- ntfy.sh-Benachrichtigungen (neue Turniere, Meldeschluss-Erinnerungen,
  Fehler-Alerts mit Cooldown)
- Web-API + Dashboard (Token-Auth)
- Daemon-Modus mit zeitgesteuerter Suche

[1.0.0]: https://github.com/Printer999/tournafinder/releases/tag/v1.0.0
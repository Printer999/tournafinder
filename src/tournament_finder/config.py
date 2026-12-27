"""Konfigurationslader fuer Tournament Finder."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)


@dataclass
class LocationConfig:
    postal_code: str = "89134"
    name: str = "Arnegg/Blaustein"


@dataclass
class NtfyConfig:
    topic: str = ""
    priority: int = 3
    tags: list[str] = field(default_factory=lambda: ["trophy", "badminton"])
    reminder_days_before: int = 5


@dataclass
class DateRangeConfig:
    days_ahead: int = 90
    days_behind: int = 7


@dataclass
class ScheduleConfig:
    """Zeitplan für den Daemon-Modus."""
    times: list[str] = field(default_factory=lambda: ["09:00", "21:00"])
    days_of_week: list = field(default_factory=list)  # leer = täglich


@dataclass
class WebConfig:
    """Einstellung des in den Daemon integrierten Webservers."""
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 8080
    token: str = ""
    password: str = ""   # Browser-Login-Passwort; leer = Token dient als Passwort


@dataclass
class AppConfig:
    location: LocationConfig = field(default_factory=LocationConfig)
    search_radius_km: int = 50
    date_range: DateRangeConfig = field(default_factory=DateRangeConfig)
    ntfy: NtfyConfig = field(default_factory=NtfyConfig)
    scan_interval_days: int = 7
    state_file: str = "state.json"
    state_prune_days: int = 180
    geocode_cache_file: str = "geocache.json"
    database_file: str = "tournaments.db"
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    web: WebConfig = field(default_factory=WebConfig)
    notify_errors: bool = True
    error_notify_cooldown_minutes: int = 60
    log_file: str = ""
    # Nur für die Installation relevant: true = Task-Scheduler nutzen,
    # false = Autostart-Ordner (kein Admin nötig). Wird vom
    # Installationsskript gesetzt/abgefragt.
    admin_mode: bool = True
    # Pfad der tatsächlich gelesenen Config-Datei (leer, wenn Defaults
    # verwendet wurden). Wird u.a. vom Web-Server für den Secret-Hot-Reload
    # benötigt.
    config_path: str = ""


def project_root() -> Path:
    """Projektverzeichnis ermitteln (für Pfade/Exe-Suche).

    Bei Editable-Installation (uv sync im Projekt) liegt die Package-Quelle
    unter <root>/src/tournament_finder – dann ist parents[2] das Root.
    Bei einer site-packages-Installation wird auf cwd zurückgefallen.
    """
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "pyproject.toml").exists():
        return candidate
    return Path.cwd()


def resolve_config_path(explicit: str | Path | None = None) -> Path:
    """Pfad zur zu verwendenden config.yaml ermitteln – ohne sie zu lesen.

    Reihenfolge wie bei load_config(): expliziter Pfad > Projekt-Root >
    cwd. Gibt auch dann einen Pfad zurück, wenn keine Datei existiert
    (dann würde eine neue Datei dort angelegt).
    """
    if explicit is not None:
        return Path(explicit)
    root_candidate = project_root() / "config.yaml"
    if root_candidate.exists():
        return root_candidate
    cwd_candidate = Path.cwd() / "config.yaml"
    if cwd_candidate.exists():
        return cwd_candidate
    # Nichts vorhanden: Projekt-Root bevorzugen, sonst cwd
    return root_candidate if (project_root() / "pyproject.toml").exists() else cwd_candidate


def _validate_config(config: AppConfig) -> None:
    """Validiere die Konfiguration und warne bei Problemen."""
    if config.search_radius_km <= 0:
        raise ValueError(f"search_radius_km muss > 0 sein, erhielt {config.search_radius_km}")

    if not (1 <= config.ntfy.priority <= 5):
        raise ValueError(
            f"ntfy.priority muss zwischen 1 und 5 sein, erhielt {config.ntfy.priority}"
        )

    if not re.match(r"^\d{4,5}$", config.location.postal_code):
        logger.warning(
            "PLZ-Format ungewoehnlich (%s). Die Distanzberechnung kann fehlschlagen.",
            config.location.postal_code,
        )

    if config.date_range.days_ahead < 0:
        raise ValueError("days_ahead muss >= 0 sein")

    if config.scan_interval_days < 1:
        raise ValueError("scan_interval_days muss >= 1 sein")

    if config.state_prune_days < 1:
        raise ValueError("state_prune_days muss >= 1 sein")

    # Zeitplan validieren (Format der Uhrzeiten)
    from .scheduler import parse_times, parse_days_of_week
    try:
        parsed_times = parse_times(config.schedule.times)
    except ValueError as e:
        raise ValueError(f"schedule.times: {e}") from e
    config.schedule.times = [f"{h:02d}:{m:02d}" for h, m in parsed_times]

    try:
        days = parse_days_of_week(config.schedule.days_of_week)
    except ValueError as e:
        raise ValueError(f"schedule.days_of_week: {e}") from e
    config.schedule.days_of_week = sorted(days)

    # Web-Konfiguration validieren
    if config.web.enabled:
        if not config.web.token:
            raise ValueError(
                "web.token ist erforderlich, wenn web.enabled=true "
                "(der Web-Server ist sonst ohne Schutz erreichbar)"
            )
        if not (1 <= config.web.port <= 65535):
            raise ValueError(f"web.port muss 1-65535 sein, erhielt {config.web.port}")

    if config.error_notify_cooldown_minutes < 0:
        raise ValueError("error_notify_cooldown_minutes muss >= 0 sein")


def build_config(data: dict | None) -> AppConfig:
    """AppConfig aus einem rohen YAML-Dict aufbauen und validieren.

    Wird vom Konfigurationslader (load_config) und von der Terminal-
    Konfiguration (configcli) verwendet, damit Änderungen vor dem
    Schreiben auf dieselben Regeln geprüft werden wie beim Laden.
    Unbekannte Schlüssel im Dict werden ignoriert (wie bei load_config).
    """
    data = data or {}

    loc = data.get("location", {})
    ntfy = data.get("ntfy", {})
    dr = data.get("date_range", {})
    sched = data.get("schedule", {})
    web = data.get("web", {})

    config = AppConfig(
        location=LocationConfig(
            postal_code=str(loc.get("postal_code", "89134")),
            name=str(loc.get("name", "Arnegg/Blaustein")),
        ),
        search_radius_km=int(data.get("search_radius_km", 50)),
        date_range=DateRangeConfig(
            days_ahead=int(dr.get("days_ahead", 90)),
            days_behind=int(dr.get("days_behind", 7)),
        ),
        ntfy=NtfyConfig(
            topic=str(ntfy.get("topic", "")),
            priority=int(ntfy.get("priority", 3)),
            tags=ntfy.get("tags", ["trophy", "badminton"]),
            reminder_days_before=int(ntfy.get("reminder_days_before", 5)),
        ),
        scan_interval_days=int(data.get("scan_interval_days", 7)),
        state_file=str(data.get("state_file", "state.json")),
        state_prune_days=int(data.get("state_prune_days", 180)),
        geocode_cache_file=str(data.get("geocode_cache_file", "geocache.json")),
        database_file=str(data.get("database_file", "tournaments.db")),
        schedule=ScheduleConfig(
            times=list(sched.get("times", ["09:00", "21:00"])),
            days_of_week=list(sched.get("days_of_week", [])),
        ),
        web=WebConfig(
            enabled=bool(web.get("enabled", False)),
            host=str(web.get("host", "127.0.0.1")),
            port=int(web.get("port", 8080)),
            token=str(web.get("token", "")),
            password=str(web.get("password", "")),
        ),
        notify_errors=bool(data.get("notify_errors", True)),
        error_notify_cooldown_minutes=int(
            data.get("error_notify_cooldown_minutes", 60)
        ),
        log_file=str(data.get("log_file", "")),
        admin_mode=bool(data.get("admin_mode", True)),
    )

    _validate_config(config)
    return config


def load_config(path: str | Path | None = None) -> AppConfig:
    """Lade Konfiguration aus config.yaml oder verwende Defaults."""
    resolved = resolve_config_path(path)

    if not resolved.exists():
        logger.info("Kein config.yaml gefunden, verwende Defaults")
        config = build_config({})
        config.config_path = str(resolved)
        return config

    # utf-8-sig: BOM (z.B. von PowerShell 5.1 Out-File) sicher entfernen
    with open(resolved, encoding="utf-8-sig") as f:
        data = yaml.safe_load(f) or {}

    config = build_config(data)
    config.config_path = str(resolved)
    return config

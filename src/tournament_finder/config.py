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


def load_config(path: str | Path | None = None) -> AppConfig:
    """Lade Konfiguration aus config.yaml oder verwende Defaults."""
    if path is None:
        # Suche config.yaml im Projektverzeichnis
        candidates = [
            Path(__file__).parent.parent.parent / "config.yaml",  # repo root
            Path.cwd() / "config.yaml",
        ]
        for candidate in candidates:
            if candidate.exists():
                path = candidate
                break

    if path is None or not Path(path).exists():
        logger.info("Kein config.yaml gefunden, verwende Defaults")
        return AppConfig()

    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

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
        ),
        notify_errors=bool(data.get("notify_errors", True)),
        error_notify_cooldown_minutes=int(
            data.get("error_notify_cooldown_minutes", 60)
        ),
        log_file=str(data.get("log_file", "")),
    )

    _validate_config(config)
    return config

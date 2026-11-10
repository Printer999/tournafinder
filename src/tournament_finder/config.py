"""Konfigurationslader für Tournament Finder."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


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
class AppConfig:
    location: LocationConfig = field(default_factory=LocationConfig)
    search_radius_km: int = 50
    date_range: DateRangeConfig = field(default_factory=DateRangeConfig)
    ntfy: NtfyConfig = field(default_factory=NtfyConfig)
    scan_interval_days: int = 7
    state_file: str = "state.json"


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
        return AppConfig()

    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    loc = data.get("location", {})
    ntfy = data.get("ntfy", {})
    dr = data.get("date_range", {})

    return AppConfig(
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
    )

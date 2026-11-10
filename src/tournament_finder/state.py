"""State-Management: Speichert bereits benachrichtigte Turniere und Erinnerungen."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class TournamentState:
    """Zustand eines einzelnen Turniers."""
    tournament_id: str
    notified: bool = False
    notified_date: str = ""  # ISO-Format YYYY-MM-DD
    reminder_sent: bool = False
    reminder_date: str = ""


@dataclass
class AppState:
    """Gesamtzustand des Tournament Finders."""
    last_scan: str = ""  # ISO-Format YYYY-MM-DD
    tournaments: dict[str, TournamentState] = field(default_factory=dict)

    def tournament_notified(self, tournament_id: str) -> bool:
        """Prüfe ob ein Turnier bereits benachrichtigt wurde."""
        return self.tournaments.get(tournament_id, TournamentState(
            tournament_id=tournament_id
        )).notified

    def set_tournament_notified(self, tournament_id: str, current_date: date) -> None:
        """Markiere ein Turnier als benachrichtigt."""
        if tournament_id not in self.tournaments:
            self.tournaments[tournament_id] = TournamentState(
                tournament_id=tournament_id
            )
        self.tournaments[tournament_id].notified = True
        self.tournaments[tournament_id].notified_date = current_date.isoformat()

    def reminder_sent(self, tournament_id: str) -> bool:
        """Prüfe ob eine Erinnerung für ein Turnier gesendet wurde."""
        return self.tournaments.get(tournament_id, TournamentState(
            tournament_id=tournament_id
        )).reminder_sent

    def set_reminder_sent(self, tournament_id: str, current_date: date) -> None:
        """Markiere Erinnerung als gesendet."""
        if tournament_id not in self.tournaments:
            self.tournaments[tournament_id] = TournamentState(
                tournament_id=tournament_id
            )
        self.tournaments[tournament_id].reminder_sent = True
        self.tournaments[tournament_id].reminder_date = current_date.isoformat()

    def save(self, path: str | Path) -> None:
        """Speichere den Zustand in eine JSON-Datei."""
        data = {
            "last_scan": self.last_scan,
            "tournaments": {
                tid: asdict(ts)
                for tid, ts in self.tournaments.items()
            },
        }
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        logger.info("State gespeichert: %d Turniere in %s", len(self.tournaments), path)

    @classmethod
    def load(cls, path: str | Path) -> AppState:
        """Lade den Zustand aus einer JSON-Datei."""
        state = cls()
        p = Path(path)
        if not p.exists():
            logger.info("Kein State-File gefunden, beginne mit leerem Zustand")
            return state

        try:
            with open(p, encoding='utf-8') as f:
                data = json.load(f)
            state.last_scan = data.get("last_scan", "")
            for tid, ts_data in data.get("tournaments", {}).items():
                state.tournaments[tid] = TournamentState(**ts_data)
            logger.info("State geladen: %d Turniere aus %s", len(state.tournaments), p)
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            logger.warning("State-File konnte nicht geladen werden (%s): %s", p, e)

        return state

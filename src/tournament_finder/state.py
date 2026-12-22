"""State-Management: Speichert bereits benachrichtigte Turniere und Erinnerungen."""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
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
        """Pruefe ob ein Turnier bereits benachrichtigt wurde."""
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
        """Pruefe ob eine Erinnerung fuer ein Turnier gesendet wurde."""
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

    def prune(self, today: date, max_age_days: int = 180) -> int:
        """Entferne sehr alte Einträge aus dem State.

        Ein Eintrag gilt als alt, wenn das spaetestere seiner Daten
        (notified_date / reminder_date)aelter als max_age_days Tage ist.
        So waechst state.json nicht unbegrenzt.

        Returns:
            Anzahl entfernter Einträge.
        """
        if max_age_days < 1:
            return 0

        cutoff = today - timedelta(days=max_age_days)
        stale_ids: list[str] = []

        for tid, ts in self.tournaments.items():
            latest: date | None = None
            for value in (ts.notified_date, ts.reminder_date):
                if not value:
                    continue
                try:
                    d = date.fromisoformat(value)
                except ValueError:
                    logger.warning(
                        "Ungueltiges Datum im State (%s=%r) fuer Turnier %s",
                        "notified_date" if value == ts.notified_date else "reminder_date",
                        value, tid,
                    )
                    continue
                latest = d if latest is None else max(latest, d)

            if latest is not None and latest < cutoff:
                stale_ids.append(tid)

        for tid in stale_ids:
            del self.tournaments[tid]

        if stale_ids:
            logger.info(
                "State-Pruning: %d alte Einträge (> %d Tage) entfernt",
                len(stale_ids), max_age_days,
            )
        return len(stale_ids)

    def save(self, path: str | Path) -> None:
        """Speichere den Zustand atomar in eine JSON-Datei.

        Schreiben erfolgt zuerst in eine temporae Datei und wird dann
        atomar umbenannt, um korrupte Dateien bei Abstuerzen zu vermeiden.
        """
        p = Path(path)
        tmp_path = str(p.with_suffix(".json.tmp"))
        data = {
            "last_scan": self.last_scan,
            "tournaments": {
                tid: asdict(ts)
                for tid, ts in self.tournaments.items()
            },
        }
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, str(p))
            logger.info("State gespeichert: %d Turniere in %s", len(self.tournaments), p)
        except Exception:
            # Cleanup temp file on failure
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise

    @classmethod
    def load(cls, path: str | Path) -> AppState:
        """Lade den Zustand aus einer JSON-Datei.

        Bei einem korrupten State-File wird ein Backup erstellt und eine
        leere AppState zurueckgegeben – die Historie geht dabei verloren,
        aber das Tool bleibt funktionsfaehig.
        """
        state = cls()
        p = Path(path)
        if not p.exists():
            logger.info("Kein State-File gefunden, beginne mit leerem Zustand")
            return state

        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            state.last_scan = data.get("last_scan", "")
            for tid, ts_data in data.get("tournaments", {}).items():
                state.tournaments[tid] = TournamentState(**ts_data)
            logger.info("State geladen: %d Turniere aus %s", len(state.tournaments), p)
        except (json.JSONDecodeError, KeyError, TypeError) as e:
            backup_path = f"{p}.bak"
            try:
                shutil.copy2(str(p), backup_path)
                logger.error(
                    "State-File korrupt (%s). Backup unter %s erstellt. "
                    "Beginne mit leerem Zustand.", p, backup_path
                )
            except OSError:
                logger.error("State-File korrupt (%s): %s", p, e)
            return state

        return state

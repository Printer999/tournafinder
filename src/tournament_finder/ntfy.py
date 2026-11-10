"""ntfy.sh Benachrichtigungen."""

from __future__ import annotations

import logging
from datetime import date

import requests

logger = logging.getLogger(__name__)


def send_notification(
    topic: str,
    title: str,
    message: str,
    priority: int = 3,
    tags: list[str] | None = None,
) -> bool:
    """Sende eine Benachrichtigung über ntfy.sh."""
    if not topic:
        logger.warning("Kein ntfy-Topic konfiguriert – keine Benachrichtigung gesendet.")
        return False

    if tags is None:
        tags = ["trophy", "badminton"]

    try:
        response = requests.post(
            f"https://ntfy.sh/{topic}",
            data=message.encode("utf-8"),
            headers={
                "Title": title,
                "Tags": ",".join(tags),
                "Priority": str(priority),
            },
            timeout=15,
        )
        response.raise_for_status()
        logger.info("Benachrichtigung gesendet: %s", title)
        return True
    except requests.RequestException as e:
        logger.error("Fehler beim Senden der Benachrichtigung: %s", e)
        return False


def notify_new_tournament(
    topic: str,
    tournament_name: str,
    location: str,
    start_date: date | None,
    url: str,
    priority: int = 3,
    reminder_days_before: int = 5,
) -> bool:
    """Sende Benachrichtigung für ein neues Turnier."""
    title = f"Neues Turnier: {tournament_name}"

    date_str = start_date.strftime("%d.%m.%Y") if start_date else "unbekannt"

    message = (
        f"🏸 Neues Turnier gefunden!\n\n"
        f"**{tournament_name}**\n"
        f"📍 {location}\n"
        f"📅 {date_str}\n"
        f"🔗 {url}"
    )

    return send_notification(
        topic=topic,
        title=title,
        message=message,
        priority=priority,
        tags=["trophy", "badminton"],
    )


def notify_reminder(
    topic: str,
    tournament_name: str,
    location: str,
    deadline: date | None,
    url: str,
    days_left: int,
    priority: int = 4,
) -> bool:
    """Sende Erinnerung an den Meldeschluss."""
    title = f"⏰ Erinnerung: {tournament_name}"

    deadline_str = deadline.strftime("%d.%m.%Y") if deadline else "unbekannt"

    message = (
        f"⏰ **Meldeschluss in {days_left} Tagen!**\n\n"
        f"**{tournament_name}**\n"
        f"📍 {location}\n"
        f"📅 Meldeschluss: {deadline_str}\n"
        f"🔗 {url}"
    )

    return send_notification(
        topic=topic,
        title=title,
        message=message,
        priority=priority,
        tags=["alarm_clock", "badminton"],
    )

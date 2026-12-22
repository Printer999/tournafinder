"""ntfy.sh Benachrichtigungen."""

from __future__ import annotations

import logging
import time
from datetime import date

import requests

logger = logging.getLogger(__name__)


def _request_with_retry(
    method: str,
    url: str,
    max_retries: int = 3,
    **kwargs,
) -> requests.Response:
    """Sende eine HTTP-Anfrage mit exponentiellem Backoff."""
    for attempt in range(max_retries):
        try:
            response = requests.request(method, url, timeout=15, **kwargs)
            # 429 (Too Many Requests) und 5xx sind retry-bar
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == max_retries - 1:
                    return response
                wait = 2 ** attempt
                logger.warning(
                    "ntfy HTTP %d – Retry %d/%d nach %.1fs",
                    response.status_code, attempt + 1, max_retries, wait,
                )
                time.sleep(wait)
                continue
            return response
        except requests.RequestException as e:
            if attempt == max_retries - 1:
                raise
            wait = 2 ** attempt
            logger.warning(
                "ntfy Netzwerkfehler – Retry %d/%d nach %.1fs: %s",
                attempt + 1, max_retries, wait, e,
            )
            time.sleep(wait)


def send_notification(
    topic: str,
    title: str,
    message: str,
    priority: int = 3,
    tags: list[str] | None = None,
) -> bool:
    """Sende eine Benachrichtigung ueber ntfy.sh."""
    if not topic:
        logger.warning("Kein ntfy-Topic konfiguriert – keine Benachrichtigung gesendet.")
        return False

    if tags is None:
        tags = ["trophy", "badminton"]

    try:
        response = _request_with_retry(
            'POST',
            f"https://ntfy.sh/{topic}",
            data=message.encode("utf-8"),
            headers={
                "Title": title,
                "Tags": ",".join(tags),
                "Priority": str(priority),
            },
        )
        response.raise_for_status()
        logger.info("Benachrichtigung gesendet: %s", title)
        return True
    except requests.RequestException as e:
        logger.error("Fehler beim Senden der Benachrichtigung: %s", e)
        return False


def notify_error(
    topic: str,
    error_message: str,
    context: str = "",
    priority: int = 5,
) -> bool:
    """Sende Fehler-Benachrichtigung ueber ntfy.sh."""
    title = "\u26a0\ufe0f Tournament-Finder Fehler"

    # Nachricht auf vernünftige Länge begrenzen
    message_text = error_message.strip()
    if len(message_text) > 1500:
        message_text = message_text[:1500] + " … [gekürzt]"

    message = (
        f"\u26a0\ufe0f **Der Tournament-Finder ist auf einen Fehler gestoßen.**\n\n"
        f"```\n{message_text}\n```"
    )
    if context:
        message += f"\n\nKontext: {context}"

    return send_notification(
        topic=topic,
        title=title,
        message=message,
        priority=priority,
        tags=["warning", "rotating_light"],
    )


def notify_new_tournament(
    topic: str,
    tournament_name: str,
    location: str,
    start_date: date | None,
    url: str,
    priority: int = 3,
    reminder_days_before: int = 5,
) -> bool:
    """Sende Benachrichtigung fuer ein neues Turnier."""
    title = f"Neues Turnier: {tournament_name}"

    date_str = start_date.strftime("%d.%m.%Y") if start_date else "unbekannt"

    message = (
        f"\U0001f3d8\ufe0f Neues Turnier gefunden!\n\n"
        f"**{tournament_name}**\n"
        f"\U0001f4cd {location}\n"
        f"\U0001f4c5 {date_str}\n"
        f"\U0001f517 {url}"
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
    title = f"\u23f0\ufe0f Erinnerung: {tournament_name}"

    deadline_str = deadline.strftime("%d.%m.%Y") if deadline else "unbekannt"

    message = (
        f"\u23f0\ufe0f **Meldeschluss in {days_left} Tagen!**\n\n"
        f"**{tournament_name}**\n"
        f"\U0001f4cd {location}\n"
        f"\U0001f4c5 Meldeschluss: {deadline_str}\n"
        f"\U0001f517 {url}"
    )

    return send_notification(
        topic=topic,
        title=title,
        message=message,
        priority=priority,
        tags=["alarm_clock", "badminton"],
    )

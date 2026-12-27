"""Ausgiebige Konfiguration des Tournament Finders per Terminal.

Verfügbare Befehle (Gruppe ``tournament-finder config``):

- ``show [--secrets]``      Alle Einstellungen als Tabelle anzeigen
                            (Geheimnisse geschwärzt, außer mit --secrets)
- ``keys``                  Verfügbare Schlüssel mit Typ und Beschreibung
- ``get <key>``             Einzelnen Wert als JSON ausgeben (skriptfreundlich)
- ``set <key> <wert>``      Wert schreiben; wird vor dem Schreiben validiert.
                            Optionen: --restart (Daemon neu starten),
                            --config PFAD, --no-backup
- ``unset <key>``           Wert entfernen (Default wird wieder wirksam)
- ``generate-password``      Sicheres Browser-Login-Passwort erzeugen
                            (--apply schreibt es direkt in die config.yaml)
- ``generate-token``         Sicheres API-Token erzeugen (--apply wie oben)
- ``wizard``                 Interaktiver Assistent durch alle Einstellungen

Alle Schreiboperationen prüfen die komplette Konfiguration vor dem
Überschreiben (typos, Bereichsregeln, Zeitformate …). Bei einem
Validierungsfehler wird die Datei NICHT angefasst. Gesicherte Werte
(web.token, web.password) werden vom laufenden Daemon beim nächsten
Login-Check automatisch übernommen (Hot-Reload) – andere Änderungen
erfordern einen Daemon-Neustart (``tournament-finder service restart``).
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import secrets as _secrets
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from .config import AppConfig, build_config, resolve_config_path

# ---------------------------------------------------------------------------
# Schlüssel-Register: zentrale Quelle für Typ, Beschreibung und Gruppierung
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KeySpec:
    """Beschreibung eines konfigurierbaren Schlüssels (dotted path)."""
    name: str            # z.B. "web.password"
    type: str            # "str" | "int" | "bool" | "strlist" | "daylist"
    description: str
    secret: bool = False


# Reihenfolge = Anzeigereihenfolge in show/wizard
KEYS: list[KeySpec] = [
    KeySpec("location.postal_code", "str", "PLZ des Wohnorts (Basis der Radius-Suche)"),
    KeySpec("location.name", "str", "Anzeigename des Standorts"),
    KeySpec("search_radius_km", "int", "Suchradius in Kilometern"),
    KeySpec("date_range.days_ahead", "int", "Tage in die Zukunft, nach Turnieren suchen"),
    KeySpec("date_range.days_behind", "int", "Tage in die Vergangenheit einbeziehen (Nachschau)"),
    KeySpec("ntfy.topic", "str", "ntfy.sh-Topic für Benachrichtigungen (leer = Benachrichtigungen aus)", secret=True),
    KeySpec("ntfy.priority", "int", "ntfy-Priorität (1=min … 5=max)"),
    KeySpec("ntfy.tags", "strlist", "ntfy-Tags (Komma-getrennt, z.B. trophy,badminton)"),
    KeySpec("ntfy.reminder_days_before", "int", "Tage vor dem Meldeschluss: Erinnerung senden"),
    KeySpec("scan_interval_days", "int", "Scan-Intervall in Tagen (nur Einmal-Läufe; der Daemon nutzt schedule.times)"),
    KeySpec("state_file", "str", "Pfad zur State-JSON-Datei (veraltet, wird nicht mehr benutzt)"),
    KeySpec("state_prune_days", "int", "State-Einträge älter als X Tage verwerfen"),
    KeySpec("geocode_cache_file", "str", "Pfad zum persistenten Geocoding-Cache"),
    KeySpec("database_file", "str", "Pfad zur SQLite-Datenbank"),
    KeySpec("schedule.times", "strlist", "Scan-Uhrzeiten HH:MM (Komma-getrennt, z.B. 09:00,21:00)"),
    KeySpec("schedule.days_of_week", "daylist", "Wochentage beschränken (0-6 oder mon..sun; leer = täglich)"),
    KeySpec("web.enabled", "bool", "Web-Server im Daemon-Modus aktivieren"),
    KeySpec("web.host", "str", "Bind-Adresse des Web-Servers (127.0.0.1 = nur lokal)"),
    KeySpec("web.port", "int", "Port des Web-Servers"),
    KeySpec("web.token", "str", "API-Token (Authorization: Bearer / ?token=)", secret=True),
    KeySpec("web.password", "str", "Browser-Login-Passwort (leer = Token dient als Passwort)", secret=True),
    KeySpec("notify_errors", "bool", "Fehler per ntfy Benachrichtigen"),
    KeySpec("error_notify_cooldown_minutes", "int", "Cooldown für Fehler-Benachrichtigungen (Minuten)"),
    KeySpec("log_file", "str", "Logdatei für den Dauerbetrieb (leer = nur Konsole)"),
    KeySpec("admin_mode", "bool", "Task-Scheduler statt Autostart-Ordner (nur Installations-Info)"),
]

_KEYS_BY_NAME: dict[str, KeySpec] = {k.name: k for k in KEYS}


# ---------------------------------------------------------------------------
# Wert-Umwandlung (CLI-String -> typisierter YAML-Wert)
# ---------------------------------------------------------------------------

_TRUE_WORDS = {"1", "true", "yes", "ja", "j", "on", "wahr"}
_FALSE_WORDS = {"0", "false", "no", "nein", "n", "off", "falsch"}


def parse_bool(text: str) -> bool:
    """CLI-String zu bool; akzeptiert true/false, 1/0, ja/nein, on/off."""
    low = text.strip().lower()
    if low in _TRUE_WORDS:
        return True
    if low in _FALSE_WORDS:
        return False
    raise ValueError(
        f"Ungültiger Bool-Wert '{text}' – erwartet: true/false, 1/0, ja/nein oder on/off"
    )


def parse_int(text: str) -> int:
    try:
        return int(text.strip())
    except ValueError:
        raise ValueError(f"Ungültige Ganzzahl: '{text}'") from None


def parse_strlist(text: str) -> list[str]:
    """Komma-getrennte Liste (oder JSON-Liste) zu list[str]."""
    stripped = text.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        try:
            value = json.loads(stripped)
        except json.JSONDecodeError:
            raise ValueError(f"Ungültige JSON-Liste: '{text}'") from None
        if isinstance(value, list):
            return [str(item) for item in value]
        raise ValueError(f"Erwartet eine Liste, erhielt: {type(value).__name__}")
    return [part.strip() for part in stripped.split(",") if part.strip()]


def parse_daylist(text: str) -> list:
    """Wochentagsliste: Zahlen (0-6) werden zu ints, Namen bleiben Strings.

    Die eigentliche Gültigkeit prüft später die Konfigurations-Validierung
    (parse_days_of_week); hier nur die grobe Umwandlung.
    """
    result: list = []
    for part in parse_strlist(text):
        low = part.lower()
        if low.isdigit():
            result.append(int(low))
        else:
            result.append(low)
    return result


def convert_value(spec: KeySpec, text: str) -> object:
    """CLI-Eingabe gemäß Typ des Schlüssels umwandeln (mit Fehlermeldung)."""
    try:
        if spec.type == "bool":
            return parse_bool(text)
        if spec.type == "int":
            return parse_int(text)
        if spec.type == "strlist":
            return parse_strlist(text)
        if spec.type == "daylist":
            return parse_daylist(text)
        return text  # "str" – including empty string
    except ValueError as e:
        raise SystemExit(f"Fehler: {e}") from None


# ---------------------------------------------------------------------------
# Roh-YAML-Zugriffe (erhält unbekannte Schlüssel der Datei)
# ---------------------------------------------------------------------------


def load_raw(path: Path) -> dict:
    """config.yaml als Dict laden (leeres Dict, wenn Datei fehlt/leer)."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig") as f:
        data = yaml.safe_load(f)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise SystemExit(
            f"Fehler: {path} enthält kein YAML-Mapping (Top-Level ist "
            f"{type(data).__name__}). Bitte Datei korrigieren."
        )
    return data


def set_dotted(data: dict, key: str, value: object) -> None:
    """Verschachtelten Wert per dotted path setzen (fehlende Ebenen anlegen)."""
    parts = key.split(".")
    node = data
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value


def unset_dotted(data: dict, key: str) -> bool:
    """Wert per dotted path entfernen; leere Eltern-Sektionen mit aufräumen."""
    parts = key.split(".")
    trail: list[tuple[dict, str]] = []
    node = data
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            return False
        trail.append((node, part))
        node = child
    if parts[-1] not in node:
        return False
    del node[parts[-1]]
    # Leere Eltern-Sektionen von innen nach außen entfernen
    for parent, name in reversed(trail):
        if not parent[name]:
            del parent[name]
        else:
            break
    return True


def dump_yaml(data: dict) -> str:
    """Dict als wohlgeformtes YAML mit Header serialisieren."""
    header = (
        "# Tournament Finder Konfiguration\n"
        f"# Zuletzt bearbeitet mit 'tournament-finder config' am "
        f"{datetime.now().strftime('%d.%m.%Y %H:%M')}\n"
        "# Vollständige Beschreibung aller Optionen: config.example.yaml / README.md\n"
        "\n"
    )
    body = yaml.dump(
        data,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=100,
    )
    return header + body


def write_config_file(path: Path, data: dict, backup: bool = True) -> None:
    """Validieren und atomar schreiben.

    Die Konfiguration wird vor dem Schreiben vollständig validiert; bei
    einem Validierungsfehler wirft build_config einen ValueError und die
    Datei bleibt unverändert. Optional wird eine Sicherung .bak angelegt.
    """
    # 1) Validierung (wirft ValueError bei Regelverletzung)
    build_config(dict(data))

    # 2) Optionale Sicher der vorhandenen Datei
    if backup and path.exists():
        try:
            Path(str(path) + ".bak").write_bytes(path.read_bytes())
        except OSError as e:
            print(f"Warnung: Konnte Sicherung {path}.bak nicht schreiben: {e}",
                  file=sys.stderr)

    # 3) Atomar schreiben (tmp + replace), UTF-8 ohne BOM
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(dump_yaml(data), encoding="utf-8")
    os.replace(tmp, path)


def effective_value(config: AppConfig, key: str):
    """Effektiven Wert eines registrierten Schlüssels aus AppConfig lesen."""
    node: object = config
    for part in key.split("."):
        node = getattr(node, part)
    return node


# ---------------------------------------------------------------------------
# Zwischenablage (Windows)
# ---------------------------------------------------------------------------


def copy_to_clipboard(text: str) -> bool:
    """Text in die Windows-Zwischenablage kopieren; True bei Erfolg."""
    if os.name != "nt":
        return False
    try:
        escaped = text.replace("'", "''")  # PowerShell-Escaping
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command",
             f"Set-Clipboard -Value '{escaped}'"],
            check=True, capture_output=True, timeout=10,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------------------
# Hinweis-Logik: Wirkt die Änderung sofort oder erst nach Neustart?
# ---------------------------------------------------------------------------

_HOT_RELOAD_KEYS = {"web.token", "web.password"}


def _restart_hint(keys_changed: list[str]) -> str:
    hot = [k for k in keys_changed if k in _HOT_RELOAD_KEYS]
    cold = [k for k in keys_changed if k not in _HOT_RELOAD_KEYS]
    lines = []
    if hot:
        lines.append(
            "Hinweis: web.token/web.password übernimmt ein laufender Daemon "
            "beim nächsten Login automatisch (kein Neustart nötig)."
        )
    if cold:
        lines.append(
            "Hinweis: Änderung wird erst nach Daemon-Neustart wirksam:\n"
            "  tournament-finder service restart"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Teilbefehle
# ---------------------------------------------------------------------------


def _resolve(args) -> Path:
    return resolve_config_path(getattr(args, "config", None))


def cmd_show(args) -> int:
    path = _resolve(args)
    raw = load_raw(path)
    try:
        config = build_config(raw)
        validation_error = None
    except ValueError as e:
        config = None
        validation_error = str(e)

    print(f"Konfigurationsdatei: {path}"
          f"{'' if path.exists() else ' (existiert noch nicht – Defaults)'}")
    if validation_error:
        print(f"WARNUNG: Konfiguration ist ungültig: {validation_error}",
              file=sys.stderr)

    name_width = max(len(k.name) for k in KEYS)
    value_width = 0
    rows: list[tuple[str, str, str]] = []
    for spec in KEYS:
        if config is not None:
            value = effective_value(config, spec.name)
        else:
            value = _lookup_raw(raw, spec.name)
        text = _format_value(value, spec, show_secrets=args.secrets)
        value_width = max(value_width, min(len(text), 48))
        rows.append((spec.name, text, spec.description))

    print()
    print(f"  {'Schlüssel':<{name_width}}  {'Wert':<{value_width}}  Beschreibung")
    print(f"  {'-' * name_width}--{'-' * value_width}--{'-' * 40}")
    for name, text, description in rows:
        shown = text if len(text) <= 48 else text[:45] + "…"
        print(f"  {name:<{name_width}}  {shown:<{value_width}}  {description}")

    print()
    print("Geheime Werte werden nur mit --secrets im Klartext angezeigt.")
    print("Ändern einzelner Werte: tournament-finder config set <schlüssel> <wert>")
    return 0


def _lookup_raw(data: dict, key: str):
    """Wert per dotted path aus rohem Dict holen; None wenn nicht gesetzt."""
    node = data
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _format_value(value, spec: KeySpec, show_secrets: bool) -> str:
    if spec.secret and value not in (None, ""):
        if not show_secrets:
            return "••••••••"
        return str(value)
    if value is None:
        return "(nicht gesetzt)"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False)
    text = str(value)
    return text if text else "(leer)"


def cmd_keys(args) -> int:
    width = max(len(k.name) for k in KEYS)
    print(f"  {'Schlüssel':<{width}}  {'Typ':<8} Beschreibung")
    print(f"  {'-' * width}--{'-' * 8}--{'-' * 40}")
    for spec in KEYS:
        secret = " (geheim)" if spec.secret else ""
        print(f"  {spec.name:<{width}}  {spec.type:<8} {spec.description}{secret}")
    print()
    print("Werte setzen:  tournament-finder config set <schlüssel> <wert>")
    print("Werte löschen: tournament-finder config unset <schlüssel>")
    return 0


def cmd_get(args) -> int:
    spec = _require_key(args.key)
    path = _resolve(args)
    raw = load_raw(path)
    try:
        config = build_config(raw)
    except ValueError as e:
        print(f"Fehler: Konfiguration ist ungültig: {e}", file=sys.stderr)
        return 1
    value = effective_value(config, spec.name)
    # JSON für Skripte; Secrets werden hier bewusst im Klartext ausgegeben
    # (der Aufrufer ist der eigene Rechner/Benutzer).
    print(json.dumps(value, ensure_ascii=False))
    return 0


def cmd_set(args) -> int:
    spec = _require_key(args.key)
    text = " ".join(args.value)
    value = convert_value(spec, text)

    path = _resolve(args)
    raw = load_raw(path)
    set_dotted(raw, spec.name, value)

    try:
        write_config_file(path, raw, backup=not args.no_backup)
    except ValueError as e:
        print(f"Fehler: Änderung abgelehnt – {e}", file=sys.stderr)
        print("Die Konfigurationsdatei wurde nicht verändert.", file=sys.stderr)
        return 1

    print(f"Gesetzt: {spec.name} = {_format_value(value, spec, show_secrets=True)}")
    print(f"Datei:   {path}")
    if args.restart:
        from .service import restart_daemon
        ok, message = restart_daemon()
        print(message)
        return 0 if ok else 1
    print(_restart_hint([spec.name]))
    return 0


def cmd_unset(args) -> int:
    spec = _require_key(args.key)
    path = _resolve(args)
    raw = load_raw(path)
    if not unset_dotted(raw, spec.name):
        print(f"Hinweis: {spec.name} ist in {path} nicht gesetzt "
              f"(Default wird verwendet).")
        return 0

    try:
        write_config_file(path, raw, backup=not args.no_backup)
    except ValueError as e:
        print(f"Fehler: Entfernen abgelehnt – resultierende Konfiguration ist "
              f"ungültig: {e}", file=sys.stderr)
        return 1

    print(f"Entfernt: {spec.name} (Default wirkt jetzt)")
    if args.restart:
        from .service import restart_daemon
        ok, message = restart_daemon()
        print(message)
        return 0 if ok else 1
    print(_restart_hint([spec.name]))
    return 0


def cmd_generate_secret(args, which: str) -> int:
    """Gemeinsame Implementierung für generate-password/generate-token."""
    key_name = "web.password" if which == "password" else "web.token"
    spec = _KEYS_BY_NAME[key_name]

    if args.length < 8 or args.length > 256:
        print("Fehler: --length muss zwischen 8 und 256 (Bytes Entropie) liegen.",
              file=sys.stderr)
        return 1

    secret = _secrets.token_urlsafe(args.length)
    label = "Login-Passwort" if which == "password" else "API-Token"

    copied = copy_to_clipboard(secret)
    if copied:
        print(f"{label} generiert und in die Zwischenablage kopiert.")
    else:
        print("Zwischenablage nicht verfügbar – Wert bitte selbst sichern!")
    print(f"{label}: {secret}")

    if args.apply:
        path = _resolve(args)
        raw = load_raw(path)
        set_dotted(raw, key_name, secret)
        try:
            write_config_file(path, raw, backup=not getattr(args, "no_backup", True))
        except ValueError as e:
            print(f"Fehler: {e}", file=sys.stderr)
            return 1
        print(f"In Konfiguration übernommen: {path}")
        # Freundlicher Hinweis, wenn web noch deaktiviert ist
        if which == "password" and not bool((raw.get("web") or {}).get("enabled", False)):
            print("Hinweis: web.enabled ist false – der Web-Server startet nicht.")
            print("  Aktivieren mit: tournament-finder config set web.enabled true")
        print(_restart_hint([key_name]))
    else:
        print(f"Noch nicht in der Konfiguration. Übernehmen mit:\n"
              f"  tournament-finder config generate-{which} --apply")
    return 0


def cmd_wizard(args) -> int:
    """Interaktiver Assistent: alle Einstellungen durchgehen."""
    path = _resolve(args)
    raw = load_raw(path)
    try:
        config = build_config(raw)
    except ValueError as e:
        print(f"WARNUNG: Vorhandene Konfiguration ist ungültig: {e}", file=sys.stderr)
        config = None

    print("=== Tournament Finder – Konfigurations-Assistent ===")
    print(f"Datei: {path}")
    print("Jeweils Enter = aktuellen Wert behalten. Eingabe mit 'g' generiert")
    print("bei geheimen Werten ein sicheres Zufallszeichen.")
    print()

    changed: list[str] = []
    for spec in KEYS:
        current = effective_value(config, spec.name) if config else _lookup_raw(raw, spec.name)
        current_text = _format_value(current, spec, show_secrets=False)
        hint = ""
        if spec.secret:
            hint = "  (leer = behalten, g = generieren)"
        try:
            answer = input(f"{spec.name} [{current_text}] – {spec.description}{hint}: ").strip()
        except EOFError:
            print("\nAbgebrochen (Eingabe beendet).")
            return 1

        if answer == "":
            continue
        if spec.secret and answer.lower() in ("g", "generate", "zufällig", "zufaellig"):
            answer = _secrets.token_urlsafe(24)
            print(f"  -> generiert: {answer}")

        try:
            value = convert_value(spec, answer)
        except SystemExit as e:
            print(f"  {e} – Wert wird nicht geändert.")
            continue

        set_dotted(raw, spec.name, value)
        changed.append(spec.name)

    if not changed:
        print()
        print("Keine Änderungen.")
        return 0

    print()
    print(f"Geänderte Schlüssel: {', '.join(changed)}")
    try:
        confirm = input("Änderungen speichern? [J/n]: ").strip().lower()
    except EOFError:
        confirm = "n"
    if confirm not in ("", "j", "ja", "y", "yes"):
        print("Verworfen – die Datei wurde nicht verändert.")
        return 0

    try:
        write_config_file(path, raw)
    except ValueError as e:
        print(f"Fehler: Konfiguration ist ungültig – {e}", file=sys.stderr)
        print("Die Datei wurde nicht verändert. Einzelne Werte mit "
              "'config set' korrigieren.", file=sys.stderr)
        return 1

    print(f"Gespeichert: {path}")
    print(_restart_hint(changed))
    return 0


def _require_key(name: str) -> KeySpec:
    """Schlüssel aus der Registry holen; unbekannte Namen mit Vorschlag ablehnen."""
    spec = _KEYS_BY_NAME.get(name)
    if spec is not None:
        return spec
    suggestions = difflib.get_close_matches(name, list(_KEYS_BY_NAME), n=3)
    message = f"Unbekannter Konfigurationsschlüssel: '{name}'"
    if suggestions:
        message += f" – meinten Sie: {', '.join(suggestions)}?"
    else:
        message += " – verfügbare Schlüssel: tournament-finder config keys"
    raise SystemExit(f"Fehler: {message}")


# ---------------------------------------------------------------------------
# Einstiegspunkt der Befehlsgruppe
# ---------------------------------------------------------------------------


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config", type=Path, default=None,
        help="Pfad zur config.yaml (Standard: Projektverzeichnis oder cwd)",
    )


def run_config_command(argv: list[str]) -> int:
    """CLI-Gruppe 'tournament-finder config …' ausführen; Exit-Code liefern."""
    parser = argparse.ArgumentParser(
        prog="tournament-finder config",
        description=(
            "Konfiguration des Tournament Finders per Terminal verwalten."
        ),
        epilog=(
            "Beispiele:\n"
            "  tournament-finder config show --secrets\n"
            "  tournament-finder config set web.password <neues-passwort> --restart\n"
            "  tournament-finder config generate-password --apply\n"
            "  tournament-finder config wizard\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="BEFEHL")

    p_show = sub.add_parser("show", help="Alle Einstellungen anzeigen")
    p_show.add_argument("--secrets", action="store_true",
                        help="Geheime Werte im Klartext anzeigen")
    _add_common(p_show)
    p_show.set_defaults(func=cmd_show)

    p_keys = sub.add_parser("keys", help="Verfügbare Schlüssel auflisten")
    p_keys.set_defaults(func=cmd_keys)

    p_get = sub.add_parser("get", help="Einzelnen Wert ausgeben (JSON)")
    p_get.add_argument("key", help="Schlüssel, z.B. web.port")
    _add_common(p_get)
    p_get.set_defaults(func=cmd_get)

    p_set = sub.add_parser("set", help="Wert setzen (validiert vor dem Schreiben)")
    p_set.add_argument("key", help="Schlüssel, z.B. search_radius_km")
    p_set.add_argument("value", nargs="+", help="Neuer Wert (bei Leerzeichen quoten)")
    p_set.add_argument("--restart", action="store_true",
                       help="Daemon danach neu starten (Windows)")
    p_set.add_argument("--no-backup", action="store_true",
                       help="Keine .bak-Sicherung der alten Datei anlegen")
    _add_common(p_set)
    p_set.set_defaults(func=cmd_set)

    p_unset = sub.add_parser("unset", help="Wert entfernen (Default wirkt)")
    p_unset.add_argument("key", help="Schlüssel, z.B. web.password")
    p_unset.add_argument("--restart", action="store_true",
                         help="Daemon danach neu starten (Windows)")
    p_unset.add_argument("--no-backup", action="store_true")
    _add_common(p_unset)
    p_unset.set_defaults(func=cmd_unset)

    for which in ("password", "token"):
        p_gen = sub.add_parser(
            f"generate-{which}",
            help=f"Sicheres {'Browser-Login-Passwort' if which == 'password' else 'API-Token'} erzeugen",
        )
        p_gen.add_argument("--length", type=int, default=24,
                           help="Bytes Entropie (8-256; Standard 24 → 32 Zeichen)")
        p_gen.add_argument("--apply", action="store_true",
                           help="Wert direkt in die config.yaml schreiben")
        p_gen.add_argument("--no-backup", action="store_true")
        _add_common(p_gen)
        p_gen.set_defaults(func=lambda a, w=which: cmd_generate_secret(a, w))

    p_wiz = sub.add_parser("wizard", help="Interaktiver Konfigurations-Assistent")
    _add_common(p_wiz)
    p_wiz.set_defaults(func=cmd_wizard)

    args = parser.parse_args(argv)
    return int(args.func(args))
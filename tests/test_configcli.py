"""Tests fuer die Terminal-Konfiguration (tournament-finder config …)."""

from __future__ import annotations

import json

import pytest
import yaml

from tournament_finder import configcli
from tournament_finder.config import AppConfig


@pytest.fixture()
def cfg_path(tmp_path, monkeypatch):
    """Isolierter Config-Pfad; cwd umleiten, damit resolve_config_path ihn findet."""
    p = tmp_path / "config.yaml"
    monkeypatch.chdir(tmp_path)
    return p


class TestValueParsing:
    @pytest.mark.parametrize("text", ["true", "True", "1", "ja", "J", "yes", "on"])
    def test_parse_bool_wahr(self, text):
        assert configcli.parse_bool(text) is True

    @pytest.mark.parametrize("text", ["false", "0", "nein", "N", "no", "off"])
    def test_parse_bool_falsch(self, text):
        assert configcli.parse_bool(text) is False

    def test_parse_bool_ungueltig(self):
        with pytest.raises(ValueError):
            configcli.parse_bool("vielleicht")

    def test_parse_int(self):
        assert configcli.parse_int("42") == 42
        assert configcli.parse_int(" -7 ") == -7

    def test_parse_int_ungueltig(self):
        with pytest.raises(ValueError):
            configcli.parse_int("abc")

    def test_parse_strlist_komma(self):
        assert configcli.parse_strlist("a, b ,c") == ["a", "b", "c"]

    def test_parse_strlist_leer(self):
        assert configcli.parse_strlist("") == []
        assert configcli.parse_strlist("  ") == []

    def test_parse_strlist_json(self):
        assert configcli.parse_strlist('["x", "y"]') == ["x", "y"]

    def test_parse_daylist_mischt(self):
        result = configcli.parse_daylist("0, mon, fri")
        assert result == [0, "mon", "fri"]


class TestDottedAccess:
    def test_set_unset_roundtrip(self):
        data: dict = {}
        configcli.set_dotted(data, "web.password", "geheim")
        assert data == {"web": {"password": "geheim"}}
        assert configcli.unset_dotted(data, "web.password") is True
        # Leere Eltern-Sektion wird mit aufgeräumt
        assert data == {}

    def test_unset_nicht_vorhanden(self):
        assert configcli.unset_dotted({"a": 1}, "b") is False
        assert configcli.unset_dotted({"a": 1}, "x.y") is False

    def test_set_ueberschreibt_nur_gewuenschten_pfad(self):
        data = {"web": {"token": "t", "password": "p"}, "other": 1}
        configcli.set_dotted(data, "web.password", "neu")
        assert data["web"]["token"] == "t"
        assert data["web"]["password"] == "neu"
        assert data["other"] == 1


class TestSetCommand:
    def test_set_int_wert(self, cfg_path, capsys):
        rc = configcli.run_config_command(
            ["set", "search_radius_km", "25", "--config", str(cfg_path), "--no-backup"]
        )
        assert rc == 0
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        assert data["search_radius_km"] == 25

    def test_set_bool_wert(self, cfg_path):
        # notify_errors ist ein einfaches bool ohne Querverknüpfung
        rc = configcli.run_config_command(
            ["set", "notify_errors", "ja", "--config", str(cfg_path), "--no-backup"]
        )
        assert rc == 0
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        assert data["notify_errors"] is True

    def test_set_bool_falsch(self, cfg_path):
        rc = configcli.run_config_command(
            ["set", "notify_errors", "nein", "--config", str(cfg_path), "--no-backup"]
        )
        assert rc == 0
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        assert data["notify_errors"] is False

    def test_set_list_wert(self, cfg_path):
        rc = configcli.run_config_command(
            ["set", "ntfy.tags", "trophy,badminton", "--config", str(cfg_path), "--no-backup"]
        )
        assert rc == 0
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        assert data["ntfy"]["tags"] == ["trophy", "badminton"]

    def test_set_ungueltiger_wert_aendert_datei_nicht(self, cfg_path):
        cfg_path.write_text("search_radius_km: 50\n", encoding="utf-8")
        with pytest.raises(SystemExit):
            configcli.run_config_command(
                ["set", "search_radius_km", "keinezahl", "--config", str(cfg_path)]
            )
        # Datei unverändert
        assert yaml.safe_load(cfg_path.read_text(encoding="utf-8"))["search_radius_km"] == 50

    def test_set_radius_0_wird_abgelehnt(self, cfg_path):
        rc = configcli.run_config_command(
            ["set", "search_radius_km", "0", "--config", str(cfg_path)]
        )
        assert rc == 1
        # Datei wurde nicht angelegt/verändert (Validierung vor dem Schreiben)
        assert not cfg_path.exists() or yaml.safe_load(cfg_path.read_text(encoding="utf-8")) is None

    def test_set_web_enabled_ohne_token_wird_abgelehnt(self, cfg_path):
        rc = configcli.run_config_command(
            ["set", "web.enabled", "true", "--config", str(cfg_path)]
        )
        assert rc == 1

    def test_set_unbekannter_schlagel_ablehnung_mit_vorschlag(self, cfg_path):
        with pytest.raises(SystemExit):
            configcli.run_config_command(
                ["set", "search_radius_kmmer", "5", "--config", str(cfg_path)]
            )

    def test_set_erzeugt_backup(self, cfg_path):
        cfg_path.write_text("search_radius_km: 50\n", encoding="utf-8")
        rc = configcli.run_config_command(
            ["set", "search_radius_km", "10", "--config", str(cfg_path)]
        )
        assert rc == 0
        backup = cfg_path.with_name(cfg_path.name + ".bak")
        assert backup.exists()
        assert yaml.safe_load(backup.read_text(encoding="utf-8"))["search_radius_km"] == 50

    def test_set_erhaelt_unbekannte_schluessel(self, cfg_path):
        # Eigene/zukünftige Schlüssel in der Datei müssen erhalten bleiben
        cfg_path.write_text("eigene_option: 123\n", encoding="utf-8")
        rc = configcli.run_config_command(
            ["set", "search_radius_km", "5", "--config", str(cfg_path), "--no-backup"]
        )
        assert rc == 0
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        assert data["eigene_option"] == 123


class TestUnsetCommand:
    def test_unset_entfernt_wert(self, cfg_path):
        cfg_path.write_text("web:\n  token: t\n  password: p\n", encoding="utf-8")
        rc = configcli.run_config_command(
            ["unset", "web.password", "--config", str(cfg_path), "--no-backup"]
        )
        assert rc == 0
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        assert "password" not in (data.get("web") or {})
        assert data["web"]["token"] == "t"

    def test_unset_nicht_gesetzt_ist_kein_fehler(self, cfg_path):
        rc = configcli.run_config_command(
            ["unset", "web.password", "--config", str(cfg_path)]
        )
        assert rc == 0


class TestGetCommand:
    def test_get_aus_datei(self, cfg_path):
        cfg_path.write_text("search_radius_km: 42\n", encoding="utf-8")
        # Ausgabe über stdout prüfen
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = configcli.run_config_command(
                ["get", "search_radius_km", "--config", str(cfg_path)]
            )
        assert rc == 0
        assert json.loads(buf.getvalue()) == 42

    def test_get_default_wenn_nicht_gesetzt(self, cfg_path):
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = configcli.run_config_command(
                ["get", "search_radius_km", "--config", str(cfg_path)]
            )
        assert rc == 0
        assert json.loads(buf.getvalue()) == AppConfig().search_radius_km

    def test_get_unbekannter_schlagel_fehler(self, cfg_path):
        with pytest.raises(SystemExit):
            configcli.run_config_command(
                ["get", "gibts_nicht", "--config", str(cfg_path)]
            )


class TestShowCommand:
    def test_show_maskiert_secrets_standardmaessig(self, cfg_path, capsys):
        cfg_path.write_text('web:\n  enabled: true\n  token: "geheim123"\n', encoding="utf-8")
        rc = configcli.run_config_command(["show", "--config", str(cfg_path)])
        assert rc == 0
        out = capsys.readouterr().out
        assert "geheim123" not in out
        assert "••••••••" in out

    def test_show_mit_secrets_zeigt_klartext(self, cfg_path, capsys):
        cfg_path.write_text('web:\n  enabled: true\n  token: "sichtbar"\n', encoding="utf-8")
        rc = configcli.run_config_command(["show", "--secrets", "--config", str(cfg_path)])
        assert rc == 0
        out = capsys.readouterr().out
        assert "sichtbar" in out

    def test_show_ohne_datei_zeigt_defaults(self, cfg_path, capsys):
        rc = configcli.run_config_command(["show", "--config", str(cfg_path)])
        assert rc == 0
        out = capsys.readouterr().out
        assert "search_radius_km" in out


class TestGenerateSecret:
    def test_generate_password_ohne_apply_aendert_nichts(self, cfg_path, capsys):
        rc = configcli.run_config_command(
            ["generate-password", "--config", str(cfg_path)]
        )
        assert rc == 0
        out = capsys.readouterr().out
        # Wert wurde ausgegeben …
        assert "Login-Passwort:" in out
        secret_line = [l for l in out.splitlines() if l.startswith("Login-Passwort: ")][0]
        secret = secret_line.split(": ", 1)[1]
        assert len(secret) >= 24
        # … aber die Datei wurde nicht angelegt
        assert not cfg_path.exists()

    def test_generate_password_apply_schreibt_config(self, cfg_path):
        rc = configcli.run_config_command(
            ["generate-password", "--apply", "--config", str(cfg_path), "--no-backup"]
        )
        assert rc == 0
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        secret = data["web"]["password"]
        assert isinstance(secret, str) and len(secret) >= 24
        # URL-safe-Zeichen (Base64-URL-Alphabet)
        import re
        assert re.fullmatch(r"[A-Za-z0-9_-]+", secret)

    def test_generate_token_apply_schreibt_config(self, cfg_path):
        rc = configcli.run_config_command(
            ["generate-token", "--apply", "--config", str(cfg_path), "--no-backup"]
        )
        assert rc == 0
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        assert isinstance(data["web"]["token"], str)
        assert len(data["web"]["token"]) >= 24

    def test_generate_length_grenzen(self, cfg_path):
        rc = configcli.run_config_command(
            ["generate-password", "--length", "7", "--config", str(cfg_path)]
        )
        assert rc == 1

    def test_zwei_generierungen_sind_verschieden(self, cfg_path, capsys):
        configcli.run_config_command(["generate-password", "--config", str(cfg_path)])
        first = capsys.readouterr().out
        configcli.run_config_command(["generate-password", "--config", str(cfg_path)])
        second = capsys.readouterr().out
        assert first != second


class TestWizard:
    def test_wizard_ohne_aenderungen(self, cfg_path, monkeypatch):
        # Alle Eingaben leer -> keine Änderungen
        monkeypatch.setattr("builtins.input", lambda *a, **k: "")
        rc = configcli.run_config_command(["wizard", "--config", str(cfg_path)])
        assert rc == 0
        assert not cfg_path.exists()

    def test_wizard_speichert_aenderungen(self, cfg_path, monkeypatch):
        # Antwort positionsunabhängig: Nur auf die Frage nach
        # search_radius_km antworten, alles andere leer (= behalten).
        def fake_input(prompt="", *a, **k):
            if "search_radius_km" in prompt:
                return "25"
            return ""

        monkeypatch.setattr("builtins.input", fake_input)
        rc = configcli.run_config_command(["wizard", "--config", str(cfg_path)])
        assert rc == 0
        # Der Wizard hat nach der Änderung zum Speichern gefragt; die leere
        # Antwort gilt als Bestätigung (J).
        assert cfg_path.exists()
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        assert data.get("search_radius_km") == 25

    def test_wizard_kann_aenderungen_verwerfen(self, cfg_path, monkeypatch):
        def fake_input(prompt="", *a, **k):
            if "search_radius_km" in prompt:
                return "25"
            if "speichern" in prompt.lower():
                return "n"
            return ""

        monkeypatch.setattr("builtins.input", fake_input)
        rc = configcli.run_config_command(["wizard", "--config", str(cfg_path)])
        assert rc == 0
        # Bei Verwerfen wird nicht geschrieben
        assert not cfg_path.exists()


class TestKeysCommand:
    def test_keys_listet_registrierte_schlagel(self, capsys):
        rc = configcli.run_config_command(["keys"])
        assert rc == 0
        out = capsys.readouterr().out
        for spec in configcli.KEYS:
            assert spec.name in out


class TestRegistryConsistency:
    def test_jeder_schlagel_ist_im_appconfig_gueltig(self):
        """Jeder registrierte Schlüssel muss sich auf AppConfig lesen lassen."""
        config = AppConfig()
        for spec in configcli.KEYS:
            value = configcli.effective_value(config, spec.name)
            assert value is not None or spec.type == "str"

    def test_schlagelnamen_eindeutig(self):
        names = [k.name for k in configcli.KEYS]
        assert len(names) == len(set(names))
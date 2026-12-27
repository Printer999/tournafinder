"""Tests fuer den Konfigurationslader."""

from __future__ import annotations

import pytest

from tournament_finder.config import load_config


def _write_yaml(tmp_path, content: str):
    p = tmp_path / "config.yaml"
    p.write_text(content, encoding="utf-8")
    return p


class TestLoadConfig:
    def test_defaults_ohne_datei(self, tmp_path, monkeypatch):
        # Kein config.yaml vorhanden -> Defaults
        monkeypatch.chdir(tmp_path)
        config = load_config()
        assert config.location.postal_code == "89134"
        assert config.search_radius_km == 50
        assert config.date_range.days_ahead == 90
        assert config.ntfy.priority == 3
        assert config.scan_interval_days == 7
        assert config.state_prune_days == 180

    def test_werte_aus_datei(self, tmp_path):
        p = _write_yaml(tmp_path, """
location:
  postal_code: "12345"
  name: "Testort"
search_radius_km: 25
date_range:
  days_ahead: 30
  days_behind: 3
ntfy:
  topic: "testtopic"
  priority: 4
  tags: ["trophy"]
  reminder_days_before: 7
scan_interval_days: 14
state_file: "custom-state.json"
state_prune_days: 90
""")
        config = load_config(p)
        assert config.location.postal_code == "12345"
        assert config.location.name == "Testort"
        assert config.search_radius_km == 25
        assert config.date_range.days_ahead == 30
        assert config.date_range.days_behind == 3
        assert config.ntfy.topic == "testtopic"
        assert config.ntfy.priority == 4
        assert config.ntfy.tags == ["trophy"]
        assert config.ntfy.reminder_days_before == 7
        assert config.scan_interval_days == 14
        assert config.state_file == "custom-state.json"
        assert config.state_prune_days == 90

    def test_leere_datei(self, tmp_path):
        p = _write_yaml(tmp_path, "")
        config = load_config(p)
        assert config.search_radius_km == 50

    def test_neue_felder_defaults(self):
        # Defaults der Datenklasse direkt pruefen (load_config() ohne Pfad
        # findet zuerst die echte Projekt-config.yaml und ist damit nicht
        # isolierbar).
        from tournament_finder.config import AppConfig
        config = AppConfig()
        assert config.database_file == "tournaments.db"
        assert config.schedule.times == ["09:00", "21:00"]
        assert config.schedule.days_of_week == []
        assert config.web.enabled is False
        assert config.notify_errors is True
        assert config.error_notify_cooldown_minutes == 60
        assert config.log_file == ""

    def test_neue_felder_aus_datei(self, tmp_path):
        p = _write_yaml(tmp_path, """
database_file: "andere.db"
schedule:
  times: ["08:00", "20:30"]
  days_of_week: [0, 4]
web:
  enabled: true
  host: "0.0.0.0"
  port: 9090
  token: "geheim"
notify_errors: false
error_notify_cooldown_minutes: 120
log_file: "lauf.log"
""")
        config = load_config(p)
        assert config.database_file == "andere.db"
        assert config.schedule.times == ["08:00", "20:30"]
        assert config.schedule.days_of_week == [0, 4]
        assert config.web.enabled is True
        assert config.web.host == "0.0.0.0"
        assert config.web.port == 9090
        assert config.web.token == "geheim"
        assert config.notify_errors is False
        assert config.error_notify_cooldown_minutes == 120
        assert config.log_file == "lauf.log"

    def test_schedule_zeiten_werden_normalisiert(self, tmp_path):
        # "9:05" -> "09:05" (Minuten muessen zweistellig sein)
        p = _write_yaml(tmp_path, 'schedule:\n  times: ["9:05"]\n')
        config = load_config(p)
        assert config.schedule.times == ["09:05"]

    def test_web_ohne_token_wird_abgelehnt(self, tmp_path):
        p = _write_yaml(tmp_path, "web:\n  enabled: true\n  token: \"\"\n")
        with pytest.raises(ValueError, match="web.token"):
            load_config(p)

    def test_ungueltige_scan_zeit_wird_abgelehnt(self, tmp_path):
        p = _write_yaml(tmp_path, 'schedule:\n  times: ["25:00"]\n')
        with pytest.raises(ValueError, match="schedule.times"):
            load_config(p)

    def test_ungueltiger_wochentag_wird_abgelehnt(self, tmp_path):
        p = _write_yaml(tmp_path, "schedule:\n  days_of_week: [9]\n")
        with pytest.raises(ValueError, match="days_of_week"):
            load_config(p)

    def test_negativer_cooldown_wird_abgelehnt(self, tmp_path):
        p = _write_yaml(tmp_path, "error_notify_cooldown_minutes: -5\n")
        with pytest.raises(ValueError, match="cooldown"):
            load_config(p)

    def test_web_password_und_admin_mode(self, tmp_path):
        p = _write_yaml(tmp_path, """
web:
  enabled: true
  token: "api-token"
  password: "browser-passwort"
admin_mode: false
""")
        config = load_config(p)
        assert config.web.password == "browser-passwort"
        assert config.admin_mode is False

    def test_admin_mode_default_true(self):
        from tournament_finder.config import AppConfig
        assert AppConfig().admin_mode is True


class TestValidation:
    def test_radius_muss_positiv_sein(self, tmp_path):
        p = _write_yaml(tmp_path, "search_radius_km: 0\n")
        with pytest.raises(ValueError, match="search_radius_km"):
            load_config(p)

    def test_priority_ausserhalb_bereich(self, tmp_path):
        p = _write_yaml(tmp_path, "ntfy:\n  priority: 9\n")
        with pytest.raises(ValueError, match="priority"):
            load_config(p)

    def test_scan_interval_muss_positiv_sein(self, tmp_path):
        p = _write_yaml(tmp_path, "scan_interval_days: 0\n")
        with pytest.raises(ValueError, match="scan_interval_days"):
            load_config(p)

    def test_prune_tage_muss_positiv_sein(self, tmp_path):
        p = _write_yaml(tmp_path, "state_prune_days: 0\n")
        with pytest.raises(ValueError, match="state_prune_days"):
            load_config(p)

    def test_ungueltige_plz_warnet_nicht(self, tmp_path, caplog):
        import logging
        p = _write_yaml(tmp_path, "location:\n  postal_code: \"abc\"\n")
        with caplog.at_level(logging.WARNING):
            config = load_config(p)
        # Laedt trotzdem, nur mit Warning
        assert config.location.postal_code == "abc"
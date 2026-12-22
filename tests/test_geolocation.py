"""Tests fuer Geodistanz und PLZ-Koordinaten (ohne Netzwerk)."""

from __future__ import annotations

import pytest

from tournament_finder import geolocation
from tournament_finder.geolocation import (
    get_coordinates,
    haversine_km,
)


class TestHaversine:
    def test_identische_koordinaten(self):
        assert haversine_km(48.0, 9.0, 48.0, 9.0) == pytest.approx(0.0)

    def test_symmetrie(self):
        d1 = haversine_km(48.2833, 9.7667, 47.9950, 7.8520)
        d2 = haversine_km(47.9950, 7.8520, 48.2833, 9.7667)
        assert d1 == pytest.approx(d2)

    def test_bekannte_distanz_blaustein_freiburg(self):
        # Luftlinie Blaustein <-> Freiburg ca. 145 km
        d = haversine_km(48.2833, 9.7667, 47.9950, 7.8520)
        assert 130 < d < 165

    def test_grad_einheit_ca_111km(self):
        # 1 Grad Breitengrad ~ 111 km
        d = haversine_km(48.0, 9.0, 49.0, 9.0)
        assert d == pytest.approx(111.0, abs=2.0)


class TestGetCoordinates:
    def test_bekannte_plz_aus_tabelle(self):
        coords = get_coordinates("89134")
        assert coords is not None
        assert coords.latitude == pytest.approx(48.2833)
        assert coords.longitude == pytest.approx(9.7667)

    def test_unbekannte_plz_ohne_fallback(self, monkeypatch):
        # Nominatim absichtlich fehlschlagen lassen
        def _fail(*args, **kwargs):
            raise geolocation.requests.RequestException("offline")

        monkeypatch.setattr(geolocation.requests, "get", _fail)
        assert get_coordinates("99999") is None

    def test_nominatim_fallback_wird_gecacht(self, monkeypatch):
        calls = {"count": 0}

        class FakeResponse:
            def raise_for_status(self):
                pass

            def json(self):
                return [{"lat": "48.5", "lon": "10.25"}]

        def _fake_get(*args, **kwargs):
            calls["count"] += 1
            return FakeResponse()

        monkeypatch.setattr(geolocation.requests, "get", _fake_get)
        geolocation._nominatim_cache.clear()
        try:
            c1 = get_coordinates("12345")
            c2 = get_coordinates("12345")
            assert c1 is not None and c2 is not None
            assert (c1.latitude, c1.longitude) == (c2.latitude, c2.longitude)
            # Nur ein API-Aufruf dank Cache
            assert calls["count"] == 1
        finally:
            geolocation._nominatim_cache.clear()
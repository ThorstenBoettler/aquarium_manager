"""Temperatureinheit (2.10.0): intern °C, Texte und Export in der gewählten Einheit."""
from __future__ import annotations


def test_umrechnung_und_texte(make_config):
    make_config({"display": {"temperature_unit": "F"}})
    from app import units
    from app.i18n import _

    assert units.is_f() and units.symbol() == "°F"
    assert round(units.t(25.0), 1) == 77.0 and round(units.d(0.5), 2) == 0.9
    assert _("Temperatur {lo:.1f}–{hi:.1f} °C", lo=units.t(24), hi=units.t(26)) == "Temperatur 75.2–78.8 °F"


def test_standard_celsius(make_config):
    make_config()
    from app import units
    from app.i18n import _

    assert not units.is_f() and units.t(25.0) == 25.0
    assert _("Temperatur {lo:.1f}–{hi:.1f} °C", lo=24, hi=26).endswith("°C")


def test_urlaubsbericht_in_fahrenheit(make_config):
    make_config({"display": {"temperature_unit": "F"}})
    from app.api_vacation import report_text

    text = report_text({"tmin": 25.0, "tmax": 26.0, "feedings": None, "issues": [], "alarms": 0})
    assert "77.0–78.8 °F" in text


def test_einstellung_status_und_export(make_config):
    from fastapi.testclient import TestClient

    make_config()
    from app.api_settings import _apply_hot
    from app.config import get_config, section_value, write_override
    from app.main import app

    assert section_value(get_config(), "display") == {"temperature_unit": "C"}
    write_override("display", {"temperature_unit": "F"})
    assert _apply_hot("display") is False
    with TestClient(app) as c:
        assert c.get("/api/auth/status").json()["temp_unit"] == "F"
        csv = c.get("/api/export/temperature?range=6h").content.decode("utf-8-sig")
        head, first = csv.splitlines()[:2]
        assert "°F" in head
        assert 70 < float(first.split(";")[1].replace(",", ".")) < 90  # Demo ~25 °C ≈ 77 °F

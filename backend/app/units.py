"""Temperatureinheit für Anzeige und Texte. Intern (Datenbank, InfluxDB, Konfiguration) bleibt alles in °C;
nur Ausgaben an Menschen (Push, Berichte, Fehlermeldungen, CSV) werden bei °F umgerechnet."""
from __future__ import annotations


def is_f() -> bool:
    try:
        from .config import get_config

        return get_config().display.temperature_unit == "F"
    except Exception:  # noqa: BLE001 - ohne lesbare Konfiguration gilt °C
        return False


def symbol() -> str:
    return "°F" if is_f() else "°C"


def t(c: float | None) -> float | None:
    """Temperatur °C -> Anzeigeeinheit."""
    return None if c is None else (c * 9 / 5 + 32 if is_f() else c)


def d(c: float | None) -> float | None:
    """Temperaturdifferenz (Abstand, Hysterese) °C -> Anzeigeeinheit."""
    return None if c is None else (c * 9 / 5 if is_f() else c)


def text(s: str) -> str:
    """Einheitenzeichen in einem fertigen Text anpassen (die Zahlen sind vorher mit t()/d() umgerechnet)."""
    return s.replace("°C", "°F") if "°C" in s and is_f() else s

from datetime import datetime
from types import SimpleNamespace as NS

from app.pump_plan import day_curve, next_pump_change, pump_percent

ALL_DAYS = list(range(7))


def profile(steps, days=ALL_DAYS, enabled=True):
    return NS(enabled=enabled, day_list=days, steps=[NS(time=t, percent=p) for t, p in steps])


def test_ohne_profil_kein_wert():
    assert pump_percent([], datetime(2026, 6, 1, 12)) is None
    assert next_pump_change([], datetime(2026, 6, 1, 12)) is None
    assert day_curve([], datetime(2026, 6, 1, 12)) == []


def test_letzter_schritt_gilt():
    p = [profile([("08:00", 30), ("20:00", 60)])]
    assert pump_percent(p, datetime(2026, 6, 1, 9)) == 30
    assert pump_percent(p, datetime(2026, 6, 1, 8, 0)) == 30  # genau zum Schaltzeitpunkt
    assert pump_percent(p, datetime(2026, 6, 1, 21)) == 60


def test_wert_gilt_ueber_mitternacht():
    p = [profile([("08:00", 30), ("20:00", 60)])]
    assert pump_percent(p, datetime(2026, 6, 2, 7)) == 60


def test_wert_gilt_ueber_tage_ohne_plan():
    # Montag (0) 10 Uhr 40 %; am Donnerstag gilt der Wert immer noch
    p = [profile([("10:00", 40)], days=[0])]
    monday = datetime(2026, 6, 1, 11)
    assert monday.weekday() == 0
    assert pump_percent(p, datetime(2026, 6, 4, 9)) == 40


def test_deaktiviertes_profil_wird_ignoriert():
    p = [profile([("08:00", 30)], enabled=False)]
    assert pump_percent(p, datetime(2026, 6, 1, 12)) is None


def test_naechste_aenderung_ueberspringt_gleiche_werte():
    p = [profile([("08:00", 30), ("12:00", 30), ("20:00", 60)])]
    assert next_pump_change(p, datetime(2026, 6, 1, 9)) == (datetime(2026, 6, 1, 20), 60)
    # nach 20 Uhr: nächste Änderung ist morgen 8 Uhr
    assert next_pump_change(p, datetime(2026, 6, 1, 21)) == (datetime(2026, 6, 2, 8), 30)


def test_tageskurve_beginnt_mit_dem_wert_um_mitternacht():
    p = [profile([("08:00", 30), ("20:00", 60)])]
    assert day_curve(p, datetime(2026, 6, 1, 12)) == [[0, 60], [480, 30], [1200, 60], [1440, 60]]


def test_tageskurve_mit_schritt_um_mitternacht():
    p = [profile([("00:00", 20), ("12:00", 80)])]
    assert day_curve(p, datetime(2026, 6, 1, 12)) == [[0, 20], [720, 80], [1440, 80]]

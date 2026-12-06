from datetime import date, datetime
from types import SimpleNamespace as NS

from app.schedules import _span, is_active, next_change, sun_times, today_intervals

ALL_DAYS = list(range(7))


def slot(start, end, **kw):
    return NS(start=start, end=end, **kw)


def sched(*slots, days=ALL_DAYS, enabled=True):
    return NS(enabled=enabled, day_list=days, slots=list(slots))


MON = datetime(2026, 6, 1)  # ein Montag


def test_montag():
    assert MON.weekday() == 0


def test_einfacher_slot():
    s = [sched(slot("08:00", "12:00"))]
    assert not is_active(s, MON.replace(hour=7, minute=59))
    assert is_active(s, MON.replace(hour=8))
    assert is_active(s, MON.replace(hour=11, minute=59))
    assert not is_active(s, MON.replace(hour=12))  # Ende ist exklusiv


def test_deaktivierter_plan():
    assert not is_active([sched(slot("00:00", "23:59"), enabled=False)], MON.replace(hour=12))


def test_slot_ueber_mitternacht_zaehlt_zum_starttag():
    s = [sched(slot("22:00", "02:00"), days=[0])]  # nur Montag
    assert is_active(s, MON.replace(hour=23))
    assert is_active(s, datetime(2026, 6, 2, 1, 30))  # Dienstag früh, noch vom Montag
    assert not is_active(s, datetime(2026, 6, 2, 23))  # Dienstag selbst hat keinen Slot


def test_wochentage():
    s = [sched(slot("08:00", "20:00"), days=[5, 6])]  # nur Wochenende
    assert not is_active(s, MON.replace(hour=12))
    assert is_active(s, datetime(2026, 6, 6, 12))  # Samstag


def test_intervalle_werden_zusammengefasst():
    s = [sched(slot("08:00", "12:00"), slot("11:00", "14:00")), sched(slot("18:00", "20:00"))]
    assert today_intervals(s, MON.replace(hour=10)) == [[480, 840], [1080, 1200]]


def test_intervall_ueber_mitternacht_vom_vortag():
    s = [sched(slot("22:00", "02:00"))]
    assert today_intervals(s, MON.replace(hour=10)) == [[0, 120], [1320, 1440]]


def test_naechste_aenderung():
    s = [sched(slot("08:00", "12:00"), slot("16:00", "21:00"))]
    assert next_change(s, MON.replace(hour=9)) == (MON.replace(hour=12), False)
    assert next_change(s, MON.replace(hour=13)) == (MON.replace(hour=16), True)
    assert next_change(s, MON.replace(hour=22)) == (datetime(2026, 6, 2, 8), True)


def test_aneinandergrenzende_slots_ohne_unnoetigen_wechsel():
    s = [sched(slot("08:00", "12:00"), slot("12:00", "16:00"))]
    assert next_change(s, MON.replace(hour=9)) == (MON.replace(hour=16), False)


def test_kein_wechsel_ohne_plan():
    assert next_change([], MON) is None


def test_sonnenzeiten_ohne_standort(demo_config):
    assert sun_times(date(2026, 6, 21)) is None
    # ohne Standort kann ein Sonnen-Slot nicht berechnet werden
    assert _span(date(2026, 6, 21), slot("08:00", "20:00", start_mode="sunrise", start_offset=0)) is None


def test_sonnenaufgang_mit_versatz(make_config):
    make_config({"location": {"latitude": 52.52, "longitude": 13.405}})  # Berlin
    rise, set_ = sun_times(date(2026, 6, 21))
    assert 4 <= rise.hour <= 5 and 21 <= set_.hour <= 22
    s = slot("00:00", "22:00", start_mode="sunrise", start_offset=30, end_mode="fixed", end_offset=0)
    span = _span(date(2026, 6, 21), s)
    assert span is not None
    assert (span[0] - rise).total_seconds() == 30 * 60
    assert span[1] == datetime(2026, 6, 21, 22)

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


# ------------------------------------------------------------------ Intervall (2.21.0)
def ivl(start, end, on, every, **kw):
    return slot(start, end, interval_on=on, interval_every=every, **kw)


def test_intervall_im_zeitfenster():
    s = [sched(ivl("08:00", "20:00", 15, 180))]  # alle 3 Stunden für 15 Minuten, nur 8–20 Uhr
    assert not is_active(s, MON.replace(hour=7, minute=59))
    assert is_active(s, MON.replace(hour=8))
    assert is_active(s, MON.replace(hour=8, minute=14))
    assert not is_active(s, MON.replace(hour=8, minute=15))
    assert is_active(s, MON.replace(hour=11, minute=5))
    assert is_active(s, MON.replace(hour=17, minute=10))
    assert not is_active(s, MON.replace(hour=20))  # 20 Uhr ist schon außerhalb des Fensters
    assert today_intervals(s, MON) == [[480, 495], [660, 675], [840, 855], [1020, 1035]]


def test_intervall_ganzer_tag_bei_gleichen_zeiten():
    s = [sched(ivl("00:00", "00:00", 15, 180))]
    assert [a for a, _ in today_intervals(s, MON)] == [0, 180, 360, 540, 720, 900, 1080, 1260]
    assert is_active(s, MON.replace(hour=21, minute=10))


def test_intervall_letzte_phase_endet_mit_dem_fenster():
    s = [sched(ivl("08:00", "09:10", 30, 60))]
    assert today_intervals(s, MON) == [[480, 510], [540, 550]]


def test_intervall_ueber_mitternacht():
    s = [sched(ivl("22:00", "02:00", 10, 60), days=[0])]
    assert is_active(s, datetime(2026, 6, 2, 1, 5))  # Dienstag früh gehört zum Montag
    assert not is_active(s, datetime(2026, 6, 2, 1, 15))


def test_intervall_naechste_aenderung():
    s = [sched(ivl("08:00", "20:00", 15, 180))]
    assert next_change(s, MON.replace(hour=8, minute=5)) == (MON.replace(hour=8, minute=15), False)
    assert next_change(s, MON.replace(hour=9)) == (MON.replace(hour=11), True)
    assert next_change(s, MON.replace(hour=19)) == (datetime(2026, 6, 2, 8), True)


def test_intervall_mit_normalem_fenster_gemischt():
    s = [sched(slot("12:00", "13:00"), ivl("08:00", "20:00", 15, 180))]
    assert today_intervals(s, MON) == [[480, 495], [660, 675], [720, 780], [840, 855], [1020, 1035]]


def test_intervall_api_speichern_pruefen_und_rechte(make_config):
    from fastapi.testclient import TestClient

    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    body = {"device": "light", "name": "Sprudler", "days": ALL_DAYS,
            "slots": [{"start": "08:00", "end": "20:00", "interval_on": 15, "interval_every": 180}]}
    with TestClient(app) as c:
        admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=admin).status_code == 200
        make_user(c, admin, "pfleger", "user")
        make_user(c, admin, "gast", "viewer")
        user, viewer = login_ready(c, "pfleger"), login_ready(c, "gast")

        assert c.post("/api/schedules", json=body, headers=viewer).status_code == 403
        r = c.post("/api/schedules", json=body, headers=user)
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
        assert r.json()["slots"][0]["interval_on"] == 15 and r.json()["slots"][0]["interval_every"] == 180

        dev = next(d for d in c.get("/api/schedules", headers=viewer).json()["devices"] if d["key"] == "light")
        mine = next(x for x in dev["schedules"] if x["id"] == sid)
        assert mine["slots"][0]["interval_every"] == 180

        def bad(**slot_kw):
            b = {**body, "slots": [{**body["slots"][0], **slot_kw}]}
            return c.put(f"/api/schedules/{sid}", json=b, headers=user).status_code

        assert bad(interval_on=180) == 422          # Dauer nicht kürzer als Abstand
        assert bad(interval_every=None) == 422      # nur eine Angabe
        assert bad(interval_every=3) == 422         # Abstand unter 5 Minuten
        assert bad(start="08:00", end="08:00") == 200  # gleiche Zeiten = ganzer Tag (nur bei Intervall)
        assert bad(start="08:00", end="08:00", interval_on=None, interval_every=None) == 422
        assert bad(interval_on=None, interval_every=None) == 200  # wieder durchgehend an

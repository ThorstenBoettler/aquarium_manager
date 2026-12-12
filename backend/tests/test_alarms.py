"""Alarm-Historie (2.26.0): Abschnitte je Alarm und Stufe, Pause beim Wasserwechsel, Neustart, Abfrage fürs Diagramm."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

T0 = 1_800_000_000.0  # epoch s, ganze Minute


def dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc).replace(tzinfo=None)


def utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc)


def ms(ts: float) -> int:
    return int(ts * 1000)


@pytest.fixture
def log(make_config):  # noqa: ANN001, ANN201
    make_config()
    from app import alarm_log

    return alarm_log


def rows():  # noqa: ANN201
    from app.db import AlarmPeriod, session

    with session() as s:
        return [(r.key, r.level, r.dir, r.start, r.end, r.peak, r.ended)
                for r in s.scalars(select(AlarmPeriod).order_by(AlarmPeriod.start, AlarmPeriod.id))]


def test_temperatur_abschnitte_je_stufe(log):  # noqa: ANN001
    S = log.Seen
    log.record({}, set(), T0)
    log.record({"temp": S(1, "low", 23.8)}, set(), T0 + 60)
    log.record({"temp": S(1, "low", 23.6)}, set(), T0 + 120)
    log.record({"temp": S(2, "low", 23.2)}, set(), T0 + 180)   # Verschärfung: neuer Abschnitt
    log.record({"temp": S(2, "low", 23.4)}, set(), T0 + 240)
    log.record({"temp": S(1, "low", 23.8)}, set(), T0 + 300)   # Entschärfung: wieder neuer Abschnitt
    log.record({}, set(), T0 + 360)                             # vorbei
    assert rows() == [
        ("temp", 1, "low", dt(T0 + 60), dt(T0 + 180), 23.6, "change"),
        ("temp", 2, "low", dt(T0 + 180), dt(T0 + 300), 23.2, "change"),
        ("temp", 1, "low", dt(T0 + 300), dt(T0 + 360), 23.8, "clear"),
    ]


def test_richtungswechsel_und_fremde_schluessel(log):  # noqa: ANN001
    S = log.Seen
    log.record({"temp": S(1, "high", 27.2), "wv:nitrat": S(1), "system:backup": S(1)}, set(), T0)
    log.record({"temp": S(1, "high", 27.4)}, set(), T0 + 60)
    log.record({}, set(), T0 + 120)
    assert rows() == [("temp", 1, "high", dt(T0), dt(T0 + 120), 27.4, "clear")]  # Wasserwerte, Sicherung: nicht im Diagramm


def test_stoerung_beginnt_beim_ausfall_und_bleibt_bei_unbekannt(log):  # noqa: ANN001
    S = log.Seen
    # ioBroker seit 10 Minuten weg (gemeldet wird erst nach der Wartezeit): das Band beginnt beim Ausfall
    log.record({"down:iobroker": S(1, since=T0 - 600)}, set(), T0)
    log.record({}, {"down:iobroker"}, T0 + 60)   # Zustand unbekannt: läuft weiter, keine Entwarnung
    log.record({}, set(), T0 + 120)
    # Beginn vor dem Ende des vorigen Abschnitts (z. B. Zeitstempel aus dem Speicher): nicht überlappen
    log.record({"down:iobroker": S(1, since=T0)}, set(), T0 + 180)
    log.record({"down:iobroker": S(1), "temp:stale": S(1, since=T0 + 3 * 3600)}, set(), T0 + 240)  # Zukunft: dann eben jetzt
    got = rows()
    assert got[0] == ("down:iobroker", 1, None, dt(T0 - 600), dt(T0 + 120), None, "clear")
    assert got[1][:5] == ("down:iobroker", 1, None, dt(T0 + 120), None)
    assert got[2][:5] == ("temp:stale", 1, None, dt(T0 + 240), None)


def test_wasserwechsel_unterbricht_temperaturalarm(log):  # noqa: ANN001
    S = log.Seen
    log.record({"temp": S(1, "low", 23.8), "down:influx": S(1)}, set(), T0)
    wc_start = T0 + 90
    # Pause: Temperatur gilt als unbekannt, der Abschnitt endet trotzdem mit dem Start des Wasserwechsels
    log.record({"down:influx": S(1)}, {"temp"}, T0 + 120, pause=wc_start)
    log.record({"temp": S(2, "low", 22.0), "down:influx": S(1)}, {"temp"}, T0 + 180, pause=wc_start)  # kein neuer
    log.record({"down:influx": S(1)}, {"temp"}, T0 + 240, pause=T0 + 240)
    # Pause vorbei, immer noch zu kalt: neuer Abschnitt ab jetzt
    log.record({"temp": S(1, "low", 23.9), "down:influx": S(1)}, set(), T0 + 3600)
    got = rows()
    assert got[0] == ("temp", 1, "low", dt(T0), dt(wc_start), 23.8, "pause")
    assert got[1][:5] == ("down:influx", 1, None, dt(T0), None)  # Störungen pausieren nicht
    assert got[2][:5] == ("temp", 1, "low", dt(T0 + 3600), None)
    assert len(got) == 3


def test_neustart(log):  # noqa: ANN001
    S = log.Seen
    log.record({"temp": S(2, "high", 28.0), "down:influx": S(1)}, set(), T0)
    log.record({"temp": S(2, "high", 28.1), "down:influx": S(1)}, set(), T0 + 60)
    # App lief eine Stunde nicht. Die Temperatur ist noch zu hoch (läuft weiter), InfluxDB ist wieder da
    # (endet beim letzten Sehen, nicht jetzt)
    log.record({"temp": S(2, "high", 28.3)}, set(), T0 + 3660)
    got = rows()
    assert got[0] == ("temp", 2, "high", dt(T0), None, 28.3, None)
    assert got[1] == ("down:influx", 1, None, dt(T0), dt(T0 + 60), None, "restart")


def test_abfrage_fuers_diagramm(log):  # noqa: ANN001
    S = log.Seen
    log.record({"temp": S(1, "low", 23.8)}, set(), T0)
    log.record({}, set(), T0 + 240)
    log.record({"down:iobroker": S(1)}, set(), T0 + 3600)
    log.record({"down:iobroker": S(1)}, set(), T0 + 3660)

    got = log.periods(utc(T0 - 3600), utc(T0 + 7200), now=dt(T0 + 3700))
    assert [(p["key"], p["kind"], p["start"], p["end"], p["running"], p["ended"]) for p in got] == [
        ("temp", "temp", ms(T0), ms(T0 + 240), False, "clear"),
        ("down:iobroker", "connection", ms(T0 + 3600), ms(T0 + 3700), True, None),  # läuft: bis jetzt
    ]
    assert got[0]["dir"] == "low" and got[0]["level"] == 1 and got[0]["peak"] == 23.8
    # nur, was den Zeitraum berührt
    assert [p["key"] for p in log.periods(utc(T0 + 300), utc(T0 + 3000), now=dt(T0 + 3700))] == []
    assert [p["key"] for p in log.periods(utc(T0 + 100), utc(T0 + 200), now=dt(T0 + 3700))] == ["temp"]
    # Dienst hängt: offener Abschnitt endet beim letzten Sehen statt „jetzt“
    late = log.periods(utc(T0), utc(T0 + 86400), now=dt(T0 + 7200))[1]
    assert late["end"] == ms(T0 + 3660) and late["running"] is False


def test_demo_passt_zum_temperaturverlauf(make_config):  # noqa: ANN001
    make_config()
    from fastapi.testclient import TestClient

    from app.alarm_log import demo_cold_window, demo_outage
    from app.config import get_config
    from app.main import app
    from app.temperature import DemoProvider

    a, b = (x.replace(tzinfo=timezone.utc) for x in demo_cold_window())
    lim = get_config().temperature_limits
    pts = DemoProvider().series(a - timedelta(hours=1), b + timedelta(hours=4), 300)
    assert min(v for _, v in pts) < lim.min - lim.warn_margin  # der Heizstab-Ausfall erreicht den Alarmbereich
    with TestClient(app) as c:
        r = c.get("/api/alarms/markers", params={"start": ms((a - timedelta(days=3)).timestamp()), "end": ms(b.timestamp() + 86400)})
        assert r.status_code == 200, r.text  # Gastzugang (Viewer) darf lesen
        got = r.json()["alarms"]
        temp = [p for p in got if p["key"] == "temp"]
        assert [(p["level"], p["dir"], p["ended"]) for p in temp] == [(1, "low", "change"), (2, "low", "change"), (1, "low", "clear")]
        assert temp[0]["start"] >= ms(a.timestamp()) and temp[1]["start"] == temp[0]["end"] and temp[2]["start"] == temp[1]["end"]
        assert temp[1]["peak"] < lim.min - lim.warn_margin
        o1, o2 = (x.replace(tzinfo=timezone.utc) for x in demo_outage())
        assert [(p["kind"], p["start"], p["end"]) for p in got if p["key"] == "down:iobroker"] == [
            ("connection", ms(o1.timestamp()), ms(o2.timestamp()))]
        assert c.get("/api/alarms/markers", params={"start": 10, "end": 5}).status_code == 400

import pytest

from app.water import reminder, value_status

DAY = 86_400_000


@pytest.mark.parametrize("value, lo, hi, expected", [
    (8.0, 7.8, 8.6, "ok"),
    (7.8, 7.8, 8.6, "ok"),      # Grenzen gehören dazu
    (7.7, 7.8, 8.6, "warn"),    # 25 % der Breite = 0,2
    (7.5, 7.8, 8.6, "alarm"),
    (8.75, 7.8, 8.6, "warn"),
    (5.0, None, None, "none"),
    (15, None, 20, "ok"),
    (21, None, 20, "warn"),     # 10 % von 20 = 2
    (25, None, 20, "alarm"),
    (0.0, 0.0, 0.0, "ok"),
    (0.04, 0.0, 0.0, "warn"),   # Bereich ohne Breite: mind. 0,05
    (0.2, 0.0, 0.0, "alarm"),
])
def test_ampel(value, lo, hi, expected):
    assert value_status(value, lo, hi) == expected


def test_erinnerung_ohne_intervall():
    assert reminder(0, None) is None
    assert reminder(0, 0) is None


def test_erinnerung_noch_nie_gemessen():
    assert reminder(None, 7, now_ms=1) == {"due": None, "state": "overdue", "never": True}


def test_erinnerung_zustaende():
    now = 1_000 * DAY
    assert reminder(now - 2 * DAY, 7, now)["state"] == "ok"
    assert reminder(now - 6 * DAY, 7, now)["state"] == "soon"    # 1 Tag vor Fälligkeit
    assert reminder(now - 8 * DAY, 7, now)["state"] == "overdue"
    assert reminder(now - 2 * DAY, 7, now)["due"] == now + 5 * DAY
    # Bei langen Intervallen gilt 15 % als "bald": 100 Tage -> ab 15 Tage vorher
    assert reminder(now - 86 * DAY, 100, now)["state"] == "soon"
    assert reminder(now - 80 * DAY, 100, now)["state"] == "ok"


# ---------------------------------------------------------------- Trend
from app.water import trend  # noqa: E402


def _pts(values, every_days=7, start=1_000 * DAY):
    return [(start + i * every_days * DAY, v) for i, v in enumerate(values)]


def test_trend_braucht_genug_messungen():
    assert trend([], 0, 20, None) is None
    assert trend(_pts([10, 12]), None, 20, None) is None              # nur 2 Werte
    assert trend(_pts([10, 12, 14], every_days=1), None, 20, None) is None  # weniger als eine Woche


def test_trend_stabil():
    t = trend(_pts([10.0, 10.2, 9.9, 10.1]), 8, 12, 10, 1)
    assert t["direction"] == "stable" and t["rating"] == "neutral" and t["cross"] is None
    assert t["n"] == 4


def test_trend_steigt_auf_grenze_zu():
    # Nitrat nur mit Obergrenze 20: +2 mg/l pro Woche, letzter Wert 16 -> Grenze in ca. 2 Wochen
    t = trend(_pts([10, 12, 14, 16]), None, 20, None, 0)
    assert t["direction"] == "up" and t["rating"] == "bad"
    assert t["per_week"] == pytest.approx(2.0)
    assert t["cross"]["bound"] == 20
    last_t = _pts([10, 12, 14, 16])[-1][0]
    assert t["cross"]["t"] == pytest.approx(last_t + 14 * DAY, abs=DAY)
    assert t["line"] == [[1_000 * DAY, 10], [last_t, 16]]


def test_trend_faellt_weg_von_grenze_ist_gut():
    t = trend(_pts([18, 16, 14, 12]), None, 20, None, 0)
    assert t["direction"] == "down" and t["rating"] == "good" and t["cross"] is None


def test_trend_zurueck_in_den_sollbereich():
    # KH unter 8 und steigend -> gut
    t = trend(_pts([6.0, 6.5, 7.0, 7.5]), 8, 12, 10, 1)
    assert t["direction"] == "up" and t["rating"] == "good"
    # über 12 und weiter steigend -> schlecht
    t = trend(_pts([12.5, 13, 13.5, 14]), 8, 12, 10, 1)
    assert t["rating"] == "bad" and t["cross"] is None


def test_trend_im_bereich_vom_ziel_weg_aber_noch_lange_drin():
    # KH Ziel 10, steigt um 0,16 pro Woche, Grenze 12 erst in gut 60 Tagen -> neutral
    t = trend(_pts([10.02, 10.18, 10.34, 10.5]), 8, 12, 10, 1)
    assert t["direction"] == "up" and t["rating"] == "neutral" and t["cross"] is None
    # schneller -> Grenze innerhalb von 60 Tagen -> schlecht
    t = trend(_pts([9.9, 10.2, 10.5, 10.8]), 8, 12, 10, 1)
    assert t["rating"] == "bad" and t["cross"]["bound"] == 12


def test_trend_alte_messungen_zaehlen_nicht():
    # Starker Anstieg vor langer Zeit, danach flach
    old = [(i * 7 * DAY, v) for i, v in enumerate([1, 5, 9])]
    recent = _pts([10, 10, 10, 10], start=200 * DAY)
    t = trend(old + recent, None, 20, None)
    assert t["direction"] == "stable" and t["since"] == 200 * DAY


def test_trend_ohne_sollbereich_nur_richtung():
    t = trend(_pts([600, 640, 680, 720]), None, None, None, 0)
    assert t["direction"] == "up" and t["rating"] == "neutral" and t["cross"] is None


# ---------------------------------------------------------------- Wasserwechsel in Diagrammen
def test_markierungen_wasserwechsel_und_modus(make_config, monkeypatch):
    from datetime import timedelta, timezone

    from fastapi.testclient import TestClient

    make_config()
    from app.controls import get_controls
    from app.db import demo_water_change_times
    from app.events import demo_wc_mode
    from app.main import app

    ms = lambda d: int(d.timestamp() * 1000)  # noqa: E731
    wc = demo_water_change_times()[0].replace(tzinfo=timezone.utc)  # gestern 10 Uhr UTC
    mode_on, mode_off = demo_wc_mode(wc)
    with TestClient(app) as c:
        r = c.get("/api/water/markers", params={"start": ms(wc - timedelta(days=1)), "end": ms(wc + timedelta(hours=6))})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["mode"] is True
        assert [(x["t"], x["liters"], x["percent"], x["note"]) for x in d["changes"]] == [(ms(wc), 112.5, 25.0, "Demo")]
        assert d["periods"] == [[ms(mode_on), ms(mode_off)]]

        # Zeitraum beginnt mitten im Modus: Band ab Start; Wasserwerte brauchen keine Zeiträume
        mid = mode_on + timedelta(minutes=20)
        assert c.get("/api/water/markers", params={"start": ms(mid), "end": ms(wc + timedelta(hours=1))}).json()["periods"] == [[ms(mid), ms(mode_off)]]
        d = c.get("/api/water/markers", params={"start": ms(wc - timedelta(days=30)), "end": ms(wc), "periods": False}).json()
        assert d["periods"] == [] and len(d["changes"]) == 5  # wöchentlich: gestern und 4 Wochen davor
        assert c.get("/api/water/markers", params={"start": 10, "end": 5}).status_code == 400

        # Modus läuft noch: Band bis jetzt
        store = get_controls().store
        from datetime import datetime

        now = datetime.now(timezone.utc)
        store.events.append({"t": ms(now - timedelta(minutes=10)), "device": "waterchange", "on": True, "source": "app"})
        p = c.get("/api/water/markers", params={"start": ms(now - timedelta(hours=1)), "end": ms(now + timedelta(hours=1))}).json()["periods"]
        assert len(p) == 1 and p[0][0] == ms(now - timedelta(minutes=10)) and abs(p[0][1] - ms(datetime.now(timezone.utc))) < 5000

        # Schaltprotokoll nicht erreichbar: Wechsel trotzdem, nur ohne Band
        async def kaputt(*a, **k):
            raise RuntimeError("InfluxDB weg")
        monkeypatch.setattr(store, "query", kaputt)
        d = c.get("/api/water/markers", params={"start": ms(wc - timedelta(days=1)), "end": ms(wc + timedelta(hours=6))}).json()
        assert d["periods"] == [] and len(d["changes"]) == 1


def test_demo_temperatur_sinkt_beim_wasserwechsel(make_config):
    from datetime import timedelta, timezone

    make_config()
    from app.db import demo_water_change_times
    from app.temperature import DemoProvider

    wc = demo_water_change_times()[0].replace(tzinfo=timezone.utc)
    pts = dict(DemoProvider().series(wc - timedelta(hours=2), wc + timedelta(hours=2), 300))
    t = int(wc.timestamp() * 1000)
    assert pts[t] < DemoProvider._value(t / 1000) - 0.5  # kurz vor Ende des Modus deutlich kühler
    assert pts[t - 2 * 3600_000] == round(DemoProvider._value(t / 1000 - 7200), 2)  # vorher unverändert

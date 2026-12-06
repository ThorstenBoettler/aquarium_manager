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

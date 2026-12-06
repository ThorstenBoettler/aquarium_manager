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

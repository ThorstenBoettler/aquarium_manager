from datetime import datetime, timedelta, timezone

import pytest

from app.prices import demo_price, price_at
from app.temperature import window_seconds


def test_preis_zum_zeitpunkt():
    steps = [(1000, 0.30), (2000, 0.40), (3000, 0.25)]
    assert price_at(steps, 500, 0.35) == 0.35  # vor dem ersten Wert: fester Preis
    assert price_at(steps, 1000, 0.35) == 0.30
    assert price_at(steps, 2500, 0.35) == 0.40
    assert price_at(steps, 9999, None) == 0.25
    assert price_at([], 1000, None) is None
    assert price_at(steps, 2500, None, times=[s[0] for s in steps]) == 0.40


def test_demo_preis_plausibel():
    values = [demo_price(h * 3_600_000) for h in range(24)]
    assert all(0.17 < v < 0.37 for v in values)
    assert len(set(values)) > 10  # ändert sich stündlich


@pytest.mark.parametrize("span, expected", [
    (timedelta(hours=1), 60),
    (timedelta(hours=6), 60),
    (timedelta(hours=24), 300),
    (timedelta(days=7), 1800),
    (timedelta(days=30), 7200),
    (timedelta(days=366), 86400),
    (timedelta(days=1000), 86400),
])
def test_fenstergroesse(span, expected):
    stop = datetime(2026, 6, 1, tzinfo=timezone.utc)
    assert window_seconds(stop - span, stop) == expected

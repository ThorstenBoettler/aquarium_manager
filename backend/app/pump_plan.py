"""Pumpenplan: Soll-Drehzahl (in %) zu einer Uhrzeit. Reine Logik ohne I/O, Zeiten lokal und ohne Zeitzone."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

LOOKBACK_DAYS = 7  # so weit zurück wird nach dem zuletzt gültigen Schritt gesucht


def _dt(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, time(int(hhmm[:2]), int(hhmm[3:5])))


def _steps_on(profiles, day: date) -> list[tuple[datetime, int]]:  # noqa: ANN001
    out = []
    for p in profiles:
        if p.enabled and day.weekday() in p.day_list:
            out.extend((_dt(day, s.time), s.percent) for s in p.steps)
    return sorted(out)


def pump_percent(profiles, now: datetime) -> int | None:  # noqa: ANN001
    """Wert des zuletzt erreichten Schritts. Er bleibt über Mitternacht und Tage ohne Plan hinweg gültig."""
    best: tuple[datetime, int] | None = None
    for back in range(LOOKBACK_DAYS + 1):
        for dt, pct in _steps_on(profiles, now.date() - timedelta(days=back)):
            if dt <= now and (best is None or dt >= best[0]):
                best = (dt, pct)
        if best:
            break
    return best[1] if best else None


def next_pump_change(profiles, now: datetime) -> tuple[datetime, int] | None:  # noqa: ANN001
    """Nächster Schritt, der die Drehzahl tatsächlich ändert."""
    current = pump_percent(profiles, now)
    for ahead in range(LOOKBACK_DAYS + 1):
        for dt, pct in _steps_on(profiles, now.date() + timedelta(days=ahead)):
            if dt > now and pct != current:
                return dt, pct
    return None


def day_curve(profiles, now: datetime) -> list[list[int]]:  # noqa: ANN001
    """Treppenkurve des heutigen Tages als [Minute, Prozent]; beginnt bei 0 Uhr mit dem dann geltenden Wert."""
    day = now.date()
    start = pump_percent(profiles, datetime.combine(day, time(0, 0)))
    steps = [(dt.hour * 60 + dt.minute, pct) for dt, pct in _steps_on(profiles, day)]
    pts: list[list[int]] = []
    if start is not None:
        pts.append([0, start])
    pts.extend([m, p] for m, p in steps if not (m == 0 and pts))
    if pts:
        pts.append([1440, pts[-1][1]])
    return pts

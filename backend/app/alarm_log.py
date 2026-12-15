"""Alarm-Historie (2.26.0): Start und Ende der Alarme, für die Bänder im Temperaturverlauf.

Der Benachrichtigungsdienst ruft jede Minute `record()` mit der aktuellen Lage auf, unabhängig davon, ob Push abonniert
oder für die Art eingeschaltet ist. Es gilt also genau die Alarmlogik der Push-Meldungen (Grenzwerte, Hysterese,
Wartezeit bei Verbindungsausfällen, Pause beim Wasserwechsel). Gespeichert wird ein Abschnitt je Alarm und Stufe:
wechselt die Temperatur von „knapp außerhalb“ in den Alarmbereich, endet der eine Abschnitt und der nächste beginnt."""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select

from .config import get_config
from .db import AlarmPeriod, session, utcnow

log = logging.getLogger("aquarium.alarm_log")

# Welche Push-Alarme ins Diagramm kommen, und als was: temp = Temperatur (rot), sonst Störung (grau).
# Nicht dabei: Wasserwerte (gelten über Wochen), Wasserwechsel-Modus zu lange und Fütterung hängt (Modus-Hinweise),
# Sicherung und Hintergrundaufgaben (betreffen nur die App selbst).
KINDS = {"temp": "temp", "temp:stale": "sensor", "temp:sensor": "sensor", "temp:link": "connection",
         "down:influx": "connection", "down:iobroker": "connection",
         "failsafe": "heating", "heating:no_data": "heating", "heating:runtime": "heating"}
GAP_S = 5 * 60   # so lange kein Durchlauf (App aus, Dienst hing): Ende eines vorbeigegangenen Alarms = zuletzt gesehen
MAX_ROWS = 2000  # je Abfrage


@dataclass
class Seen:
    """Ein gerade bestehender Alarm. `since` (epoch s) = tatsächlicher Beginn, wenn bekannt (z. B. Beginn eines
    Verbindungsausfalls, letzter Messwert vor dem Sensor-Timeout); sonst beginnt der Abschnitt jetzt."""
    level: int = 1
    dir: str | None = None
    value: float | None = None
    since: float | None = None


def _dt(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc).replace(tzinfo=None)


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _peak(old: float | None, value: float | None, direction: str | None) -> float | None:
    if value is None:
        return old
    if old is None:
        return value
    return min(old, value) if direction == "low" else max(old, value)


def record(seen: dict[str, Seen], unknown: set[str], now: float, pause: float | None = None) -> None:
    """Lage eines Durchlaufs festhalten.

    `seen` = bestehende Alarme (andere Schlüssel als in KINDS werden ignoriert), `unknown` = Zustand gerade unbekannt
    (offener Abschnitt läuft weiter, wie beim Push keine falsche Entwarnung). `pause` = Temperaturalarm ruht wegen des
    Wasserwechsels, ab diesem Zeitpunkt (epoch s, Start des Modus): ein laufender Temperaturalarm endet dort, damit kein
    Alarm über der Zeit liegt, in der der Fühler Luft misst; danach beginnt ggf. ein neuer."""
    seen = {k: v for k, v in seen.items() if k in KINDS}
    if pause is not None:
        seen.pop("temp", None)
    now_dt = _dt(now)
    with session() as s:
        rows: dict[str, AlarmPeriod] = {}
        for r in s.scalars(select(AlarmPeriod).where(AlarmPeriod.end.is_(None)).order_by(AlarmPeriod.start)):
            if r.key in rows:  # doppelt offen (sollte nicht vorkommen): den älteren schließen
                old = rows[r.key]
                old.end, old.ended = max(old.start, min(r.start, old.last_seen)), "clear"
            rows[r.key] = r
        starts: dict[str, datetime] = {}  # Stufenwechsel: der neue Abschnitt beginnt, wo der alte endet
        for key, r in rows.items():
            stale = now - r.last_seen.replace(tzinfo=timezone.utc).timestamp() > GAP_S
            a = seen.get(key)
            if key == "temp" and pause is not None:
                end = r.last_seen if stale else min(now_dt, max(r.start, _dt(pause)))
                r.end, r.ended = end, "pause"
            elif a is not None and (a.level, a.dir) == (r.level, r.dir):
                r.last_seen = now_dt  # besteht weiter (auch nach einem Neustart)
                r.peak = _peak(r.peak, a.value, r.dir)
                del seen[key]
            elif a is not None:
                r.end, r.ended = (r.last_seen, "restart") if stale else (now_dt, "change")
                if not stale:
                    starts[key] = now_dt
            elif key in unknown:
                r.last_seen = now_dt
            else:
                r.end, r.ended = (r.last_seen, "restart") if stale else (now_dt, "clear")
        s.flush()
        for key, a in seen.items():
            start = starts.get(key)
            if start is None:
                start = _dt(a.since) if a.since and a.since < now else now_dt
                last_end = s.scalar(select(func.max(AlarmPeriod.end)).where(AlarmPeriod.key == key))
                if last_end and start < last_end:
                    start = min(last_end, now_dt)  # nicht in einen vorigen Abschnitt hineinreichen
            s.add(AlarmPeriod(key=key, level=a.level, dir=a.dir, start=start, last_seen=now_dt, peak=a.value))


def periods(start: datetime, stop: datetime, now: datetime | None = None) -> list[dict]:
    """Abschnitte, die den Zeitraum berühren (UTC). Laufende enden „jetzt“ (`running`); hat der Dienst einen offenen
    Abschnitt länger nicht gesehen (hängt oder lief nicht), endet er beim letzten Sehen."""
    now = (now or utcnow()).replace(tzinfo=None)
    a, b = start.astimezone(timezone.utc).replace(tzinfo=None), stop.astimezone(timezone.utc).replace(tzinfo=None)
    with session() as s:
        rows = s.scalars(select(AlarmPeriod).where(AlarmPeriod.start < b, or_(AlarmPeriod.end.is_(None), AlarmPeriod.end > a))
                         .order_by(AlarmPeriod.start).limit(MAX_ROWS)).all()
    out = []
    for r in rows:
        running = r.end is None and (now - r.last_seen).total_seconds() <= GAP_S
        end = r.end or (now if running else r.last_seen)
        out.append({"id": r.id, "key": r.key, "kind": KINDS.get(r.key, "other"), "level": r.level, "dir": r.dir,
                    "start": _ms(r.start), "end": _ms(max(end, r.start)), "running": running,
                    "peak": round(r.peak, 2) if r.peak is not None else None, "ended": r.ended})
    return out


# ---------------------------------------------------------------- Demo
def demo_cold_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Demo: Heizstab vor drei Tagen nachts ausgefallen (UTC ohne Zeitzone), 01:30 bis 04:00 UTC. Der
    Temperaturverlauf der Demo sinkt in dieser Zeit (temperature.DemoProvider), die Alarm-Historie passt dazu."""
    day = (now or utcnow()).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=3)
    return day + timedelta(hours=1, minutes=30), day + timedelta(hours=4)


def demo_outage(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Demo: ioBroker vor fünf Tagen nachmittags 27 Minuten nicht erreichbar (UTC ohne Zeitzone)."""
    day = (now or utcnow()).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=5)
    return day + timedelta(hours=14, minutes=5), day + timedelta(hours=14, minutes=32)


def demo_sensor_outage(now: datetime | None = None) -> tuple[datetime, datetime]:
    """Demo: Temperatursensor (Shelly) vor zwei Tagen vormittags 25 Minuten offline (UTC ohne Zeitzone)."""
    day = (now or utcnow()).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=2)
    return day + timedelta(hours=10, minutes=15), day + timedelta(hours=10, minutes=40)


def seed_demo(now: datetime | None = None) -> None:
    """Demo: Alarm-Historie passend zum Demo-Temperaturverlauf, berechnet mit derselben Logik wie im Betrieb."""
    from .notifier import temp_level
    from .temperature import DemoProvider

    cfg = get_config()
    lim, hyst = cfg.temperature_limits, cfg.notifications.hysteresis_c
    a, b = demo_cold_window(now)
    cold = ((a.replace(tzinfo=timezone.utc).timestamp(), b.replace(tzinfo=timezone.utc).timestamp()),)
    rows: list[AlarmPeriod] = []
    level, cur = 0, None
    t = math.floor(cold[0][0] - 600)
    while t <= cold[0][1] + 4 * 3600:
        v = DemoProvider._value(t, (), cold)
        level = temp_level(v, lim, level, hyst)
        direction = "low" if v < (lim.min + lim.max) / 2 else "high"
        if cur is not None and (level, direction) != (cur.level, cur.dir):
            cur.end, cur.last_seen, cur.ended = _dt(t), _dt(t), "change" if level else "clear"
            cur = None
        if level and cur is None:
            cur = AlarmPeriod(key="temp", level=level, dir=direction, start=_dt(t), last_seen=_dt(t), peak=v)
            rows.append(cur)
        elif cur is not None:
            cur.peak = _peak(cur.peak, v, direction)
        t += 60
    if cur is not None:
        cur.end, cur.ended = cur.last_seen, "clear"
    o1, o2 = demo_outage(now)
    rows.append(AlarmPeriod(key="down:iobroker", level=1, start=o1, end=o2, last_seen=o2, ended="clear"))
    s1, s2 = demo_sensor_outage(now)
    rows.append(AlarmPeriod(key="temp:sensor", level=2, dir="offline", start=s1, end=s2, last_seen=s2, ended="clear"))
    for r in rows:
        r.peak = round(r.peak, 2) if r.peak is not None else None
    with session() as s:
        s.add_all(rows)

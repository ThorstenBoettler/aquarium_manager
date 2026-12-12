"""Push-Alarme: Temperatur mit Hysterese, Sensor-Timeout, Verbindungsausfälle, Entwarnung und Wiederholungen."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.config import TemperatureLimits


class FakeProvider:
    """Letzter Messwert `value`, `age_s` Sekunden alt (bezogen auf die gefälschte Uhr des Tests)."""

    def __init__(self, clock: list[float]) -> None:
        self.clock = clock
        self.value: float | None = 25.5
        self.age_s = 0

    def last(self):  # noqa: ANN201
        if self.value is None:
            return None
        return int((self.clock[0] - self.age_s) * 1000), self.value


@pytest.fixture
def env(make_config, monkeypatch):  # noqa: ANN001, ANN201
    make_config({"notifications": {"repeat_hours": 6, "connection_after_min": 10, "hysteresis_c": 0.3},
                 "temperature_limits": {"min": 24.0, "max": 27.0, "warn_margin": 0.5, "stale_after_min": 15}})
    from app import api_water, notifier, push, temperature

    clock = [1_000_000.0]
    prov = FakeProvider(clock)
    ctl = SimpleNamespace(io_ok=True, updated=clock[0], wc_active=False, wc_changed=None)
    sent: list[tuple[str, str, str]] = []

    async def send_all(title, body, tag="aquarium", url="/", **_):  # noqa: ANN001, ANN202
        title, body = (x() if callable(x) else x for x in (title, body))  # Texte je Empfängersprache
        sent.append((tag, title, body))
        return 1

    async def reminders():  # noqa: ANN202
        return {"alerts": [], "items": []}

    monkeypatch.setattr(temperature, "get_provider", lambda: prov)
    monkeypatch.setattr(notifier, "get_controls", lambda: ctl)
    monkeypatch.setattr(push, "subscription_count", lambda *a, **k: 1)
    monkeypatch.setattr(push, "send_all", send_all)
    monkeypatch.setattr(api_water, "reminders", reminders)
    n = notifier.Notifier()

    async def nothing() -> None:
        return None

    n.maintenance_due = nothing  # type: ignore[method-assign]
    n.digest = nothing  # type: ignore[method-assign]
    monkeypatch.setattr(notifier.time, "time", lambda: clock[0])

    def run(advance_s: float = 60) -> list[tuple[str, str, str]]:
        clock[0] += advance_s
        before = len(sent)
        asyncio.run(n.tick())
        return sent[before:]

    def last_fail():  # noqa: ANN202
        raise ConnectionError("influx weg")

    return SimpleNamespace(n=n, prov=prov, ctl=ctl, run=run, sent=sent, last_fail=last_fail, clock=clock)


def tags(msgs):  # noqa: ANN001, ANN201
    return [m[0] for m in msgs]


def test_temp_level_hysteresis():
    from app.notifier import temp_level

    lim = TemperatureLimits(min=24, max=27, warn_margin=0.5)
    assert temp_level(26.9, lim, 0, 0.3) == 0
    assert temp_level(27.1, lim, 0, 0.3) == 1
    assert temp_level(27.6, lim, 0, 0.3) == 2
    assert temp_level(27.4, lim, 2, 0.3) == 2   # noch nicht 0,3 unter der Alarmschwelle
    assert temp_level(27.1, lim, 2, 0.3) == 1
    assert temp_level(26.8, lim, 1, 0.3) == 1   # knapp innerhalb: Warnung bleibt
    assert temp_level(26.6, lim, 1, 0.3) == 0
    assert temp_level(23.8, lim, 0, 0.3) == 1   # zu kalt
    assert temp_level(24.2, lim, 1, 0.3) == 1
    assert temp_level(24.4, lim, 1, 0.3) == 0
    assert temp_level(24.4, lim, 2, 0.3) == 0


def test_temperature_alarm_escalation_and_all_clear(env):  # noqa: ANN001
    assert env.run() == []
    env.prov.value = 27.2
    msgs = env.run()
    assert tags(msgs) == ["temp"] and "knapp" in msgs[0][1]
    assert env.run() == []                       # keine Wiederholung innerhalb repeat_hours
    env.prov.value = 27.8
    msgs = env.run()
    assert tags(msgs) == ["temp"] and "Alarm" in msgs[0][1]   # Verschärfung sofort
    env.prov.value = 27.2
    assert env.run() == []                       # Entschärfung: still
    env.prov.value = 26.9
    assert env.run() == []                       # Hysterese: noch kein Ende
    env.prov.value = 27.1
    assert env.run() == []                       # Pendeln am Grenzwert: kein neuer Alarm
    env.prov.value = 26.5
    msgs = env.run()
    assert tags(msgs) == ["temp"] and msgs[0][1] == "Temperatur wieder normal"
    assert env.run() == []


def test_repeat_after_hours(env):  # noqa: ANN001
    env.prov.value = 23.0
    assert tags(env.run()) == ["temp"]
    assert env.run(3600) == []
    assert tags(env.run(5 * 3600)) == ["temp"]


def test_sensor_timeout(env):  # noqa: ANN001
    env.prov.age_s = 20 * 60
    msgs = env.run()
    assert tags(msgs) == ["temp:stale"] and "20 Minuten" in msgs[0][2]
    env.prov.age_s = 30
    msgs = env.run()
    assert tags(msgs) == ["temp:stale"] and msgs[0][1] == "Temperaturwerte kommen wieder"


def test_no_readings_at_all(env):  # noqa: ANN001
    env.prov.value = None
    assert tags(env.run()) == ["temp:stale"]


def test_iobroker_down_after_delay_and_back(env):  # noqa: ANN001
    env.ctl.io_ok = False
    assert env.run() == []
    assert env.run(9 * 60) == []
    msgs = env.run(2 * 60)
    assert tags(msgs) == ["down:iobroker"]
    env.ctl.io_ok = True
    msgs = env.run()
    assert tags(msgs) == ["down:iobroker"] and msgs[0][1] == "ioBroker wieder erreichbar"


def test_influx_outage_keeps_temperature_alarm(env):  # noqa: ANN001
    env.prov.value = 28.0
    assert tags(env.run()) == ["temp"]
    good_last = env.prov.last
    env.prov.last = env.last_fail
    assert env.run() == []                       # keine falsche Entwarnung
    assert tags(env.run(11 * 60)) == ["down:influx"]
    env.prov.last = good_last
    msgs = env.run()
    assert tags(msgs) == ["down:influx"] and msgs[0][1] == "InfluxDB wieder erreichbar"
    env.prov.value = 25.0
    assert env.run()[0][1] == "Temperatur wieder normal"


def test_all_clear_can_be_disabled(env):  # noqa: ANN001
    from app.config import get_config

    get_config().notifications.all_clear = False
    env.prov.value = 28.0
    assert tags(env.run()) == ["temp"]
    env.prov.value = 25.0
    assert env.run() == []


def test_disabled_category_sends_nothing(env):  # noqa: ANN001
    from app.config import get_config

    get_config().notifications.temperature = False
    env.prov.value = 28.0
    assert env.run() == []
    env.prov.value = 25.0
    assert env.run() == []


def test_waterchange_pauses_temperature_alarm(env):  # noqa: ANN001
    env.ctl.wc_active = True
    env.prov.value = 21.0                        # Fühler an der Luft
    assert env.run() == []
    env.ctl.wc_active, env.ctl.wc_changed = False, int(env.clock[0] * 1000)  # Modus endet jetzt
    env.prov.value = 23.0                        # frisches Wasser noch kalt
    assert env.run(60) == []
    assert env.run(28 * 60) == []                # Nachlaufzeit (30 Min.) läuft noch
    msgs = env.run(2 * 60)
    assert tags(msgs) == ["temp"] and "Alarm" in msgs[0][1]


def test_waterchange_keeps_running_alarm_without_false_all_clear(env):  # noqa: ANN001
    env.prov.value = 23.6
    assert tags(env.run()) == ["temp"]
    env.ctl.wc_active = True
    env.prov.value = 25.0                        # Luft misst zufällig „normal“
    assert env.run() == []                       # keine Entwarnung
    env.prov.value = 30.0
    assert env.run() == []                       # und keine Verschärfung
    env.ctl.wc_active, env.ctl.wc_changed = False, int(env.clock[0] * 1000)
    env.prov.value = 23.6
    assert env.run(31 * 60) == []                # danach unverändert: schon gemeldet, keine Wiederholung
    env.prov.value = 25.5
    msgs = env.run()
    assert tags(msgs) == ["temp"] and msgs[0][1] == "Temperatur wieder normal"


def _history(env):  # noqa: ANN001, ANN202
    from datetime import datetime, timezone

    from app import alarm_log

    def at(ts: float, aware: bool = True) -> datetime:
        d = datetime.fromtimestamp(ts, timezone.utc)
        return d if aware else d.replace(tzinfo=None)

    now = env.clock[0]
    return [(p["key"], p["level"], p["dir"], p["start"] // 1000, p["end"] // 1000, p["running"], p["ended"])
            for p in alarm_log.periods(at(now - 86400), at(now + 60), now=at(now, False))]


def test_alarm_historie_auch_ohne_push(env, monkeypatch):  # noqa: ANN001
    """Fürs Diagramm wird jeder Alarm festgehalten, auch ohne Push-Abo und bei abgeschalteter Push-Art."""
    from app import push
    from app.config import get_config

    monkeypatch.setattr(push, "subscription_count", lambda *a, **k: 0)
    get_config().notifications.temperature = False
    env.prov.value = 23.0
    assert env.run() == []
    start = env.clock[0]
    env.prov.value = 25.5
    assert env.run() == []
    assert _history(env) == [("temp", 2, "low", int(start), int(env.clock[0]), False, "clear")]


def test_alarm_historie_beim_wasserwechsel_unterbrochen(env):  # noqa: ANN001
    env.prov.value = 23.8
    env.run()
    start = env.clock[0]
    env.run()
    wc = env.clock[0] + 30
    env.ctl.wc_active, env.ctl.wc_changed = True, int(wc * 1000)
    env.prov.value = 21.0                        # Fühler an der Luft
    env.run()
    env.run()
    env.ctl.wc_active, env.ctl.wc_changed = False, int(env.clock[0] * 1000)
    env.prov.value = 23.8
    env.run(10 * 60)                             # Nachlaufzeit: noch kein neuer Alarm
    assert _history(env) == [("temp", 1, "low", int(start), int(wc), False, "pause")]
    env.run(21 * 60)                             # danach immer noch zu kalt: neues Band
    assert _history(env)[1] == ("temp", 1, "low", int(env.clock[0]), int(env.clock[0]), True, None)


def test_waterchange_pause_can_be_disabled(env):  # noqa: ANN001
    from app.config import get_config

    get_config().notifications.waterchange_temp_pause = False
    env.ctl.wc_active = True
    env.prov.value = 21.0
    assert tags(env.run()) == ["temp"]


def test_waterchange_pause_without_grace_period(env):  # noqa: ANN001
    from app.config import get_config

    get_config().notifications.waterchange_temp_after_min = 0
    env.ctl.wc_active = True
    env.prov.value = 21.0
    assert env.run() == []
    env.ctl.wc_active, env.ctl.wc_changed = False, int(env.clock[0] * 1000)
    assert tags(env.run()) == ["temp"]


def test_waterchange_pause_survives_short_iobroker_outage(env):  # noqa: ANN001
    from app.config import get_config

    get_config().notifications.waterchange_temp_after_min = 0
    env.ctl.wc_active = True
    env.prov.value = 21.0
    assert env.run() == []
    env.ctl.wc_last_active = env.clock[0]
    env.ctl.wc_active = None                     # ioBroker kurz weg: Modus unbekannt
    assert env.run() == []
    assert tags(env.run(5 * 60)) == ["temp"]     # nach der Schonfrist wird wieder gemeldet


def test_waterchange_pause_old_mode_end_does_not_pause(env):  # noqa: ANN001
    env.ctl.wc_active, env.ctl.wc_changed = False, int((env.clock[0] - 2 * 3600) * 1000)
    env.prov.value = 21.0
    assert tags(env.run()) == ["temp"]


def test_waterchange_reminder_mentions_pause(env):  # noqa: ANN001
    env.ctl.wc_active, env.ctl.wc_changed = True, int((env.clock[0] - 3 * 3600) * 1000)
    msgs = env.run()
    assert tags(msgs) == ["wc:long"] and "Temperaturalarme pausiert" in msgs[0][2]


def test_alarm_ohne_zustellung_wird_wiederholt(env, monkeypatch):  # noqa: ANN001
    """Erreicht ein Alarm kein Gerät, gilt er nicht als gemeldet: neuer Versuch nach RETRY_S statt nach repeat_hours."""
    from app import notifier, push

    delivered = [0]
    attempts: list[tuple[str, object]] = []

    async def send_all(title, body, tag="aquarium", url="/", **kw):  # noqa: ANN001, ANN003, ANN202
        title, body = (x() if callable(x) else x for x in (title, body))  # Texte je Empfängersprache
        attempts.append((tag, kw.get("urgency")))
        return delivered[0]

    monkeypatch.setattr(push, "send_all", send_all)
    env.prov.value = 28.0
    env.run()
    assert attempts == [("temp", "high")]       # Alarme mit hoher Dringlichkeit
    env.run()
    assert len(attempts) == 1                    # Wartezeit bis zum nächsten Versuch
    delivered[0] = 1
    env.run(notifier.RETRY_S)
    assert len(attempts) == 2
    env.run()
    assert len(attempts) == 2                    # jetzt zugestellt: erst nach repeat_hours wieder


def test_settings_validation(make_config):  # noqa: ANN001
    from pydantic import ValidationError

    from app.config import NotificationsCfg

    assert NotificationsCfg().connection_after_min == 10
    with pytest.raises(ValidationError):
        NotificationsCfg(connection_after_min=0)
    with pytest.raises(ValidationError):
        NotificationsCfg(hysteresis_c=-1)

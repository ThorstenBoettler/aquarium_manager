"""Failsafe: schaltet den Heizstab bei Übertemperatur ab (zusätzliche Absicherung, standardmäßig aus).

Läuft im selben Takt wie die Heizungsregelung (heating.py) und teilt sich mit ihr den Messwert. Ist ein Gerät als
Heizstab der Regelung gewählt, gilt die Abschaltung diesem Gerät (failsafe.device wird dann nicht verwendet)."""
from __future__ import annotations

import asyncio
import logging
import time

from .config import get_config
from .controls import get_controls
from .temperature import get_provider

log = logging.getLogger("aquarium.failsafe")


class Failsafe:
    def __init__(self) -> None:
        self.cfg = get_config().failsafe
        self.tripped = False
        self.reason: str | None = None  # overtemp | no_data
        self.temp: float | None = None
        self.since: int | None = None

    @property
    def device(self) -> str:
        return get_config().failsafe_device()

    def blocks(self, key: str) -> bool:
        return self.cfg.enabled and self.tripped and key == self.device

    def snapshot(self) -> dict:
        c = self.cfg
        return {"enabled": c.enabled, "tripped": self.tripped, "reason": self.reason, "temp": self.temp,
                "max": c.max_temp, "release": c.release_temp, "since": self.since, "device": self.device}

    def _trip(self, reason: str) -> None:
        if not self.tripped:
            log.warning("Sicherheitsabschaltung: %s (Temperatur %s)", reason, self.temp)
            self.since = int(time.time() * 1000)
        self.tripped, self.reason = True, reason

    async def tick(self, last: tuple[int, float] | None | bool = False) -> None:
        """Ein Durchlauf. `last` = schon gelesener Messwert (ts_ms, °C) bzw. None ohne Wert; ohne Angabe wird gelesen."""
        c = self.cfg
        if last is False:
            last = None
            try:
                last = await asyncio.to_thread(get_provider().last)
            except Exception as e:  # noqa: BLE001 - Influx nicht erreichbar = keine Daten
                log.warning("Failsafe: Temperatur nicht lesbar: %s", e)
        age_min = (time.time() - last[0] / 1000) / 60 if last else None
        if last:
            self.temp = round(last[1], 1)
        no_data = bool(c.off_if_no_data_min) and (last is None or age_min > c.off_if_no_data_min)  # type: ignore[operator]

        if last and last[1] >= c.max_temp:
            self._trip("overtemp")
        elif not self.tripped and no_data:
            self._trip("no_data")
        elif self.tripped and last and not no_data and last[1] <= c.release_temp:
            log.info("Sicherheitsabschaltung aufgehoben (%.1f °C)", last[1])
            self.tripped, self.reason, self.since = False, None, None

        if self.tripped:
            ctl = get_controls()
            dev = self.device
            if ctl.on.get(dev) is True:
                try:
                    await ctl.set_device(dev, False, source="failsafe")
                except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
                    log.error("Failsafe konnte %s nicht ausschalten: %s", dev, e)


_failsafe: Failsafe | None = None


def get_failsafe() -> Failsafe:
    global _failsafe
    if _failsafe is None:
        _failsafe = Failsafe()
    return _failsafe

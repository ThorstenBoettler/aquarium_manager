"""Failsafe: schaltet den Heizstab bei Übertemperatur ab (zusätzliche Absicherung, standardmäßig aus)."""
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

    def blocks(self, key: str) -> bool:
        return self.cfg.enabled and self.tripped and key == self.cfg.device

    def snapshot(self) -> dict:
        c = self.cfg
        return {"enabled": c.enabled, "tripped": self.tripped, "reason": self.reason, "temp": self.temp,
                "max": c.max_temp, "release": c.release_temp, "since": self.since}

    def _trip(self, reason: str) -> None:
        if not self.tripped:
            log.warning("Sicherheitsabschaltung: %s (Temperatur %s)", reason, self.temp)
            self.since = int(time.time() * 1000)
        self.tripped, self.reason = True, reason

    async def tick(self) -> None:
        c = self.cfg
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
            if ctl.on.get(c.device) is True:
                try:
                    await ctl.set_device(c.device, False, source="failsafe")
                except Exception as e:  # noqa: BLE001 - nächster Durchlauf versucht es erneut
                    log.error("Failsafe konnte %s nicht ausschalten: %s", c.device, e)

    async def run(self) -> None:
        await asyncio.sleep(5)
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Failsafe-Durchlauf fehlgeschlagen")
            await asyncio.sleep(max(5, self.cfg.interval_s))


_failsafe: Failsafe | None = None


def get_failsafe() -> Failsafe:
    global _failsafe
    if _failsafe is None:
        _failsafe = Failsafe()
    return _failsafe

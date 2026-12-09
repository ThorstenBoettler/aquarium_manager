"""Zugriff auf ioBroker über den REST-API-Adapter (Port 8093) – oder Demo-Simulation."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from .config import get_config, get_secrets

log = logging.getLogger("aquarium.iobroker")

State = dict[str, Any]  # {"val": ..., "lc": ms, "ts": ms, "ack": bool}


class Backend(Protocol):
    async def get_many(self, ids: list[str]) -> tuple[dict[str, State | None], bool]: ...
    async def set(self, state_id: str, value: Any) -> None: ...


def _path(state_id: str) -> str:
    # IDs enthalten Zeichen wie "#" (Shelly) – müssen kodiert werden
    return f"/v1/state/{quote(state_id, safe='')}"


class IoBroker:
    def __init__(self) -> None:
        cfg = get_config().iobroker
        sec = get_secrets()
        auth = (sec.iobroker_user, sec.iobroker_pass) if sec.iobroker_user else None
        self.client = httpx.AsyncClient(base_url=cfg.url.rstrip("/"), timeout=cfg.timeout_s, auth=auth)

    async def _get(self, state_id: str) -> State | None:
        r = await self.client.get(_path(state_id))
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    async def get_many(self, ids: list[str]) -> tuple[dict[str, State | None], bool]:
        results = await asyncio.gather(*(self._get(i) for i in ids), return_exceptions=True)
        out: dict[str, State | None] = {}
        reachable = False
        for state_id, res in zip(ids, results, strict=True):
            if isinstance(res, Exception):
                if not isinstance(res, (httpx.HTTPError, ValueError)):  # ValueError: Antwort ist kein JSON
                    raise res
                log.warning("ioBroker: %s nicht lesbar: %s", state_id, res)
                out[state_id] = None
            else:
                reachable = True
                out[state_id] = res
        return out, reachable

    async def set(self, state_id: str, value: Any) -> None:
        r = await self.client.patch(_path(state_id), json={"val": value, "ack": False})
        if r.status_code in (404, 405):  # Fallback für ältere Adapter-Versionen
            r = await self.client.get(_path(state_id), params={"value": str(value).lower()})
        r.raise_for_status()


class DemoIoBroker:
    """Simuliert Shellys, Pumpe und Fütterung im Speicher."""

    FEED_SECONDS = 600

    def __init__(self) -> None:
        cfg = get_config()
        now = time.time()
        self.values: dict[str, Any] = {}
        self.changed: dict[str, float] = {}
        hour = time.localtime().tm_hour
        for key, dev in cfg.devices.items():
            on = {"heater": False, "light": 8 <= hour < 21}.get(key, True)
            self.values[dev.switch_id] = on
            self.changed[dev.switch_id] = now - 3 * 3600
        assert cfg.pump and cfg.feeding
        self.pump_id = cfg.pump.speed_id
        self.values[self.pump_id] = 60
        self.changed[self.pump_id] = now - 3600
        self.feed = cfg.feeding
        self.wc = cfg.waterchange
        if self.wc:
            self.values[self.wc.active_id] = False
            self.changed[self.wc.active_id] = now - 7200
        self.feed_started: float | None = None

    def _feed_remaining(self) -> int:
        if self.feed_started is None:
            return 0
        return max(0, int(self.FEED_SECONDS - (time.time() - self.feed_started)))

    async def get_many(self, ids: list[str]) -> tuple[dict[str, State | None], bool]:
        out: dict[str, State | None] = {}
        for i in ids:
            if i == self.feed.active_id:
                val: Any = self._feed_remaining() > 0
            elif i == self.feed.remaining_id:
                val = self._feed_remaining()
            elif i == self.feed.trigger_id:
                val = self._feed_remaining() > 0
            elif i == "demo.price.electricity":
                from .prices import demo_price

                val = demo_price(int(time.time() * 1000))
            elif self.wc and i == self.wc.trigger_id:
                val = self.values.get(self.wc.active_id, False)
            else:
                val = self.values.get(i)
            out[i] = {"val": val, "lc": int(self.changed.get(i, time.time()) * 1000), "ack": True}
        return out, True

    async def set(self, state_id: str, value: Any) -> None:
        if state_id == self.feed.trigger_id:
            self.feed_started = time.time() if value else None
            self.changed[self.feed.active_id] = time.time()
            return
        if self.wc and state_id == self.wc.trigger_id:
            state_id = self.wc.active_id
        self.values[state_id] = value
        self.changed[state_id] = time.time()

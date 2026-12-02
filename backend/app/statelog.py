"""Von ioBroker geloggte Schaltzustände (InfluxDB): füllt Lücken im Schaltprotokoll, wenn die App nicht lief."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from .config import get_config
from .controls import get_controls

log = logging.getLogger("aquarium.statelog")
MATCH_S = 90          # Statuswechsel innerhalb dieser Zeit zu einem App-Ereignis gelten als bereits protokolliert
BACKFILL_DAYS = 14
INTERVAL_H = 6


def extract_transitions(before: bool | None, values: list[tuple[int, int]]) -> list[tuple[int, bool]]:
    """Aus einer (ggf. regelmäßig wiederholten) Wertereihe nur die Zustandswechsel herausziehen."""
    out: list[tuple[int, bool]] = []
    prev = before
    for t, v in values:
        on = bool(v)
        if on != prev:
            out.append((t, on))
            prev = on
    return out


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _query(key: str, start: datetime, stop: datetime) -> tuple[bool | None, list[tuple[int, int]]]:
    from .influx import get_client, meter_flux

    m = get_config().devices[key].state
    assert m
    api = get_client().query_api()
    flux_before = meter_flux(m, "-400d", _ts(start)) + '|> toInt() |> sort(columns: ["_time"]) |> last()'
    before = None
    for table in api.query(flux_before):
        for rec in table.records:
            before = bool(rec.get_value())
    flux = meter_flux(m, _ts(start), _ts(stop)) + '|> toInt() |> sort(columns: ["_time"]) |> keep(columns: ["_time", "_value"])'
    values = [(int(r.get_time().timestamp() * 1000), int(r.get_value())) for t in api.query(flux) for r in t.records]
    return before, values


async def transitions(key: str, start: datetime, stop: datetime) -> tuple[bool | None, list[tuple[int, bool]]]:
    before, values = await asyncio.to_thread(_query, key, start, stop)
    return before, extract_transitions(before, values)


def has_state(key: str) -> bool:
    cfg = get_config()
    return (not cfg.app.demo) and key in cfg.devices and cfg.devices[key].state is not None


async def backfill() -> int:
    """Trägt Zustandswechsel aus dem ioBroker-Log nach, zu denen die App kein Ereignis kennt. Gibt die Anzahl zurück."""
    ctl = get_controls()
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=BACKFILL_DAYS)
    written = 0
    for key in ctl.cfg.devices:
        if not has_state(key):
            continue
        try:
            _, trans = await transitions(key, start, now)
            known = await ctl.store.query(start, now, key)
        except Exception as e:  # noqa: BLE001
            log.warning("ioBroker-Log für %s nicht lesbar: %s", key, e)
            continue
        times = [e["t"] for e in known]
        for t, on in trans:
            if any(abs(t - k) <= MATCH_S * 1000 for k in times):
                continue
            await ctl.store.write({"t": t, "device": key, "on": on, "source": "iobroker"})
            times.append(t)
            written += 1
    if written:
        log.info("Schaltprotokoll: %d Zustandswechsel aus dem ioBroker-Log nachgetragen", written)
    return written


async def run() -> None:
    await asyncio.sleep(25)
    while True:
        try:
            await backfill()
        except Exception:  # noqa: BLE001
            log.exception("Nachtragen aus dem ioBroker-Log fehlgeschlagen")
        await asyncio.sleep(INTERVAL_H * 3600)

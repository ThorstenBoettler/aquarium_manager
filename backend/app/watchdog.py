"""Lebenszeichen: Wann liefen die Hintergrundaufgaben zuletzt, und Meldung an einen externen Wächter.

Jede Hintergrundaufgabe ruft nach jedem Durchlauf `beat(name)`. `status()` prüft, ob jede innerhalb ihrer Frist lief;
`/api/health` liefert das (503, wenn eine hängt), der Notifier meldet es per Push, und `run()` schickt nur dann ein
Lebenszeichen nach außen, wenn alles läuft. Stürzt die App ab, hängt sie oder ist der Rechner aus, bleibt das
Lebenszeichen aus und der externe Wächter (healthchecks.io, Uptime Kuma, ioBroker-Skript …) schlägt Alarm.
"""
from __future__ import annotations

import asyncio
import logging
import time

import httpx

from .config import get_config

log = logging.getLogger("aquarium.watchdog")

STARTUP_GRACE_S = 120  # so lange nach dem Start gilt eine Aufgabe ohne Durchlauf noch nicht als hängend
_started = time.monotonic()
_beats: dict[str, float] = {}
last_ping: dict = {"time": None, "ok": None, "error": None}  # für Einstellungen → System


def _limits() -> dict[str, float]:
    """Längste erlaubte Zeit (s) seit dem letzten Durchlauf je Aufgabe: ein Vielfaches des Takts, mindestens 2 Min."""
    cfg = get_config()
    heat = min(cfg.heating.interval_s, cfg.failsafe.interval_s if cfg.failsafe.enabled else 300)
    return {
        "polling": max(120, 6 * cfg.iobroker.poll_interval_s),
        "scheduler": max(120, 4 * cfg.scheduler.interval_s),
        "heating": max(120, 4 * heat),
        "notifier": 300,
        "supplies": 300,
        "backup": 300,
        "sensor": 120,  # Sensorüberwachung, Takt 30 s (läuft auch ohne eingerichtete Überwachung)
        "whatsapp": 120,  # WhatsApp-Versand, Takt 2 s (läuft auch, wenn WhatsApp aus ist)
        "labcom": 180,    # Wasserwerte aus LabCom, Takt 5 s, ein Abruf dauert höchstens 60 s (läuft auch ohne LabCom)
    }


def beat(name: str) -> None:
    _beats[name] = time.monotonic()


def reset() -> None:
    """Neuer Start (auch in Tests): alle Zeiten vergessen."""
    global _started
    _started = time.monotonic()
    _beats.clear()


def status() -> dict:
    now = time.monotonic()
    uptime = now - _started
    tasks = {}
    for name, limit in _limits().items():
        at = _beats.get(name)
        age = now - at if at is not None else None
        ok = age <= limit if age is not None else uptime <= limit + STARTUP_GRACE_S
        tasks[name] = {"age_s": int(age) if age is not None else None, "limit_s": int(limit), "ok": ok}
    return {"ok": all(t["ok"] for t in tasks.values()), "uptime_s": int(uptime), "tasks": tasks}


def stuck() -> list[str]:
    return [name for name, t in status()["tasks"].items() if not t["ok"]]


async def ping() -> None:
    """Ein Lebenszeichen senden (Adresse aufrufen und/oder Uhrzeit in den ioBroker-Datenpunkt schreiben)."""
    hb = get_config().heartbeat
    errors = []
    if hb.url:
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
                r = await client.get(hb.url)
                r.raise_for_status()
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}"[:200])
    if hb.iobroker_state:
        from .controls import get_controls

        try:
            await get_controls().io.set(hb.iobroker_state, int(time.time() * 1000))
        except Exception as e:
            errors.append(f"ioBroker: {type(e).__name__}: {e}"[:200])
    last_ping.update(time=int(time.time() * 1000), ok=not errors, error="; ".join(errors) or None)
    if errors:
        log.warning("Lebenszeichen nicht gesendet: %s", "; ".join(errors))


async def run() -> None:
    await asyncio.sleep(30)  # erst die anderen Aufgaben anlaufen lassen
    while True:
        hb = get_config().heartbeat
        try:
            if hb.url or hb.iobroker_state:
                bad = stuck()
                if bad:
                    # Kein Lebenszeichen: Der Wächter soll merken, dass etwas nicht stimmt
                    log.warning("Kein Lebenszeichen, Hintergrundaufgaben hängen: %s", ", ".join(bad))
                    last_ping.update(time=int(time.time() * 1000), ok=False, error="hängt: " + ", ".join(bad))
                else:
                    await ping()
        except Exception:
            log.exception("Lebenszeichen fehlgeschlagen")
        await asyncio.sleep(hb.interval_s)

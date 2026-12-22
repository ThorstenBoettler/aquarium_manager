from __future__ import annotations
from . import i18n
from .i18n import _

import asyncio
import logging
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse

from . import api_alarms, api_control, api_costs, api_export, api_heating, api_journal, api_stock, api_users, api_maintenance, api_supplies, api_power, api_pump, api_push, api_scenes, api_schedules, api_settings, api_vacation, api_water, auth, units
from .db import get_setting, init_db, set_setting
from .heating import get_heating
from .sensor_watch import get_watch
from .notifier import get_notifier, temp_alarm_pause
from .schedules import get_scheduler
from .controls import get_controls
from .config import get_config, get_secrets
from .temperature import PRESETS, Reading, current, get_provider, window_seconds

log = logging.getLogger("aquarium")
@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    i18n.set_lang(get_setting("language"))
    auth.signing_secret()  # Secret Key prüfen bzw. erzeugen, bevor das erste Token signiert wird
    if get_secrets().pin_hash:
        log.warning("AQUARIUM_PIN_HASH wird seit 2.0.0 nicht mehr verwendet (Anmeldung mit Benutzerkonten) "
                    "und kann aus aquarium.env entfernt werden")
    ctl, sched = get_controls(), get_scheduler()
    from . import modes

    modes.load()  # gemerkte Gerätezustände von Wasserwechsel/Fütterung (überstehen einen Neustart)

    def on_change(key: str, on: bool, source: str, user: str | None = None) -> None:
        sched.note_change(key, on, source)
        modes.note_change(key, on, source, user)  # Wasserwechsel/Fütterung: Geräte aus bzw. zurück
        api_supplies.note_change(key, on, source)  # Fütterung: Futterverbrauch abbuchen

        get_heating().note_change(key, on, source)  # Heizstab von Hand geschaltet: Regelung pausiert

    ctl.on_change = on_change
    from . import scenes

    scenes.refresh_cache()  # laufende Szenen (mit Dauer) überstehen einen Neustart
    ctl.on_pump_change = sched.note_pump_change
    from . import backup, labcom, statelog, water, watchdog, whatsapp

    watchdog.reset()
    tasks = [asyncio.create_task(ctl.poll_loop()), asyncio.create_task(sched.run()), asyncio.create_task(statelog.run()), asyncio.create_task(get_notifier().run()),
             asyncio.create_task(api_supplies.run()),
             asyncio.create_task(get_heating().run()),  # Heizungsregelung und Sicherheitsabschaltung
             asyncio.create_task(get_watch().run()),    # Sensorüberwachung (Direktabfrage am Shelly)
             asyncio.create_task(whatsapp.get_sender().run()),  # WhatsApp-Versand über OpenWA (Warteschlange)
             asyncio.create_task(labcom.get_syncer().run()),    # Wasserwerte aus der LabCom-Cloud
             asyncio.create_task(backup.run()),         # tägliche Sicherung
             asyncio.create_task(water.import_loop()),  # Wasserwerte einmalig aus der InfluxDB übernehmen
             asyncio.create_task(watchdog.run())]       # Lebenszeichen nach außen
    yield
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    from .db import close

    close()


app = FastAPI(title="Aquarium", docs_url=None, openapi_url=None, redoc_url=None, lifespan=lifespan)


# API-Dokumentation nur, wenn eingeschaltet (app.api_docs); sie beschreibt alle Endpunkte und ist ohne Anmeldung lesbar
@app.get("/api/openapi.json", include_in_schema=False)
def openapi_schema():
    if not get_config().app.api_docs:
        raise HTTPException(404)
    return app.openapi()


@app.get("/api/docs", include_in_schema=False)
def api_docs():
    if not get_config().app.api_docs:
        raise HTTPException(404)
    from fastapi.openapi.docs import get_swagger_ui_html

    return get_swagger_ui_html(openapi_url="/api/openapi.json", title="Aquarium – API")


# Antworten komprimieren, wenn der Browser es kann: Die Oberfläche (JavaScript) schrumpft auf etwa ein Viertel,
# was über Mobilfunk oder VPN spürbar ist. Ein Proxy davor, der selbst komprimiert, stört nicht.
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def language_middleware(request: Request, call_next):
    """Das Frontend meldet seine Sprache (X-Lang). Sie gilt für diese Anfrage; angemeldete Benutzer bekommen sie
    gespeichert (auth.token_session), damit Push-Nachrichten in ihrer Sprache kommen. Die Sprache des Servers
    (Hintergrundmeldungen, Geräte ohne Konto) folgt Admins und, ohne Benutzerkonten (auth.mode none), allen."""
    code = i18n.normalize(request.headers.get("x-lang"))
    i18n.set_request_lang(code)
    if code and get_config().auth.mode == "none" and not auth.bearer(request) and i18n.set_lang(code):
        remember_default_lang()
    return await call_next(request)


def remember_default_lang() -> None:
    try:
        set_setting("language", i18n.default_lang())
    except Exception:  # noqa: BLE001 – Sprache ist nicht kritisch
        log.debug("Sprache nicht gespeichert", exc_info=True)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Schutz gegen Einbetten in fremde Seiten (Klick-Täuschung), MIME-Raten und Weitergabe der Adresse."""
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "same-origin")
    h.setdefault("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'self'; object-src 'none'")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    return response

public = APIRouter(prefix="/api")
private = APIRouter(prefix="/api", dependencies=[Depends(auth.guard())])


@public.get("/health")
def health(response: Response):
    """Für Docker, deploy.sh und externe Wächter: 503, sobald eine Hintergrundaufgabe hängt."""
    from . import watchdog

    st = watchdog.status()
    if not st["ok"]:
        response.status_code = 503
    return {"ok": st["ok"], "tasks": {name: t["ok"] for name, t in st["tasks"].items()}}


# ----------------------------------------------------------- Temperatur
def _status(value: float) -> str:
    lim = get_config().temperature_limits
    if lim.min <= value <= lim.max:
        return "ok"
    off = lim.min - value if value < lim.min else value - lim.max
    return "warn" if off <= lim.warn_margin else "alarm"


@private.get("/dashboard")
async def dashboard():
    reading = await current()  # InfluxDB, ersatzweise ioBroker
    return await asyncio.to_thread(_dashboard, reading)


OVERVIEW_CACHE_S = 30
_overview_cache: tuple[float, int, tuple] | None = None


def _overview(prov, now: datetime) -> tuple[float, dict | None, list]:  # noqa: ANN001
    """Trend, Werte der letzten 24 Stunden und Verlauf (5 InfluxDB-Abfragen). Bei der echten InfluxDB für alle
    offenen Übersichten gemeinsam OVERVIEW_CACHE_S zwischengespeichert."""
    global _overview_cache
    from .temperature import InfluxProvider

    cacheable = isinstance(prov, InfluxProvider)
    hit = _overview_cache
    if cacheable and hit is not None and hit[1] == id(prov) and time.monotonic() - hit[0] < OVERVIEW_CACHE_S:
        return hit[2]
    recent = prov.mean(now - timedelta(minutes=15), now + timedelta(minutes=1))
    before = prov.mean(now - timedelta(minutes=80), now - timedelta(minutes=60))
    delta = round(recent - before, 2) if recent is not None and before is not None else 0.0
    result = (delta, prov.stats(now - timedelta(hours=24), now), prov.series(now - timedelta(hours=24), now, 600))
    if cacheable:
        _overview_cache = (time.monotonic(), id(prov), result)
    return result


def _dashboard(reading: Reading) -> dict:
    cfg = get_config()
    lim = cfg.temperature_limits
    now = datetime.now(timezone.utc)
    alerts: list[dict] = []
    temperature = None
    history: list = []
    influx_ok = reading.influx_error is None
    last = reading.point
    sensor = get_watch().snapshot()  # Sensorüberwachung (None = nicht eingerichtet)
    if sensor and sensor["state"] == "fault":
        from .notifier import sensor_text

        title, body = sensor_text(sensor["cause"], sensor["direct"]["value"] if sensor["direct"] else None, sensor["minutes"])
        alerts.append({"level": "alarm", "text": f"{title}: {body}"})
    elif sensor and sensor["link"]:
        from .notifier import link_text

        title, body = link_text(sensor["link"])
        alerts.append({"level": "warn", "text": f"{title}: {body}"})

    if last is None:
        if reading.fault:
            pass  # Hinweis zum Sensorausfall steht schon da
        elif influx_ok:
            alerts.append({"level": "alarm", "text": _("Keine Temperaturdaten gefunden. Bucket, Measurement und Field in der config.yaml prüfen.")})
        else:
            log.error("Temperaturabfrage fehlgeschlagen: %s", reading.influx_error)
            alerts.append({"level": "alarm", "text": _("InfluxDB nicht erreichbar. URL, Token und Netzwerk prüfen.")})
    else:
        ts_ms, value = last
        age_s = max(0, int(now.timestamp() - ts_ms / 1000))
        stale = age_s > lim.stale_after_min * 60 and not reading.fault  # Ausfall: eigener Hinweis
        status = _status(value)
        delta, stats = 0.0, None
        if influx_ok:
            try:
                delta, stats, history = _overview(get_provider(), now)
            except Exception:  # noqa: BLE001 - Dashboard soll nie komplett ausfallen
                log.exception("Temperaturverlauf fehlgeschlagen")
                influx_ok = False
        trend = "rising" if delta >= 0.1 else "falling" if delta <= -0.1 else "steady"
        pause = temp_alarm_pause()  # Wasserwechsel: Fühler an der Luft, Temperaturalarm ruht

        temperature = {
            "value": round(value, 1),
            "time": ts_ms,
            "age_s": age_s,
            "stale": stale,
            "status": status,
            "trend": trend,
            "trend_delta_per_h": delta,
            "limits": {"min": lim.min, "max": lim.max, "target": lim.target},
            "stats_24h": stats,
            "source": reading.source,
            "alarm_pause": pause,
            # Sensorüberwachung; bei einem Ausfall ist `value` der letzte gültige Wert
            "sensor": sensor,
        }

        if reading.source == "iobroker":
            alerts.append({"level": "warn", "text": _("InfluxDB liefert keine aktuellen Werte. Die Temperatur kommt solange direkt aus ioBroker, Verlauf und Statistik fehlen.")})
        elif not influx_ok:
            alerts.append({"level": "alarm", "text": _("InfluxDB nicht erreichbar. URL, Token und Netzwerk prüfen.")})
        if stale:
            alerts.append({"level": "warn", "text": _("Der letzte Messwert ist {n} Minuten alt. Sensor oder ioBroker prüfen.", n=age_s // 60)})
        if pause or reading.fault:
            pass  # Lufttemperatur bzw. ungültiger Wert: kein Temperaturhinweis (die Übersicht zeigt „Alarm pausiert“)
        elif status == "alarm":
            alerts.append({"level": "alarm", "text": _("Temperatur {v:.1f} °C liegt deutlich außerhalb von {lo:g}–{hi:g} °C.", v=units.t(value), lo=round(units.t(lim.min), 1), hi=round(units.t(lim.max), 1))})
        elif status == "warn":
            alerts.append({"level": "warn", "text": _("Temperatur {v:.1f} °C liegt knapp außerhalb von {lo:g}–{hi:g} °C.", v=units.t(value), lo=round(units.t(lim.min), 1), hi=round(units.t(lim.max), 1))})

    return {"temperature": temperature, "history_24h": history, "alerts": alerts, "demo": cfg.app.demo}


@private.get("/temperature/history")
def temperature_history(range: str = "24h", start: datetime | None = None, end: datetime | None = None):
    now = datetime.now(timezone.utc)
    if start:
        stop = end or now
        start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
        stop = stop if stop.tzinfo else stop.replace(tzinfo=timezone.utc)
        if stop <= start:
            raise HTTPException(400, _("Ende muss nach dem Start liegen"))
        if stop - start > timedelta(days=366):
            raise HTTPException(400, _("Zeitraum darf höchstens 366 Tage umfassen"))
    else:
        if range not in PRESETS:
            raise HTTPException(400, _("Unbekannter Bereich. Erlaubt: {r}", r=", ".join(PRESETS)))
        stop, start = now, now - PRESETS[range]

    lim = get_config().temperature_limits
    every = window_seconds(start, stop)
    try:
        prov = get_provider()
        points = prov.series(start, stop, every)
        stats = prov.stats(start, stop)
    except Exception:  # noqa: BLE001
        log.exception("Temperaturverlauf fehlgeschlagen")
        raise HTTPException(502, _("InfluxDB nicht erreichbar"))
    return {
        "start": int(start.timestamp() * 1000),
        "end": int(stop.timestamp() * 1000),
        "window_s": every,
        "limits": {"min": lim.min, "max": lim.max, "target": lim.target},
        "stats": stats,
        "points": points,
    }


app.include_router(public)
app.include_router(api_users.public)
app.include_router(api_users.account)
app.include_router(api_users.admin)
app.include_router(private)
app.include_router(api_control.router)
app.include_router(api_schedules.router)
app.include_router(api_scenes.router)
app.include_router(api_power.router)
app.include_router(api_water.router)
app.include_router(api_alarms.router)
app.include_router(api_maintenance.router)
app.include_router(api_journal.router)
app.include_router(api_stock.router)
app.include_router(api_supplies.router)
app.include_router(api_push.router)
app.include_router(api_pump.router)
app.include_router(api_pump.device)
app.include_router(api_costs.router)
app.include_router(api_export.router)
app.include_router(api_vacation.router)
app.include_router(api_heating.router)
app.include_router(api_settings.router)


# -------------------------------------------- Frontend (statische Dateien)
def static_media_type(path: Path) -> str | None:
    """Content-Type für Frontend-Dateien, None = Starlette rät anhand der Endung.

    Das Manifest muss ``application/manifest+json`` sein (sonst nimmt iOS es nicht an); Pythons
    mimetypes kennt die Endung .webmanifest je nach System nicht und liefert octet-stream.
    """
    if path.suffix == ".webmanifest":
        return "application/manifest+json"
    return None


def _mount_frontend() -> None:
    root = Path(get_config().app.frontend_dir)
    if not root.is_absolute():
        root = (Path(__file__).resolve().parent.parent / root).resolve()
    if not (root / "index.html").exists():
        log.warning("Frontend-Build nicht gefunden unter %s (nur API aktiv)", root)
        return

    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        candidate = (root / path).resolve()
        if path and candidate.is_file() and root in candidate.parents:
            headers = {"Cache-Control": "no-cache"}
            if re.search(r"-[A-Za-z0-9_]{8}\.(js|css)$", candidate.name):  # Dateien mit Hash im Namen
                headers = {"Cache-Control": "public, max-age=31536000, immutable"}
            return FileResponse(candidate, media_type=static_media_type(candidate), headers=headers)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


_mount_frontend()

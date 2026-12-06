from __future__ import annotations
from . import i18n
from .i18n import _

import asyncio
import logging
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import api_control, api_costs, api_maintenance, api_power, api_pump, api_push, api_schedules, api_settings, api_water, auth
from .db import get_setting, init_db, set_setting
from .failsafe import get_failsafe
from .notifier import get_notifier
from .schedules import get_scheduler
from .controls import get_controls
from .config import get_config, get_secrets
from .temperature import PRESETS, get_provider, window_seconds

log = logging.getLogger("aquarium")
@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    i18n.set_lang(get_setting("language"))
    if auth.auth_required():
        auth.signing_secret()  # Secret Key prüfen bzw. erzeugen, bevor das erste Token signiert wird
        if not get_secrets().pin_hash:
            log.warning("auth.mode ist pin, aber AQUARIUM_PIN_HASH fehlt – Anmeldung nicht möglich "
                        "(PIN erzeugen: scripts/hash_pin.py)")
    ctl, sched = get_controls(), get_scheduler()
    ctl.on_change = sched.note_change
    ctl.on_pump_change = sched.note_pump_change
    from . import statelog

    tasks = [asyncio.create_task(ctl.poll_loop()), asyncio.create_task(sched.run()), asyncio.create_task(statelog.run()), asyncio.create_task(get_notifier().run())]
    if get_config().failsafe.enabled:
        if get_config().failsafe.device not in get_config().devices:
            log.error("Failsafe: Gerät %s nicht in devices – Failsafe inaktiv", get_config().failsafe.device)
        else:
            tasks.append(asyncio.create_task(get_failsafe().run()))
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Aquarium", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)


@app.middleware("http")
async def language_middleware(request: Request, call_next):
    """Das Frontend meldet seine Sprache (X-Lang); sie gilt auch für Push- und Hintergrundmeldungen und wird gespeichert."""
    code = request.headers.get("x-lang")
    if code and i18n.set_lang(code):
        try:
            set_setting("language", i18n.get_lang())
        except Exception:  # noqa: BLE001 – Sprache ist nicht kritisch
            log.debug("Sprache nicht gespeichert", exc_info=True)
    return await call_next(request)

public = APIRouter(prefix="/api")
private = APIRouter(prefix="/api", dependencies=[Depends(auth.require_auth)])


# ------------------------------------------------------------------ Auth
class LoginBody(BaseModel):
    pin: str


@public.get("/auth/status")
def auth_status(request: Request):
    return {
        "auth_required": auth.auth_required(),
        "authenticated": auth.is_authenticated(request),
        "title": get_config().app.title,
    }


@public.post("/auth/login")
def login(body: LoginBody, request: Request):
    ip = request.client.host if request.client else "unknown"
    wait = auth.check_lockout(ip)
    if wait:
        raise HTTPException(429, detail=_("Zu viele Versuche. Bitte in {n} Min. erneut versuchen.", n=wait // 60 + 1))
    stored = get_secrets().pin_hash
    if not stored or not auth.verify_pin(body.pin, stored):
        auth.register_failure(ip)
        raise HTTPException(401, detail=_("PIN falsch"))
    auth.clear_failures(ip)
    return {"token": auth.create_token(request.headers.get("user-agent", ""))}


@public.post("/auth/logout")
def logout(request: Request):
    """Widerruft das mitgeschickte Token (dieses Gerät). Ohne gültiges Token passiert nichts."""
    sid = auth.current_session(request) if auth.auth_required() else None
    if sid:
        auth.revoke(sid)
    return {"ok": True}


@private.get("/auth/sessions")
def auth_sessions(request: Request):
    """Angemeldete Geräte (nur bei PIN-Anmeldung, sonst leer)."""
    if not auth.auth_required():
        return []
    return auth.list_sessions(auth.current_session(request))


@private.delete("/auth/sessions/{session_id}")
def revoke_session(session_id: int):
    if auth.revoke_id(session_id) is None:
        raise HTTPException(404, detail=_("Sitzung nicht gefunden"))
    return {"ok": True}


@private.delete("/auth/sessions")
def revoke_sessions(request: Request, keep_current: bool = True):
    """Alle Geräte abmelden – standardmäßig außer dem aufrufenden."""
    keep = auth.current_session(request) if keep_current else None
    return {"revoked": auth.revoke_all(keep)}


@public.get("/health")
def health():
    return {"ok": True}


# ----------------------------------------------------------- Temperatur
def _status(value: float) -> str:
    lim = get_config().temperature_limits
    if lim.min <= value <= lim.max:
        return "ok"
    off = lim.min - value if value < lim.min else value - lim.max
    return "warn" if off <= lim.warn_margin else "alarm"


@private.get("/dashboard")
def dashboard():
    cfg = get_config()
    lim = cfg.temperature_limits
    now = datetime.now(timezone.utc)
    alerts: list[dict] = []
    temperature = None
    history: list = []

    try:
        prov = get_provider()
        last = prov.last()
        if last is None:
            alerts.append({"level": "alarm", "text": _("Keine Temperaturdaten gefunden. Bucket, Measurement und Field in der config.yaml prüfen.")})
        else:
            ts_ms, value = last
            age_s = max(0, int(now.timestamp() - ts_ms / 1000))
            stale = age_s > lim.stale_after_min * 60
            status = _status(value)

            recent = prov.mean(now - timedelta(minutes=15), now + timedelta(minutes=1))
            before = prov.mean(now - timedelta(minutes=80), now - timedelta(minutes=60))
            delta = round(recent - before, 2) if recent is not None and before is not None else 0.0
            trend = "rising" if delta >= 0.1 else "falling" if delta <= -0.1 else "steady"

            temperature = {
                "value": round(value, 1),
                "time": ts_ms,
                "age_s": age_s,
                "stale": stale,
                "status": status,
                "trend": trend,
                "trend_delta_per_h": delta,
                "limits": {"min": lim.min, "max": lim.max, "target": lim.target},
                "stats_24h": prov.stats(now - timedelta(hours=24), now),
            }
            history = prov.series(now - timedelta(hours=24), now, 600)

            if stale:
                alerts.append({"level": "warn", "text": _("Der letzte Messwert ist {n} Minuten alt. Sensor oder ioBroker prüfen.", n=age_s // 60)})
            if status == "alarm":
                alerts.append({"level": "alarm", "text": _("Temperatur {v:.1f} °C liegt deutlich außerhalb von {lo:g}–{hi:g} °C.", v=value, lo=lim.min, hi=lim.max)})
            elif status == "warn":
                alerts.append({"level": "warn", "text": _("Temperatur {v:.1f} °C liegt knapp außerhalb von {lo:g}–{hi:g} °C.", v=value, lo=lim.min, hi=lim.max)})
    except Exception:  # noqa: BLE001 - Dashboard soll nie komplett ausfallen
        log.exception("Temperaturabfrage fehlgeschlagen")
        alerts.append({"level": "alarm", "text": _("InfluxDB nicht erreichbar. URL, Token und Netzwerk prüfen.")})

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
app.include_router(private)
app.include_router(api_control.router)
app.include_router(api_schedules.router)
app.include_router(api_power.router)
app.include_router(api_water.router)
app.include_router(api_maintenance.router)
app.include_router(api_push.router)
app.include_router(api_pump.router)
app.include_router(api_costs.router)
app.include_router(api_settings.router)


# -------------------------------------------- Frontend (statische Dateien)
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
            media = "application/manifest+json" if candidate.suffix == ".webmanifest" else None
            return FileResponse(candidate, media_type=media, headers=headers)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


_mount_frontend()

from __future__ import annotations
from .i18n import _
from . import __version__

import asyncio
import logging
import os
import re
import signal
import time

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from . import auth, backup, features, labcom, units, updates, watchdog, whatsapp
from . import config
from .config import (
    SECTIONS, MeterCfg, build_config, get_config, read_overrides, section_value, valid_overrides, write_override,
    _yaml_path,
)
from .controls import get_controls

log = logging.getLogger("aquarium.settings")
router = APIRouter(prefix="/api", dependencies=[Depends(auth.guard(read="admin", write="admin"))])
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
GERMAN = {"Field required": "Pflichtfeld", "Input should be a valid number": "Zahl erwartet",
          "Input should be a valid string": "Text erwartet", "Input should be a valid boolean": "Ja/Nein erwartet"}


class SectionIn(BaseModel):
    value: dict | None = None


def _errors(e: ValidationError) -> list[str]:
    out = []
    for err in e.errors():
        loc = ".".join(str(x) for x in err["loc"])
        msg = GERMAN.get(err["msg"], err["msg"].replace("Value error, ", ""))
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


def _check(section: str, value: dict | None) -> object:
    if section not in SECTIONS:
        raise HTTPException(404, _("Unbekannter Abschnitt"))
    if value is None and section not in ("pump", "feeding", "waterchange"):
        raise HTTPException(422, _("Dieser Abschnitt darf nicht leer sein."))
    if section == "devices":
        bad = [k for k in (value or {}) if not KEY_RE.match(k)]
        if bad:
            raise HTTPException(422, _("Ungültiger Geräte-Schlüssel: {k} (nur a-z, 0-9 und _, mit Buchstabe beginnen)", k=", ".join(bad)))
    try:
        cand = build_config({**valid_overrides(), section: value})
    except ValidationError as e:
        raise HTTPException(422, detail=_errors(e))
    if cand.heating.device and cand.heating.device not in cand.devices:
        raise HTTPException(422, _("Heizstab: Gerät „{d}“ existiert nicht in den Geräten. Erst die Rolle Heizstab entfernen oder ein anderes Gerät wählen.", d=cand.heating.device))
    if cand.failsafe.enabled and cand.failsafe_device() not in cand.devices:
        raise HTTPException(422, _("failsafe.device: Gerät „{d}“ existiert nicht in den Geräten.", d=cand.failsafe_device()))
    hc, target = cand.heating, cand.temperature_limits.target
    if hc.device and target is None:
        raise HTTPException(422, _("Heizung: Für die Regelung wird eine Solltemperatur gebraucht (Temperatur > Grenzwerte)."))
    if hc.device and cand.failsafe.enabled and target + hc.hysteresis_c >= cand.failsafe.release_temp:  # type: ignore[operator]
        raise HTTPException(422, _("Heizung: Soll plus Schaltabstand ({v:g} °C) muss unter der Freigabe-Temperatur der Sicherheitsabschaltung ({r:g} °C) liegen.",
                                   v=round(units.t(target + hc.hysteresis_c), 2), r=round(units.t(cand.failsafe.release_temp), 2)))
    if cand.failsafe.release_temp >= cand.failsafe.max_temp:
        raise HTTPException(422, _("failsafe: „Freigabe unter“ muss kleiner sein als „Abschalten ab“."))
    wa = cand.openwa
    if section == "openwa" and wa.enabled and not cand.app.demo and not whatsapp.token_for(wa.url):
        other = whatsapp.token_info(wa.url)["other_host"]
        raise HTTPException(422, _("WhatsApp: Für diese Server-Adresse ist noch kein API-Token gespeichert. Bitte den Token eingeben.")
                            if other else _("WhatsApp: Bitte den API-Token eingeben."))
    if section == "labcom" and cand.labcom.enabled and not labcom.get_token():
        raise HTTPException(422, _("LabCom: Bitte den API-Token eingeben."))
    return cand


# Felder in Neustart-Abschnitten, die trotzdem sofort gelten (z. B. Haken „Beim Wasserwechsel ausschalten“)
HOT_FIELDS = {"devices": ("off_waterchange", "off_feeding"), "pump": ("waterchange_percent", "feeding_percent"),
              "feeding": ("managed", "duration_min"), "waterchange": ("managed",)}


def _hot_fields(section: str, live: config.Config, fresh: config.Config) -> bool:
    """Wurden in einem Neustart-Abschnitt nur sofort wirksame Felder geändert? Dann in die laufende Konfiguration
    übernehmen und True zurückgeben."""
    fields = HOT_FIELDS.get(section)
    if not fields:
        return False

    def rest(cfg: config.Config) -> object:
        v = section_value(cfg, section)
        if section == "devices":
            return {k: {f: x for f, x in d.items() if f not in fields} for k, d in v.items()}  # type: ignore[union-attr]
        return {f: x for f, x in v.items() if f not in fields} if isinstance(v, dict) else v

    if rest(live) != rest(fresh):
        return False
    if section == "devices":
        for key, dev in fresh.devices.items():
            for f in fields:
                setattr(live.devices[key], f, getattr(dev, f))
    else:
        lv, fv = getattr(live, section), getattr(fresh, section)
        if lv is None or fv is None:
            return False
        for f in fields:
            setattr(lv, f, getattr(fv, f))
    return True


def _apply_hot(section: str) -> bool:
    """Sofort wirksame Abschnitte in die laufende Konfiguration übernehmen. Gibt zurück, ob ein Neustart nötig ist."""
    path, hot = SECTIONS[section]
    if hot:
        live, fresh = get_config(), build_config(valid_overrides())
        setattr(live, path[0], getattr(fresh, path[0]))
        return False
    live, fresh = get_config(), build_config(valid_overrides())
    if section_value(live, section) == section_value(fresh, section):
        return False  # nichts geändert (die Seite speichert z. B. Pumpe, Fütterung und Wasserwechsel zusammen)
    return not _hot_fields(section, live, fresh)


def _supervised() -> bool:
    """Startet jemand die App nach dem Beenden neu? systemd setzt INVOCATION_ID, das Docker-Image AQUARIUM_SUPERVISED=1."""
    return bool(os.environ.get("INVOCATION_ID")) or os.environ.get("AQUARIUM_SUPERVISED", "").strip().lower() in ("1", "true", "yes")


@router.get("/settings")
def get_settings():
    cfg = get_config()
    valid_overrides()  # aktualisiert invalid_sections
    return {
        "sections": {name: section_value(cfg, name) for name in SECTIONS},
        "overridden": sorted(read_overrides()),
        # gespeicherte Abschnitte, die nicht (mehr) gültig sind und deshalb nicht gelten
        "invalid": [{"section": k, "error": v} for k, v in sorted(config.invalid_sections.items())],
        "restart_sections": [n for n, (_, hot) in SECTIONS.items() if not hot],
        "info": {
            "influx_url": cfg.influx.url, "influx_org": cfg.influx.org, "app_bucket": cfg.influx.app_bucket,
            "iobroker_url": cfg.iobroker.url, "auth_mode": cfg.auth.mode, "timezone": cfg.app.timezone,
            "db_path": cfg.app.db_path, "config_file": str(_yaml_path()), "demo": cfg.app.demo,
            "supervised": _supervised(),
            "version": __version__,
        },
        # Hintergrundaufgaben und letztes Lebenszeichen (Einstellungen → System)
        "health": watchdog.status(),
        "heartbeat": dict(watchdog.last_ping),
        # WhatsApp über OpenWA: Token (nur ob gesetzt und die letzten 4 Zeichen), Verbindung, letzte Nachrichten
        "openwa": whatsapp.status_view(),
    }


async def _after_features(old: dict[str, bool]) -> None:
    """Funktionen umgeschaltet: laufende Szenen/Urlaube beenden usw."""
    try:
        await features.changed(old, features.as_dict())
    except Exception:  # noqa: BLE001 - gespeichert ist es; Hintergrundaufgaben holen den Rest nach
        log.exception("Funktionsschalter: Aufräumen fehlgeschlagen")


@router.put("/settings/{section}")
async def put_section(section: str, body: SectionIn):
    _check(section, body.value)
    old = features.as_dict()
    write_override(section, body.value if section != "electricity" else body.value)
    restart = _apply_hot(section)
    if section == "features":
        await _after_features(old)
    return {"ok": True, "restart_required": restart}


@router.delete("/settings/{section}")
async def reset_section(section: str):
    if section not in SECTIONS:
        raise HTTPException(404, _("Unbekannter Abschnitt"))
    old = features.as_dict()
    write_override(section, None, reset=True)
    restart = _apply_hot(section)
    if section == "features":
        await _after_features(old)
    return {"ok": True, "restart_required": restart}


class StateTest(BaseModel):
    id: str


class SeriesTest(BaseModel):
    measurement: str
    bucket: str | None = None
    field: str = "value"


@router.post("/settings/test-state")
async def test_state(body: StateTest):
    """Liest einen ioBroker-Datenpunkt, um die ID zu prüfen."""
    if get_config().app.demo:
        return {"ok": True, "value": "(Demo)"}
    try:
        states, reachable = await get_controls().io.get_many([body.id.strip()])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _("ioBroker nicht erreichbar ({e})", e=type(e).__name__)}
    if not reachable:
        return {"ok": False, "error": _("ioBroker nicht erreichbar")}
    st = states.get(body.id.strip())
    return {"ok": True, "value": st.get("val")} if st else {"ok": False, "error": _("Datenpunkt nicht gefunden")}


@router.post("/settings/test-series")
async def test_series(body: SeriesTest):
    """Sucht den letzten Wert einer Messreihe in der InfluxDB (30 Tage)."""
    if get_config().app.demo:
        return {"ok": True, "value": 25.4, "age_min": 1}
    from .influx import last_value

    try:
        res = await asyncio.to_thread(last_value, MeterCfg(measurement=body.measurement.strip(), bucket=body.bucket or None, field=body.field or "value"))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _("InfluxDB-Abfrage fehlgeschlagen ({e})", e=type(e).__name__)}
    if not res:
        return {"ok": False, "error": _("Keine Werte in den letzten 30 Tagen (Bucket, Measurement oder Field prüfen)")}
    return {"ok": True, "value": round(res[0], 3), "age_min": int((time.time() * 1000 - res[1]) / 60000)}


class SmartDriftTest(BaseModel):
    instance: str


@router.post("/settings/test-smartdrift")
async def test_smartdrift(body: SmartDriftTest):
    """Liest die Datenpunkte einer Instanz des SmartDrift-Adapters: gefunden, verbunden, Leistung, Fehler."""
    from . import smartdrift

    inst = body.instance.strip()
    if not re.fullmatch(r"[a-z0-9_-]+\.\d+", inst):
        return {"ok": False, "error": _("Adapter-Instanz wie „aquamedic-smartdrift.0“ erwartet")}
    if get_config().app.demo:
        return {"ok": True, "demo": True}
    ids = smartdrift.ids(inst)
    try:
        states, reachable = await get_controls().io.get_many(list(ids.values()))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _("ioBroker nicht erreichbar ({e})", e=type(e).__name__)}
    if not reachable:
        return {"ok": False, "error": _("ioBroker nicht erreichbar")}
    st = smartdrift.parse({name: states.get(sid) for name, sid in ids.items()})
    if not st.found:
        return {"ok": False, "error": _("Instanz {inst} nicht gefunden. Ist der Adapter installiert und die Instanz angelegt?", inst=inst)}
    if not st.connected:
        return {"ok": False, "error": _("Die Instanz läuft nicht oder ist nicht mit der Pumpe verbunden. IP-Adresse und Passcode in den Einstellungen der Instanz prüfen.")}
    try:  # Leistung und Dauer des Spülprogramms (Einstellungen der Instanz)
        rinse = smartdrift.rinse_settings(await get_controls().io.get_object(smartdrift.adapter_object(inst)))
    except Exception:  # noqa: BLE001 - nur zur Anzeige
        rinse = None
    return {"ok": True, "speed": st.speed, **st.view(), "rinse": rinse}


class SensorTest(BaseModel):
    value: dict  # Abschnitt temperature_source, wie er gerade im Formular steht (noch nicht gespeichert)


@router.post("/settings/test-sensor")
async def test_sensor(body: SensorTest):
    """Sensorüberwachung prüfen: liest Temperatur, Online und Lebenszeichen einmal aus ioBroker und fragt den Shelly
    direkt. Für jede eingestellte Prüfung ein Ergebnis mit `ok`, dazu Hinweise."""
    from . import sensor_watch
    from .config import TemperatureSourceCfg

    try:
        c = TemperatureSourceCfg.model_validate(body.value)
    except ValidationError as e:
        raise HTTPException(422, _errors(e)) from e
    out: dict = {"ok": True, "hints": []}
    ids = {k: v for k, v in (("temp", c.fallback_state), ("online", c.online_state), ("heartbeat", c.heartbeat_state)) if v}
    states: dict = {}
    if ids:
        try:
            states, reachable = await get_controls().io.get_many(list(ids.values()))
        except Exception:  # noqa: BLE001
            reachable = False
        if not reachable:
            out["iobroker_error"] = _("ioBroker nicht erreichbar")
    now_ms = time.time() * 1000
    for name, sid in ids.items():
        st = states.get(sid)
        if not st:
            out[name] = {"ok": False, "error": _("Datenpunkt nicht gefunden")}
            continue
        ts = st.get("ts") or st.get("lc")
        age = int(max(0, now_ms - ts) / 1000) if isinstance(ts, (int, float)) and ts > 0 else None
        if name == "online":
            on = sensor_watch._bool(st.get("val"))
            out[name] = {"ok": on is True, "value": on, "error": None if on else _("Gerät meldet „offline“") if on is False else _("Kein Ja/Nein-Wert")}
        elif name == "heartbeat":
            fresh = age is not None and age <= 60
            out[name] = {"ok": age is not None and age <= c.heartbeat_timeout_min * 60, "age_s": age, "value": st.get("val")}
            if not fresh:
                out["hints"].append(_("Das Lebenszeichen ist älter als eine Minute. Ändert sich sein Zeitstempel regelmäßig? Beim Shelly-Adapter das Abfrageintervall der Instanz prüfen (nicht 0)."))
        else:
            v = sensor_watch._number(st.get("val"))
            out[name] = {"ok": v is not None and sensor_watch.plausible(v), "value": v, "age_s": age}
    if c.shelly_url:
        try:
            error, value = sensor_watch.judge(await sensor_watch.fetch(c))
            out["direct"] = {"ok": error is None, "value": value,
                             "error": None if error is None else _("Fühler nicht lesbar") if error == "read" else _("Unplausibler Wert")}
        except Exception as e:  # noqa: BLE001
            out["direct"] = {"ok": False, "value": None, "error": _("Shelly nicht erreichbar ({e})", e=f"{type(e).__name__}: {e}"[:160])}
    out["ok"] = all(r.get("ok") for k, r in out.items() if isinstance(r, dict))
    return out


class SensorSuggest(BaseModel):
    state: str


@router.post("/settings/suggest-sensor")
async def suggest_sensor(body: SensorSuggest):
    """Vorschläge für Online-Datenpunkt, Lebenszeichen und Shelly-Adresse aus dem Temperatur-Datenpunkt."""
    from .sensor_watch import suggest

    if not body.state.strip():
        raise HTTPException(422, _("Erst den Datenpunkt des Temperatursensors eintragen."))
    return await suggest(body.state)


class SensorSimulation(BaseModel):
    cause: str | None = None  # offline | read | silent; None = beenden


@router.post("/settings/simulate-sensor")
async def simulate_sensor(body: SensorSimulation):
    """Nur im Demo-Modus: Ausfall des Temperatursensors für 5 Minuten simulieren (oder beenden)."""
    from . import sensor_watch
    from .heating import get_heating

    if not get_config().app.demo:
        raise HTTPException(404, _("Nur im Demo-Modus"))
    if body.cause not in (None, "offline", "read", "silent"):
        raise HTTPException(422, _("Unbekannte Ursache"))
    sensor_watch.simulate(body.cause)
    if body.cause != "offline":
        await sensor_watch.get_watch().poll()  # Demo-Shelly sofort neu fragen (Fühler defekt bzw. wieder da)
    await get_controls().refresh()
    await get_heating().tick()
    return {"ok": True, "sensor": sensor_watch.get_watch().snapshot()}


# ------------------------------------------------------------------ WhatsApp über OpenWA (2.29.0)
class WaTokenIn(BaseModel):
    token: str = Field(max_length=1000)
    url: str = Field(max_length=500)  # Server, für den der Token gilt (wie gerade im Formular)


class WaProbe(BaseModel):
    value: dict  # Abschnitt openwa, wie er gerade im Formular steht (noch nicht gespeichert)
    token: str | None = Field(None, max_length=1000)  # gerade eingegeben; leer = gespeicherter Token


def _wa_cfg(value: dict, need: tuple[str, ...]):  # noqa: ANN202
    from .config import OpenWaCfg

    try:
        c = OpenWaCfg.model_validate({**value, "enabled": False})
    except ValidationError as e:
        raise HTTPException(422, _errors(e)) from e
    labels = {"url": _("Server-URL"), "session_id": _("Sitzung (Session ID)"), "target": _("Empfänger")}
    missing = [labels[k] for k in need if not getattr(c, k)]
    if missing:
        raise HTTPException(422, _("Bitte ausfüllen: {list}", list=", ".join(missing)))
    return c


def _wa_token(c, typed: str | None) -> str:  # noqa: ANN001
    """Gerade eingegebener Token, sonst der gespeicherte, aber nur für denselben Server."""
    tok = (typed or "").strip() or whatsapp.token_for(c.url) or ("demo" if get_config().app.demo else None)
    if tok:
        return tok
    if whatsapp.token_info(c.url)["other_host"]:
        raise HTTPException(422, _("Der gespeicherte API-Token gehört zu einem anderen Server. Bitte den Token für diese Adresse eingeben."))
    raise HTTPException(422, _("Bitte den API-Token eingeben."))


@router.put("/settings/openwa/token")
def put_openwa_token(body: WaTokenIn):
    """Token speichern (verschlüsselt, gebunden an den Server der URL). Die Antwort enthält ihn nicht."""
    c = _wa_cfg({"url": body.url}, ("url",))
    try:
        whatsapp.set_token(body.token, c.url or "")
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return whatsapp.token_info(c.url)


@router.delete("/settings/openwa/token")
def delete_openwa_token():
    whatsapp.clear_token()
    return whatsapp.token_info(get_config().openwa.url)


@router.post("/settings/openwa/sessions")
async def openwa_sessions(body: WaProbe):
    """Sitzungen in OpenWA zur Auswahl (Name, Status, Nummer)."""
    c = _wa_cfg(body.value, ("url",))
    return await whatsapp.probe_sessions(c.url, _wa_token(c, body.token))


@router.post("/settings/openwa/groups")
async def openwa_groups(body: WaProbe):
    """Gruppen der Sitzung zur Auswahl als Empfänger."""
    c = _wa_cfg(body.value, ("url", "session_id"))
    return await whatsapp.probe_groups(c.url, _wa_token(c, body.token), c.session_id or "")


@router.post("/settings/openwa/test")
async def openwa_test(body: WaProbe, request: Request):
    """Erreichbarkeit, Token, Sitzung und Empfänger prüfen, dann eine Testnachricht senden."""
    c = _wa_cfg(body.value, ("url", "session_id", "target"))
    return await whatsapp.run_test(c, _wa_token(c, body.token), auth.user_of(request).username)


# ------------------------------------------------------------------ Wasserwerte aus LabCom (2.32.0)
class LabcomTokenIn(BaseModel):
    token: str = Field(max_length=2000)


class LabcomProbe(BaseModel):
    token: str | None = Field(None, max_length=2000)  # gerade eingegeben; leer = gespeicherter Token


def _water_params():  # noqa: ANN202
    from .api_water import _load_params

    return _load_params()


@router.get("/settings/labcom")
def get_labcom():
    """Einstellungen für LabCom, Token (nur ob gesetzt), Zustand und die Wasserwerte zum Zuordnen."""
    return {"config": get_config().labcom.model_dump(), "token": labcom.token_info(), "status": labcom.status_view(),
            "overridden": "labcom" in read_overrides(),
            "params": [{"key": p.key, "name": p.name, "unit": p.unit, "decimals": p.decimals, "enabled": p.enabled}
                       for p in _water_params()]}


@router.put("/settings/labcom/token")
def put_labcom_token(body: LabcomTokenIn):
    """Token speichern (verschlüsselt). Die Antwort enthält ihn nicht."""
    try:
        labcom.set_token(body.token)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return labcom.token_info()


@router.delete("/settings/labcom/token")
def delete_labcom_token():
    labcom.clear_token()
    return labcom.token_info()


@router.post("/settings/labcom/probe")
async def labcom_probe(body: LabcomProbe):
    """Token prüfen und Messstellen mit ihren Parametern laden (nichts wird gespeichert)."""
    typed = (body.token or "").strip()
    try:
        token = labcom.clean_token(typed) if typed else await asyncio.to_thread(labcom.get_token)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if not token:
        raise HTTPException(422, _("LabCom: Bitte den API-Token eingeben."))
    return await labcom.probe(token, await asyncio.to_thread(_water_params))


def _schedule_exit() -> None:
    asyncio.get_running_loop().call_later(0.7, os.kill, os.getpid(), signal.SIGTERM)


@router.post("/system/restart")
async def restart():
    """Beendet den Dienst; systemd (Restart=always) bzw. Docker (restart: unless-stopped) startet ihn neu."""
    cfg = get_config()
    if cfg.app.demo:
        return {"ok": True, "restarting": False, "note": "Demo-Modus: kein Neustart"}
    log.warning("Neustart angefordert")
    _schedule_exit()
    return {"ok": True, "restarting": True, "supervised": _supervised()}


# ------------------------------------------------------------------ Sicherung und Wiederherstellung
def _backup_call(fn, *args):  # noqa: ANN001, ANN202
    try:
        return fn(*args)
    except backup.BackupError as e:
        raise HTTPException(e.status, str(e)) from None


@router.get("/system/backups")
def list_backups():
    if get_config().app.db_path == ":memory:":
        return {"available": False, "backups": [], "folder": None, "db_size": None,
                "note": _("Im Demo-Modus liegt die Datenbank nur im Speicher – Sicherungen sind nicht möglich.")}
    db = backup.db_path()
    return {"available": True, "backups": _backup_call(backup.list_backups), "folder": str(backup.folder()),
            "db_size": db.stat().st_size if db.is_file() else None, "supervised": _supervised(),
            "auto": backup.auto_status()}


@router.post("/system/backups", status_code=201)
async def create_backup():
    return await asyncio.to_thread(_backup_call, backup.create)


@router.get("/system/backups/{name}")
def download_backup(name: str):
    path = _backup_call(backup.resolve, name)
    return FileResponse(path, media_type="application/vnd.sqlite3", filename=name,
                        headers={"Cache-Control": "no-store"})


@router.delete("/system/backups/{name}")
def delete_backup(name: str):
    _backup_call(backup.delete, name)
    return {"ok": True}


async def _restore(path: Path) -> dict:
    res = await asyncio.to_thread(_backup_call, backup.restore, path)
    restarting = _supervised() and not get_config().app.demo
    if restarting:
        _schedule_exit()
    return {"ok": True, **res, "restarting": restarting, "supervised": _supervised()}


@router.post("/system/backups/{name}/restore")
async def restore_backup(name: str):
    return await _restore(_backup_call(backup.resolve, name))


@router.post("/system/restore")
async def restore_upload(request: Request):
    """Wiederherstellen aus einer hochgeladenen Datei (Rohdaten im Body, keine Formular-Kodierung nötig)."""
    target = _backup_call(backup.upload_target)
    size = 0
    try:
        with open(target, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > backup.MAX_UPLOAD:
                    raise HTTPException(413, _("Die Datei ist zu groß (höchstens {n} MB).", n=backup.MAX_UPLOAD // 2**20))
                f.write(chunk)
        if size == 0:
            raise HTTPException(422, _("Keine Datei erhalten."))
        result = await _restore(target)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    backup.prune_uploads()
    return result


# ------------------------------------------------------------------ Hinweis auf neue Versionen
@router.get("/system/update")
async def update_status(force: bool = False):
    return await updates.status(force)

"""Benachrichtigungen: prüft jede Minute die Lage und sendet bei Änderungen eine Push-Nachricht (und, falls
eingerichtet, zusätzlich eine WhatsApp-Nachricht über OpenWA, siehe app/whatsapp.py)."""
from __future__ import annotations
from .i18n import _

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from . import alarm_log, features, i18n, modes, push, watchdog, whatsapp
from .config import get_config
from .controls import WATERCHANGE, get_controls
from .failsafe import get_failsafe
from .temperature import current
from .units import t as tu

log = logging.getLogger("aquarium.notifier")
WC_LONG_S = 2 * 3600     # Wasserwechsel-Modus so lange aktiv, bevor gemeldet wird
RETRY_S = 5 * 60         # Alarm konnte keinem Gerät zugestellt werden: so lange bis zum nächsten Versuch
WC_UNKNOWN_GRACE_S = 5 * 60  # Wasserwechsel-Modus gerade unbekannt (ioBroker weg): Temperaturpause mindestens so lange


def temp_alarm_pause(now: float | None = None) -> dict | None:
    """Ruht der Temperaturalarm wegen des Wasserwechsel-Modus? None = nein, sonst {"until": ms}; until None = solange
    der Modus läuft.

    Beim Wasserwechsel hängt der Fühler meist an der Luft. Die Pause gilt, solange der Modus läuft, und danach noch
    `notifications.waterchange_temp_after_min` Minuten. Als Ende zählt der Zeitstempel aus ioBroker (übersteht einen
    Neustart der App) bzw. der Moment, in dem die App den Modus zuletzt aktiv gesehen hat (kurzer ioBroker-Aussetzer)."""
    cfg = get_config()
    ncfg = cfg.notifications
    if not cfg.waterchange or not ncfg.waterchange_temp_pause:
        return None
    ctl = get_controls()
    if ctl.wc_active:
        return {"until": None}
    now = time.time() if now is None else now
    after = ncfg.waterchange_temp_after_min * 60
    end = getattr(ctl, "wc_last_active", None) or 0.0
    if ctl.wc_active is False and ctl.wc_changed:
        end = max(end, ctl.wc_changed / 1000)
    elif ctl.wc_active is None:
        after = max(after, WC_UNKNOWN_GRACE_S)
    if end and now < end + after:
        return {"until": int((end + after) * 1000)}
    return None


def task_name(key: str) -> str:
    names = {"polling": _("Gerätestatus"), "scheduler": _("Zeitpläne und Szenen"), "heating": _("Heizungsregelung"),
             "notifier": _("Benachrichtigungen"), "supplies": _("Vorrat"), "backup": _("Sicherung"),
             "sensor": _("Sensorüberwachung"), "whatsapp": _("WhatsApp-Versand"), "labcom": _("LabCom-Abruf")}
    return names.get(key, key)


def sensor_text(cause: str, value: float | None = None, minutes: int | None = None) -> tuple[str, str]:
    """Titel und Text eines Sensorausfalls (Push und Übersicht), mit dem, was dem Heizstab passiert ist."""
    from .sensor_watch import get_watch

    cfg = get_config()
    watch = get_watch()
    inst = watch.instance() or "ioBroker"
    n = minutes if minutes is not None else cfg.temperature_source.heartbeat_timeout_min
    texts = {
        "offline": (_("Temperatursensor offline"), _("Der Shelly mit dem Temperaturfühler ist nicht erreichbar.")),
        "unreachable": (_("App erreicht den Temperatursensor nicht"),
                        _("ioBroker meldet den Shelly als erreichbar, die App bekommt aber keine Antwort. Bitte das Netzwerk zwischen App und Shelly prüfen.")),
        "read": (_("Temperaturfühler defekt"), _("Der Shelly kann den Fühler nicht lesen. Bitte Kabel und Steckverbindung prüfen.")),
        "implausible": (_("Unplausibler Temperaturwert"),
                        _("{v:.1f} °C ist kein gültiger Messwert. Bitte den Fühler prüfen.", v=tu(value)) if value is not None
                        else _("Der Fühler liefert keinen gültigen Messwert. Bitte den Fühler prüfen.")),
        "silent": (_("Keine Lebenszeichen vom Temperatursensor"),
                   _("Seit {n} Minuten keine Meldung über ioBroker. Bitte die Adapter-Instanz {inst} prüfen.", n=n, inst=inst)),
    }
    title, body = texts.get(cause, (_("Temperatursensor ausgefallen"), _("Der Temperatursensor liefert keine gültigen Werte.")))
    if cfg.heater_key():
        body += " " + (_("Der Heizstab bleibt an, sein eingebauter Regler übernimmt.") if cfg.temperature_source.on_fault == "thermostat"
                       else _("Der Heizstab ist aus."))
    elif cfg.failsafe.enabled and cfg.temperature_source.on_fault == "off":
        body += " " + _("Der Heizstab ist aus.")
    names = watch.affected() if cause in ("offline", "silent") else []
    if names:
        body += " " + _("Solange lässt sich auch nicht steuern: {list}.", list=", ".join(names))
    return title, body


def link_text(cause: str, minutes: int | None = None) -> tuple[str, str]:
    """Störung der ioBroker-Strecke, während die Temperatur direkt vom Shelly kommt."""
    from .sensor_watch import get_watch

    watch = get_watch()
    inst = watch.instance() or "ioBroker"
    n = minutes if minutes is not None else get_config().temperature_source.heartbeat_timeout_min
    rest = _("Die Temperatur kommt weiter direkt vom Shelly, die Regelung läuft. Verlauf und Schalten über diesen Shelly sind gestört.")
    names = watch.affected()
    if names:
        rest += " " + _("Betroffen: {list}.", list=", ".join(names))
    if cause == "offline":
        return _("Shelly-Adapter meldet den Sensor offline"), rest + " " + _("Bitte die Adapter-Instanz {inst} prüfen.", inst=inst)
    return (_("Keine Lebenszeichen vom Shelly-Adapter"),
            _("Seit {n} Minuten keine Meldung über ioBroker.", n=n) + " " + rest + " " + _("Bitte die Adapter-Instanz {inst} prüfen.", inst=inst))


@dataclass
class Alert:
    category: str
    title: str
    body: str
    url: str = "/"
    level: int = 1  # höhere Stufe (z. B. Warnung -> Alarm) wird sofort gemeldet
    # Für die Alarm-Historie (alarm_log): Richtung und Wert bei der Temperatur, tatsächlicher Beginn (epoch s)
    dir: str | None = None
    value: float | None = None
    since: float | None = None
    whatsapp: bool = True  # auch per WhatsApp (nicht für „WhatsApp-Versand gestört“)


@dataclass
class Sent:
    at: float
    level: int
    category: str
    wa: bool = False  # auch per WhatsApp gemeldet (dann kommt dort auch die Entwarnung)


def temp_level(value: float, lim, prev: int, hysteresis: float) -> int:  # noqa: ANN001
    """0 = im Bereich, 1 = knapp außerhalb, 2 = deutlich außerhalb. Eine Stufe wird erst verlassen, wenn der Wert
    um `hysteresis` °C wieder auf der besseren Seite der Grenze liegt; so meldet ein Wert, der um den Grenzwert
    pendelt, nicht bei jedem Überschreiten neu."""
    d = max(lim.min - value, value - lim.max)  # Abstand zur Grenze, negativ = innerhalb
    raw = 2 if d > lim.warn_margin else 1 if d > 0 else 0
    if raw >= prev:
        return raw
    if prev == 2 and d > lim.warn_margin - hysteresis:
        return 2
    if prev >= 1 and d > -hysteresis:
        return 1
    return raw


class Notifier:
    def __init__(self) -> None:
        self.sent: dict[str, Sent] = {}
        self.retry_at: dict[str, float] = {}  # Alarme ohne Zustellung: nächster Versuch (epoch s)
        self.last_digest: str | None = None
        self.io_down_since: float | None = None
        self.influx_down_since: float | None = None
        self.pump_down_since: float | None = None  # SmartDrift-Pumpe nicht verbunden seit
        self.temp_level = 0
        self.temp_value: float | None = None
        self.temp_paused = False  # Temperaturalarm ruht gerade (Wasserwechsel)
        self.on_vacation = False  # Urlaubsmodus: schnellere Alarme, Erinnerungen ruhen

    # ------------------------------------------------------------ Lage ermitteln
    async def gather(self) -> tuple[dict[str, Alert], set[str]]:
        """Aktuelle Meldungen und die Schlüssel, deren Zustand gerade unbekannt ist (sie bleiben unverändert,
        damit z. B. ein InfluxDB-Ausfall keine falsche Temperatur-Entwarnung auslöst)."""
        from .api_water import reminders as water_reminders

        cfg = get_config()
        lim = cfg.temperature_limits
        ncfg = cfg.notifications
        down_after = ncfg.connection_after_min * 60
        if self.on_vacation:
            down_after = min(down_after, ncfg.vacation_connection_after_min * 60)
        ctl = get_controls()
        now = time.time()
        out: dict[str, Alert] = {}
        unknown: set[str] = set()
        self.temp_paused = bool(temp_alarm_pause(now))

        # Temperatur (und InfluxDB-Erreichbarkeit). Ist die InfluxDB weg, kommt der Wert ggf. direkt aus ioBroker.
        reading = await current()
        if reading.influx_error is None:
            self.influx_down_since = None
        else:
            self.influx_down_since = self.influx_down_since or now
            if now - self.influx_down_since > down_after:
                body = (_("Die Temperatur kommt solange direkt aus ioBroker, Verlauf und Stromdaten fehlen.")
                        if reading.point else _("Temperatur und Stromdaten sind nicht abrufbar."))
                out["down:influx"] = Alert("connection", _("InfluxDB nicht erreichbar"), body, since=self.influx_down_since)
        last = reading.point
        from .sensor_watch import get_watch

        watch = get_watch()
        watch.update(now)
        ep, link = watch.fault, watch.link
        if ep and ep.confirmed:
            title, body = sensor_text(ep.cause, watch.d_value, int((now - ep.since) // 60) if ep.cause == "silent" else None)
            out["temp:sensor"] = Alert("temperature", title, body, level=2, dir=ep.cause, since=ep.since)
        elif ep:
            unknown.add("temp:sensor")  # noch nicht lange genug: weder melden noch entwarnen
        if link and link.confirmed:
            title, body = link_text(link.cause)
            out["temp:link"] = Alert("connection", title, body, dir=link.cause, since=link.since)
        elif link:
            unknown.add("temp:link")
        if reading.fault:
            # Der Wert gilt nicht: Temperaturalarm einfrieren (keine falsche Entwarnung), kein „veraltet“ zusätzlich
            unknown |= {"temp", "temp:stale"}
        elif last is None and reading.influx_error is not None:
            unknown |= {"temp", "temp:stale"}
        elif last is None:
            out["temp:stale"] = Alert("temperature", _("Keine Temperaturwerte"), _("Der Sensor hat seit mindestens 7 Tagen keinen Messwert geliefert. Sensor, ioBroker und Messreihe prüfen."))
            unknown.add("temp")
        else:
            value, age_min = last[1], (now - last[0] / 1000) / 60
            self.temp_value = value
            if age_min > lim.stale_after_min:
                out["temp:stale"] = Alert("temperature", _("Temperaturwert veraltet"), _("Seit {n} Minuten kein neuer Messwert. Sensor oder ioBroker prüfen.", n=int(age_min)), since=last[0] / 1000)
            if self.temp_paused:
                # Wasserwechsel: Der Fühler misst Luft. Stufe einfrieren und den Alarm als unbekannt führen, damit ein
                # schon gemeldeter Alarm stehen bleibt (keine falsche Entwarnung) und kein neuer dazukommt.
                unknown.add("temp")
            else:
                self.temp_level = temp_level(value, lim, self.temp_level, ncfg.hysteresis_c)
                side = "low" if value < (lim.min + lim.max) / 2 else "high"
                if self.temp_level == 2:
                    out["temp"] = Alert("temperature", _("Temperatur im Alarmbereich"), _("{v:.1f} °C liegt deutlich außerhalb von {lo:g}–{hi:g} °C.", v=tu(value), lo=round(tu(lim.min), 1), hi=round(tu(lim.max), 1)), level=2, dir=side, value=value)
                elif self.temp_level == 1:
                    out["temp"] = Alert("temperature", _("Temperatur knapp außerhalb"), _("{v:.1f} °C liegt knapp außerhalb von {lo:g}–{hi:g} °C.", v=tu(value), lo=round(tu(lim.min), 1), hi=round(tu(lim.max), 1)), dir=side, value=value)

        # ioBroker
        if ctl.io_ok or not ctl.updated:
            self.io_down_since = None
        else:
            self.io_down_since = self.io_down_since or now
            if now - self.io_down_since > down_after:
                out["down:iobroker"] = Alert("connection", _("ioBroker nicht erreichbar"), _("Geräte können nicht gelesen oder geschaltet werden."), "/steuerung", since=self.io_down_since)

        self._pump(out, unknown, now, down_after)
        self._whatsapp(out, unknown, now)

        fs = get_failsafe().snapshot()
        if fs["tripped"]:
            if fs["reason"] == "no_data":
                why = _("wegen fehlender Temperaturwerte")
            elif fs["reason"] == "sensor":
                why = _("wegen eines Sensorausfalls")
            else:
                why = _("wegen Übertemperatur ({t} °C)", t=round(tu(fs["temp"]), 1) if fs["temp"] is not None else "–")
            out["failsafe"] = Alert("failsafe", _("Sicherheitsabschaltung"), _("Der Heizstab wurde {why} abgeschaltet und gesperrt.", why=why),
                                    since=fs["since"] / 1000 if fs.get("since") else None)

        from .heating import get_heating

        hs = get_heating().snapshot()
        if hs and hs["state"] == "no_data" and hs["no_data_since"]:
            out["heating:no_data"] = Alert("heating", _("Heizungsregelung: keine Messwerte"), _("Kein aktueller Temperaturwert. Der Heizstab bleibt aus, bis wieder Werte kommen. Sensor und InfluxDB prüfen."), level=2,
                                           since=hs["no_data_since"] / 1000)
        if hs and hs["lock"]:
            lk = hs["lock"]
            after = _(" Neuer Versuch um {t} Uhr.", t=datetime.fromtimestamp(lk["retry_at"] / 1000, ZoneInfo(cfg.app.timezone)).strftime("%H:%M")) if lk["retry_at"] else ""
            out["heating:runtime"] = Alert("heating", _("Heizstab lief zu lange"), _("Der Heizstab war {n} Minuten am Stück an (Limit {m} Minuten) und wurde abgeschaltet. Sensor und Heizstab prüfen.", n=lk["run_min"], m=lk["limit_min"]) + after, level=2,
                                           since=lk["since"] / 1000)

        if ctl.wc_active and ctl.wc_changed and now - ctl.wc_changed / 1000 > WC_LONG_S:
            body = _("Der Modus läuft seit über 2 Stunden. Vergessen zu beenden?")
            off = modes.held_off_names(WATERCHANGE)
            if off:
                body += " " + _("Noch aus: {list}.", list=", ".join(off))
            if temp_alarm_pause(now):
                body += " " + _("Bis zum Ende des Modus sind Temperaturalarme pausiert.")
            out["wc:long"] = Alert("waterchange_mode", _("Wasserwechsel-Modus noch aktiv"), body, "/wasser/wechsel")
        if modes.feeding_stuck():
            out["feed:long"] = Alert("system", _("Fütterung hängt"), _("ioBroker meldet die Fütterung seit über einer Stunde als aktiv. Die Geräte sind wieder im vorherigen Zustand; bitte das Fütterungsskript in ioBroker prüfen."), "/steuerung")

        # Die App selbst: hängende Hintergrundaufgabe, fehlgeschlagene automatische Sicherung
        bad = watchdog.stuck()
        if bad:
            out["system:tasks"] = Alert("system", _("Hintergrundaufgabe hängt"), _("Diese Aufgaben der App laufen nicht mehr: {list}. Bitte die App neu starten und das Log prüfen.", list=", ".join(task_name(n) for n in bad)), "/einstellungen", level=2)
        from .backup import auto_status

        try:
            st = await asyncio.to_thread(auto_status)
            if st.get("error"):
                out["system:backup"] = Alert("system", _("Automatische Sicherung fehlgeschlagen"), st["error"], "/einstellungen")
        except Exception:  # noqa: BLE001
            unknown.add("system:backup")

        try:
            for a in (await water_reminders())["alerts"]:
                out["wv:" + a.get("key", a["text"])] = Alert("water_values", _("Wasserwert auffällig"), a["text"], "/wasser")
        except Exception:  # noqa: BLE001
            log.debug("Wasserwerte für Hinweise nicht lesbar", exc_info=True)
            unknown |= {k for k in self.sent if k.startswith("wv:")}
        return out, unknown

    def _pump(self, out: dict[str, Alert], unknown: set[str], now: float, down_after: float) -> None:
        """Strömungspumpe über den SmartDrift-Adapter: Fehler der Pumpe und fehlende Verbindung."""
        from .smartdrift import fault_name

        cfg, ctl = get_config(), get_controls()
        pump = cfg.pump
        if not pump or pump.interface != "smartdrift":
            self.pump_down_since = None
            return
        dev = ctl.pump_device
        if not ctl.io_ok or dev is None:
            unknown |= {"pump:offline", "pump:fault"}  # ioBroker weg: das meldet schon „ioBroker nicht erreichbar“
            return
        if dev.connected:
            self.pump_down_since = None
            if dev.faults:
                out["pump:fault"] = Alert("pump", _("Strömungspumpe meldet Fehler"),
                                          _("{name} meldet: {list}. Bitte die Pumpe prüfen.", name=pump.name,
                                            list=", ".join(fault_name(f) for f in dev.faults)), "/steuerung", level=2)
            return
        unknown.add("pump:fault")  # ohne Verbindung sind die Fehlerflags nicht aktuell
        self.pump_down_since = self.pump_down_since or now
        if now - self.pump_down_since > down_after:
            inst = pump.smartdrift_instance
            body = (_("Der SmartDrift-Adapter ({inst}) hat keine Verbindung zur Pumpe. Die App kann die Leistung solange weder lesen noch setzen. Bitte Pumpe, WLAN und Adapter-Instanz prüfen.", inst=inst)
                    if dev.found else _("Die Adapter-Instanz {inst} wurde in ioBroker nicht gefunden. Die App kann die Pumpe nicht steuern.", inst=inst))
            out["pump:offline"] = Alert("pump", _("Strömungspumpe nicht verbunden"), body, "/steuerung", since=self.pump_down_since)

    def _whatsapp(self, out: dict[str, Alert], unknown: set[str], now: float) -> None:
        """WhatsApp-Versand gestört (nur per Push): OpenWA weg, Sitzung abgemeldet, Token abgelehnt, Nachricht verloren."""
        p = whatsapp.problem()
        if p is None:
            if whatsapp.unknown():
                unknown.add("whatsapp:down")
            return
        since, text, immediate = p
        if immediate or now - since >= get_config().openwa.monitor_after_min * 60:
            out["whatsapp:down"] = Alert("system", _("WhatsApp-Versand gestört"), text, "/einstellungen", since=since,
                                         whatsapp=False)
        else:
            unknown.add("whatsapp:down")  # noch nicht lange genug: weder melden noch entwarnen

    def all_clear(self, key: str) -> tuple[str, str, str] | None:
        """Entwarnung (Titel, Text, Link) für einen beendeten Alarm; None = keine Entwarnung für diese Meldung."""
        lim = get_config().temperature_limits
        v = self.temp_value
        if key == "temp" and v is not None:
            return (_("Temperatur wieder normal"), _("{v:.1f} °C liegt wieder im Bereich {lo:g}–{hi:g} °C.", v=tu(v), lo=round(tu(lim.min), 1), hi=round(tu(lim.max), 1)), "/")
        if key == "temp:stale":
            text = _("Der Sensor liefert wieder Messwerte ({v:.1f} °C).", v=tu(v)) if v is not None else _("Der Sensor liefert wieder Messwerte.")
            return (_("Temperaturwerte kommen wieder"), text, "/")
        if key == "temp:sensor":
            text = _("Der Sensor liefert wieder gültige Werte ({v:.1f} °C).", v=tu(v)) if v is not None else _("Der Sensor liefert wieder gültige Werte.")
            if get_config().heater_key():
                text += " " + _("Die Heizungsregelung läuft wieder.")
            return (_("Temperatursensor wieder in Ordnung"), text, "/")
        if key == "temp:link":
            return (_("Verbindung ioBroker ↔ Shelly wieder in Ordnung"), _("Der Shelly-Adapter meldet sich wieder."), "/")
        if key == "down:influx":
            return (_("InfluxDB wieder erreichbar"), _("Temperatur und Stromdaten sind wieder abrufbar."), "/")
        if key == "down:iobroker":
            return (_("ioBroker wieder erreichbar"), _("Geräte können wieder gelesen und geschaltet werden."), "/steuerung")
        if key == "pump:offline":
            return (_("Strömungspumpe wieder verbunden"), _("Die App kann die Leistung wieder lesen und setzen."), "/steuerung")
        if key == "pump:fault":
            return (_("Strömungspumpe wieder in Ordnung"), _("Die Pumpe meldet keine Fehler mehr."), "/steuerung")
        if key == "heating:no_data":
            return (_("Heizungsregelung läuft wieder"), _("Es kommen wieder Temperaturwerte, der Heizstab wird wieder geregelt."), "/")
        if key == "heating:runtime":
            return (_("Heizungsregelung läuft wieder"), _("Die Sperre des Heizstabs ist aufgehoben."), "/")
        if key == "failsafe":
            return (_("Sicherheitsabschaltung aufgehoben"), _("Der Heizstab ist wieder freigegeben."), "/")
        if key == "system:tasks":
            return (_("App läuft wieder"), _("Alle Hintergrundaufgaben laufen wieder."), "/")
        if key == "system:backup":
            return (_("Sicherung wieder erfolgreich"), _("Die automatische Sicherung hat wieder geklappt."), "/einstellungen")
        if key == "whatsapp:down":
            return (_("WhatsApp-Versand wieder in Ordnung"), _("Nachrichten über OpenWA gehen wieder raus."), "/einstellungen")
        return None

    # ------------------------------------------------------------ Versand
    async def tick(self) -> None:
        from . import api_vacation as vacation

        try:
            if features.on("vacation"):
                await vacation.tick()  # Tagesbericht, Zusammenfassung nach dem Urlaub
                self.on_vacation = await asyncio.to_thread(vacation.is_active)
            else:
                self.on_vacation = False
        except Exception:  # noqa: BLE001
            log.exception("Urlaubsmodus: Durchlauf fehlgeschlagen")
        active, unknown = await self.gather()
        await self.history(active, unknown)
        n_push = await asyncio.to_thread(push.subscription_count)
        if not n_push and not whatsapp.enabled():
            return
        cfg = get_config().notifications
        repeat_h = min(cfg.repeat_hours, cfg.vacation_repeat_hours) if self.on_vacation else cfg.repeat_hours
        # Empfänger mit anderer Sprache: dieselbe Lage noch einmal in ihrer Sprache beschreiben (die Messwerte kommen
        # aus dem Zwischenspeicher, die Zustände ändern sich durch das Wiederholen nicht). WhatsApp bekommt die
        # Sprache des Servers (die Texte in `active`).
        texts: dict[str, dict[str, Alert]] = {i18n.get_lang(): active}
        for lang in await asyncio.to_thread(push.recipient_languages) if n_push else []:
            if lang not in texts and any(getattr(cfg, a.category, False) for a in active.values()):
                with i18n.use(lang):
                    texts[lang] = (await self.gather())[0]

        def text(key: str, field: str, fallback: Alert):  # noqa: ANN202 - Titel/Text in der Sprache des Empfängers
            return lambda: getattr(texts.get(i18n.get_lang(), {}).get(key, fallback), field)

        now = time.time()
        for key in [k for k in self.retry_at if k not in active]:
            del self.retry_at[key]  # erledigt, bevor eine Zustellung geklappt hat
        for key, a in active.items():
            to_push = bool(n_push) and getattr(cfg, a.category, False)
            to_wa = a.whatsapp and whatsapp.wants(a.category)
            if not (to_push or to_wa):
                continue
            prev = self.sent.get(key)
            if prev is None or a.level > prev.level or now - prev.at >= repeat_h * 3600:
                if now < self.retry_at.get(key, 0):
                    continue  # letzter Versuch ist gerade erst gescheitert
                if self.on_vacation and key not in self.retry_at:
                    await asyncio.to_thread(vacation.record_alarm, a.title, a.body)
                ok = 0
                if to_push:
                    ok += await push.send_all(text(key, "title", a), text(key, "body", a), tag=key, url=a.url, urgency="high")
                if to_wa:  # WhatsApp wiederholt selbst (Warteschlange), angenommen zählt als gemeldet
                    ok += whatsapp.enqueue(key, a.title, a.body, icon="alarm" if a.level >= 2 else "warn")
                if not ok:
                    # Kein Gerät erreicht (Push-Dienst oder Internet weg): nicht als gemeldet merken, bald erneut
                    log.warning("Alarm %s konnte keinem Gerät zugestellt werden, neuer Versuch in %d Min.", key, RETRY_S // 60)
                    self.retry_at[key] = now + RETRY_S
                    continue
                self.retry_at.pop(key, None)
                self.sent[key] = Sent(now, a.level, a.category, wa=to_wa or bool(prev and prev.wa))
            elif a.level < prev.level:
                prev.level = a.level  # Entschärft (z. B. Alarm -> Warnung): nicht melden, erneute Verschärfung schon
        for key in [k for k in self.sent if k not in active and k not in unknown]:
            prev = self.sent.pop(key)  # Zustand behoben: beim nächsten Auftreten wieder melden
            clear = self.all_clear(key)
            if clear and cfg.all_clear and n_push and getattr(cfg, prev.category, False):
                url = clear[2]
                await push.send_all(lambda k=key: self.all_clear(k)[0], lambda k=key: self.all_clear(k)[1],
                                    tag=key, url=url)  # gleicher Tag ersetzt die Alarmmeldung
            if clear and prev.wa and whatsapp.wants("all_clear"):
                whatsapp.enqueue(key, clear[0], clear[1], icon="clear", clear=True)
        await self.maintenance_due()
        await self.supplies_low()
        await self.digest()

    async def history(self, active: dict[str, Alert], unknown: set[str]) -> None:
        """Alarm-Historie fürs Diagramm fortschreiben, unabhängig von Push-Abos und den Schaltern je Push-Art."""
        now = time.time()
        pause = None
        if self.temp_paused:  # laufender Temperaturalarm endet mit dem Start des Wasserwechsels
            ctl = get_controls()
            pause = ctl.wc_changed / 1000 if ctl.wc_active and ctl.wc_changed else now
        seen = {k: alarm_log.Seen(a.level, a.dir, a.value, a.since) for k, a in active.items() if k in alarm_log.KINDS}
        try:
            await asyncio.to_thread(alarm_log.record, seen, unknown, now, pause)
        except Exception:  # noqa: BLE001 - Push-Alarme gehen trotzdem raus
            log.exception("Alarm-Historie nicht gespeichert")

    @staticmethod
    async def send(category: str, title: push.Text, body: push.Text, tag: str, url: str = "/") -> int:
        """Erinnerung/Hinweis an alle Kanäle, die diese Art melden: Push (notifications.<category>) und WhatsApp
        (openwa.send.<category>). Gibt die Zahl der Zustellungen zurück (WhatsApp: angenommen = 1)."""
        ok = 0
        if getattr(get_config().notifications, category, False):
            ok += await push.send_all(title, body, tag=tag, url=url) or 0
        if whatsapp.wants(category):
            lang = i18n.default_lang()
            ok += whatsapp.enqueue(tag, push.render(title, lang), push.render(body, lang), icon="info")
        return ok

    @staticmethod
    def wanted(category: str) -> bool:
        return bool(getattr(get_config().notifications, category, False)) or whatsapp.wants(category)

    async def maintenance_due(self) -> None:
        """Wartungsaufgabe überfällig: einmal sofort melden (danach nur noch in der täglichen Übersicht)."""
        if not self.wanted("reminders") or self.on_vacation or not features.on("maintenance"):
            return  # im Urlaub stumm, danach gesammelt (vacation.catch_up_reminders)
        from .api_maintenance import mark_notified

        for kind, name, days in await asyncio.to_thread(mark_notified):
            if kind == "due":
                await self.send("reminders", lambda: _("Wartung fällig"), lambda n=name: _("{name} ist fällig.", name=n),
                                tag=f"mt:{name}", url="/wartung")
            else:
                await self.send("reminders", lambda: _("Wartung bald fällig"),
                                lambda n=name, d=max(days, 0): _("{name} ist in {n} Tagen fällig. Material rechtzeitig besorgen?", name=n, n=d),
                                tag=f"mt:{name}", url="/wartung")

    async def supplies_low(self) -> None:
        """Vorrat geht zur Neige oder läuft ab: einmal melden, erneut erst bei einer Verschärfung (danach in der Übersicht)."""
        if not self.wanted("supplies") or not features.on("supplies"):
            return
        from .api_supplies import describe, mark_notified

        def title(o: dict) -> str:
            return _("Haltbarkeit prüfen") if o["state"] == "ok" else _("Nachkaufen: {name}", name=o["name"])

        def body(o: dict) -> str:
            b = f"{o['name']}: {describe(o)}" if o["state"] == "ok" else describe(o)
            return b[:1].upper() + b[1:]

        for o in await asyncio.to_thread(mark_notified):
            await self.send("supplies", lambda o=o: title(o), lambda o=o: body(o), tag=f"supply:{o['id']}", url="/vorrat")

    async def digest(self) -> None:
        """Einmal täglich zur eingestellten Uhrzeit: fällige Aufgaben und was nachgekauft werden muss."""
        cfg = get_config()
        ncfg = cfg.notifications
        rem_wa, sup_wa = whatsapp.wants("reminders"), whatsapp.wants("supplies")
        if not (ncfg.reminders or ncfg.supplies or rem_wa or sup_wa):
            return
        local = datetime.now(ZoneInfo(cfg.app.timezone))
        today = local.strftime("%Y-%m-%d")
        if self.last_digest == today or local.strftime("%H:%M") < ncfg.reminder_time:
            return
        from .api_supplies import attention_items
        from .api_water import reminders as water_reminders

        try:
            # Im Urlaub ruhen Wasserwechsel-, Mess- und Wartungserinnerungen; die Einkaufsliste kommt weiter
            items = ([i for i in (await water_reminders())["items"] if i["state"] != "ok"]
                     if (ncfg.reminders or rem_wa) and not self.on_vacation else [])
            supplies = ([o for o in await asyncio.to_thread(attention_items) if o["state"] != "ok"]
                        if (ncfg.supplies or sup_wa) and features.on("supplies") else [])
        except Exception:  # noqa: BLE001
            return
        self.last_digest = today

        def body(items: list[dict], supplies: list[dict]) -> str:
            lines = []
            if items:
                lines.append(", ".join(f"{i['name']} ({_('überfällig') if i['state'] == 'overdue' else _('bald fällig')})" for i in items))
            if supplies:
                lines.append(_("Nachkaufen: {list}", list=", ".join(o["name"] for o in supplies)))
            return "\n".join(lines)

        # Push und WhatsApp können Erinnerungen und Vorrat unterschiedlich gewählt haben
        for channel, rem, sup in (("push", ncfg.reminders, ncfg.supplies), ("whatsapp", rem_wa, sup_wa)):
            its, sps = (items if rem else []), (supplies if sup else [])
            if not its and not sps:
                continue
            if not its:
                title, url = (lambda: _("Einkaufsliste")), "/vorrat"
            else:
                title, url = (lambda: _("Fällige Aufgaben")), "/wartung" if all(i["kind"] == "maintenance" for i in its) else "/wasser"
            if channel == "push":
                await push.send_all(title, lambda its=its, sps=sps: body(its, sps), tag="reminders", url=url)
            else:
                lang = i18n.default_lang()
                with i18n.use(lang):
                    whatsapp.enqueue("reminders", title(), body(its, sps), icon="info")

    async def run(self) -> None:
        await asyncio.sleep(20)
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Benachrichtigungen fehlgeschlagen")
            watchdog.beat("notifier")
            await asyncio.sleep(60)


_notifier: Notifier | None = None


def get_notifier() -> Notifier:
    global _notifier
    if _notifier is None:
        _notifier = Notifier()
    return _notifier

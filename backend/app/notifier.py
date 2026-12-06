"""Benachrichtigungen: prüft jede Minute die Lage und sendet bei Änderungen eine Push-Nachricht."""
from __future__ import annotations
from .i18n import _

import asyncio
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import push
from .config import get_config
from .controls import get_controls
from .failsafe import get_failsafe
from .temperature import get_provider

log = logging.getLogger("aquarium.notifier")
DOWN_AFTER_S = 600       # Verbindung so lange weg, bevor gemeldet wird
WC_LONG_S = 2 * 3600     # Wasserwechsel-Modus so lange aktiv, bevor gemeldet wird

Alert = tuple[str, str, str, str]  # (Kategorie, Titel, Text, Link)


class Notifier:
    def __init__(self) -> None:
        self.sent: dict[str, float] = {}
        self.last_digest: str | None = None
        self.io_down_since: float | None = None
        self.influx_down_since: float | None = None

    # ------------------------------------------------------------ Lage ermitteln
    async def gather(self) -> dict[str, Alert]:
        from .api_water import reminders as water_reminders

        cfg = get_config()
        lim = cfg.temperature_limits
        ctl = get_controls()
        now = time.time()
        out: dict[str, Alert] = {}

        # Temperatur (und InfluxDB-Erreichbarkeit)
        try:
            last = await asyncio.to_thread(get_provider().last)
            self.influx_down_since = None
            if last is None:
                pass
            else:
                value, age_min = last[1], (now - last[0] / 1000) / 60
                if age_min > lim.stale_after_min:
                    out["temp:stale"] = ("temperature", _("Temperaturwert veraltet"), _("Seit {n} Minuten kein neuer Messwert. Sensor oder ioBroker prüfen.", n=int(age_min)), "/")
                off = max(lim.min - value, value - lim.max, 0)
                if off > lim.warn_margin:
                    out["temp:alarm"] = ("temperature", _("Temperatur im Alarmbereich"), _("{v:.1f} °C liegt deutlich außerhalb von {lo:g}–{hi:g} °C.", v=value, lo=lim.min, hi=lim.max), "/")
                elif off > 0:
                    out["temp:warn"] = ("temperature", _("Temperatur knapp außerhalb"), _("{v:.1f} °C liegt knapp außerhalb von {lo:g}–{hi:g} °C.", v=value, lo=lim.min, hi=lim.max), "/")
        except Exception:  # noqa: BLE001
            self.influx_down_since = self.influx_down_since or now
            if now - self.influx_down_since > DOWN_AFTER_S:
                out["down:influx"] = ("connection", _("InfluxDB nicht erreichbar"), _("Temperatur und Stromdaten sind nicht abrufbar."), "/")

        # ioBroker
        if ctl.io_ok or not ctl.updated:
            self.io_down_since = None
        else:
            self.io_down_since = self.io_down_since or now
            if now - self.io_down_since > DOWN_AFTER_S:
                out["down:iobroker"] = ("connection", _("ioBroker nicht erreichbar"), _("Geräte können nicht gelesen oder geschaltet werden."), "/steuerung")

        fs = get_failsafe().snapshot()
        if fs["tripped"]:
            why = _("wegen fehlender Temperaturwerte") if fs["reason"] == "no_data" else _("wegen Übertemperatur ({t} °C)", t=fs["temp"])
            out["failsafe"] = ("failsafe", _("Sicherheitsabschaltung"), _("Der Heizstab wurde {why} abgeschaltet und gesperrt.", why=why), "/")

        if ctl.wc_active and ctl.wc_changed and now - ctl.wc_changed / 1000 > WC_LONG_S:
            out["wc:long"] = ("waterchange_mode", _("Wasserwechsel-Modus noch aktiv"), _("Der Modus läuft seit über 2 Stunden. Vergessen zu beenden?"), "/wasser/wechsel")

        try:
            for a in (await water_reminders())["alerts"]:
                out["wv:" + a["text"]] = ("water_values", _("Wasserwert auffällig"), a["text"], "/wasser")
        except Exception:  # noqa: BLE001
            log.debug("Wasserwerte für Hinweise nicht lesbar", exc_info=True)
        return out

    # ------------------------------------------------------------ Versand
    async def tick(self) -> None:
        if not await asyncio.to_thread(push.subscription_count):
            return
        cfg = get_config().notifications
        active = await self.gather()
        now = time.time()
        for key, (cat, title, body, url) in active.items():
            if not getattr(cfg, cat, False):
                continue
            last = self.sent.get(key)
            if last is None or now - last >= cfg.repeat_hours * 3600:
                await push.send_all(title, body, tag=key, url=url)
                self.sent[key] = now
        for key in [k for k in self.sent if k not in active]:
            del self.sent[key]  # Zustand behoben: beim nächsten Auftreten wieder melden
        await self.maintenance_due()
        await self.digest()

    async def maintenance_due(self) -> None:
        """Wartungsaufgabe überfällig: einmal sofort melden (danach nur noch in der täglichen Übersicht)."""
        if not get_config().notifications.reminders:
            return
        from .api_maintenance import mark_notified

        for kind, name, days in await asyncio.to_thread(mark_notified):
            if kind == "due":
                await push.send_all(_("Wartung fällig"), _("{name} ist fällig.", name=name), tag=f"mt:{name}", url="/wartung")
            else:
                await push.send_all(_("Wartung bald fällig"), _("{name} ist in {n} Tagen fällig. Material rechtzeitig besorgen?", name=name, n=max(days, 0)), tag=f"mt:{name}", url="/wartung")

    async def digest(self) -> None:
        """Einmal täglich zur eingestellten Uhrzeit: fällige Aufgaben."""
        cfg = get_config()
        if not cfg.notifications.reminders:
            return
        local = datetime.now(ZoneInfo(cfg.app.timezone))
        today = local.strftime("%Y-%m-%d")
        if self.last_digest == today or local.strftime("%H:%M") < cfg.notifications.reminder_time:
            return
        from .api_water import reminders as water_reminders

        try:
            items = [i for i in (await water_reminders())["items"] if i["state"] != "ok"]
        except Exception:  # noqa: BLE001
            return
        self.last_digest = today
        if items:
            text = ", ".join(f"{i['name']} ({_('überfällig') if i['state'] == 'overdue' else _('bald fällig')})" for i in items)
            await push.send_all(_("Fällige Aufgaben"), text, tag="reminders", url="/wartung" if all(i["kind"] == "maintenance" for i in items) else "/wasser")

    async def run(self) -> None:
        await asyncio.sleep(20)
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("Benachrichtigungen fehlgeschlagen")
            await asyncio.sleep(60)


_notifier: Notifier | None = None


def get_notifier() -> Notifier:
    global _notifier
    if _notifier is None:
        _notifier = Notifier()
    return _notifier

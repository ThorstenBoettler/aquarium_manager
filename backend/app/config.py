"""Konfiguration: config.yaml (Struktur/IDs) + Umgebungsvariablen (Geheimnisse)."""
from __future__ import annotations

import copy
import ipaddress
from contextlib import closing
import json
import logging
import os
import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .i18n import _

log = logging.getLogger("aquarium.config")


class SeriesCfg(BaseModel):
    bucket: str
    measurement: str
    field: str = "value"
    filter_tags: dict[str, str] = Field(default_factory=dict)


class InfluxCfg(BaseModel):
    url: str = "http://localhost:8086"
    org: str = "home"
    temperature: SeriesCfg = SeriesCfg(bucket="iobroker", measurement="°C")
    app_bucket: str = "aquarium"


class TemperatureLimits(BaseModel):
    min: float = 24.0
    max: float = 27.0
    # Solltemperatur: gestrichelte Linie im Diagramm und (ab 2.9.2) Sollwert der Heizungsregelung
    target: float | None = 25.5
    # Außerhalb min/max, aber innerhalb dieser Toleranz = "Warnung", darüber "Alarm"
    warn_margin: float = 0.5
    # Messwert älter als X Minuten gilt als veraltet
    stale_after_min: int = 15


class AuthCfg(BaseModel):
    # users = Anmeldung mit Benutzerkonto ("pin" aus 1.x gilt genauso). none = ohne gespeicherte Einstellung ist der
    # Gastzugang an (ansehen ohne Anmeldung); Schalten braucht trotzdem ein Konto. Gastzugang ist in der App umschaltbar.
    mode: str = Field("users", pattern="^(users|pin|none)$")
    token_days: int = 90
    max_attempts: int = 5
    lockout_min: int = 5
    # Reverse Proxys (IP oder Netz, z. B. 192.168.1.5 oder 10.0.0.0/24), deren X-Forwarded-For für die
    # Login-Sperre ausgewertet wird. Leer = Header wird ignoriert (sicher, solange kein Proxy davor steht).
    trusted_proxies: list[str] = []

    @field_validator("trusted_proxies")
    @classmethod
    def _proxies(cls, v: list[str]) -> list[str]:
        out = []
        for entry in v:
            try:
                out.append(str(ipaddress.ip_network(str(entry).strip(), strict=False)))
            except ValueError:
                raise ValueError(f"keine gültige IP-Adresse oder kein Netz: {entry!r}") from None
        return out


class AppCfg(BaseModel):
    demo: bool = False  # Demo-Daten statt echter Influx/ioBroker (zum Ausprobieren)
    timezone: str = "Europe/Berlin"  # für Zeitpläne und Tageswerte
    db_path: str = "/var/lib/aquarium/aquarium.db"  # SQLite (Zeitpläne, später Wasserwechsel usw.)
    frontend_dir: str = "../frontend/dist/aquarium/browser"
    title: str = "Aquarium"
    api_docs: bool = False  # API-Dokumentation unter /api/docs (ohne Anmeldung lesbar, daher aus)


class IoBrokerCfg(BaseModel):
    url: str = "http://localhost:8093"
    poll_interval_s: int = 5
    timeout_s: float = 5.0


class MeterCfg(BaseModel):
    """Leistungs-/Zählerreihe in der InfluxDB (so wie ioBroker sie loggt)."""
    measurement: str
    bucket: str | None = None  # leer = Bucket der Temperatur (ioBroker-Bucket)
    field: str = "value"
    filter_tags: dict[str, str] = Field(default_factory=dict)
    unit: str = "Wh"  # nur für Energiezähler: Wh | kWh


class DeviceCfg(BaseModel):
    name: str
    switch_id: str
    confirm_off: bool = False  # Sicherheitsabfrage beim Ausschalten
    schedulable: bool = False  # Zeitpläne möglich
    off_waterchange: bool = False  # solange der Wasserwechsel-Modus läuft ausschalten (danach wieder wie vorher)
    off_feeding: bool = False      # während der Fütterung ausschalten
    power: MeterCfg | None = None   # aktuelle Leistung in W
    energy: MeterCfg | None = None  # Energiezähler
    state: MeterCfg | None = None   # von ioBroker geloggter Schaltzustand (füllt Lücken im Schaltprotokoll)


SMARTDRIFT_MIN_FLOW = 30  # kleinere Werte hebt die SmartDrift selbst auf 30 % an; 0 % = Pumpe aus


class PumpCfg(BaseModel):
    name: str = "Strömungspumpe"
    # Ansteuerung: "analog" = ein Datenpunkt 0–100 % (z. B. Shelly mit 0–10-V-Ausgang), "smartdrift" = direkt über den
    # ioBroker-Adapter aquamedic-smartdrift (Aqua Medic SmartDrift/EcoDrift im Heimnetz, ohne 0–10-V-Kabel)
    interface: str = Field("analog", pattern="^(analog|smartdrift)$")
    speed_id: str = ""  # nur bei "analog"
    smartdrift_instance: str = "aquamedic-smartdrift.0"  # nur bei "smartdrift"
    speed_min: int = 0
    speed_max: int = 100
    power: MeterCfg | None = None
    energy: MeterCfg | None = None
    # Drehzahl während Wasserwechsel-Modus bzw. Fütterung (leer = unverändert); danach Pumpenplan bzw. alter Wert
    waterchange_percent: int | None = Field(None, ge=0, le=100)
    feeding_percent: int | None = Field(None, ge=0, le=100)

    @model_validator(mode="after")
    def _check(self) -> "PumpCfg":
        self.speed_id = self.speed_id.strip()
        self.smartdrift_instance = self.smartdrift_instance.strip()
        if self.interface == "analog" and not self.speed_id:
            raise ValueError("speed_id: Datenpunkt der Drehzahl fehlt")
        if self.interface == "smartdrift":
            if not re.fullmatch(r"[a-z0-9_-]+\.\d+", self.smartdrift_instance):
                raise ValueError("smartdrift_instance: Adapter-Instanz wie „aquamedic-smartdrift.0“ erwartet")
            low = [p for p in (self.waterchange_percent, self.feeding_percent) if p is not None and 0 < p < SMARTDRIFT_MIN_FLOW]
            if low:
                raise ValueError(f"Die SmartDrift läuft mit mindestens {SMARTDRIFT_MIN_FLOW} %, 0 % schaltet sie aus. "
                                 f"Ungültig: {', '.join(f'{p} %' for p in low)}")
        return self

    @property
    def floor(self) -> int | None:
        """Kleinster Wert über 0, mit dem die Pumpe tatsächlich läuft (None = keine Untergrenze außer speed_min)."""
        return SMARTDRIFT_MIN_FLOW if self.interface == "smartdrift" else None

    def clamp(self, percent: float) -> int:
        """Wert, den die Pumpe bei diesem Sollwert tatsächlich annimmt: begrenzt auf speed_min/speed_max, bei der
        SmartDrift werden Werte unter 30 % zu 30 % (das täte die Pumpe sonst selbst, und Pumpenplan, Szenen und
        Wasserwechsel/Fütterung würden die Abweichung für eine Änderung von außen halten)."""
        v = int(round(min(self.speed_max, max(self.speed_min, percent))))
        if self.floor and 0 < v < self.floor:
            v = self.floor
        return v


class FeedingCfg(BaseModel):
    trigger_id: str  # true = starten, false = abbrechen
    active_id: str
    remaining_id: str
    # True: die App steuert den Ablauf selbst (Aktiv-Status, Restzeit, Ende nach duration_min) und braucht kein
    # ioBroker-Skript; sie reagiert weiter auf den Trigger. False: ein ioBroker-Skript setzt Aktiv-Status und Restzeit.
    managed: bool = False
    duration_min: int = Field(10, ge=1, le=60)


class WaterchangeCfg(BaseModel):
    trigger_id: str  # true = Wasserwechsel-Modus starten, false = beenden
    active_id: str   # Status (wird nicht automatisch zurückgesetzt, kein Timer)
    managed: bool = False  # True: die App setzt den Aktiv-Status selbst (kein ioBroker-Skript nötig)


class FailsafeCfg(BaseModel):
    """Zusätzliche Software-Absicherung des Heizstabs. Ersetzt NICHT den Hardware-Schutz (Thermostat/Shelly/ioBroker)."""
    enabled: bool = False
    device: str = "heater"           # Schlüssel in "devices"
    max_temp: float = 28.0           # ab hier wird abgeschaltet
    release_temp: float = 27.5       # erst darunter ist der Heizstab wieder freigegeben
    off_if_no_data_min: int | None = None  # Messwert so lange fehlt -> abschalten (leer = aus)
    interval_s: int = 30


class HeatingCfg(BaseModel):
    """Temperaturgeführte Heizung: die App schaltet den Heizstab nach Soll-Temperatur statt nach Zeitplan.
    Leeres `device` = aus (der Heizstab regelt wie bisher mit seinem eigenen Thermostat)."""
    device: str | None = None                       # Schlüssel in "devices", das Gerät mit der Rolle Heizstab
    hysteresis_c: float = Field(0.2, ge=0.05, le=2)  # unter Soll − Abstand an, über Soll + Abstand aus
    min_on_min: float = Field(2, ge=0, le=60)       # Mindestlaufzeit (schont das Relais)
    min_off_min: float = Field(2, ge=0, le=60)      # Mindestpause
    manual_pause_min: int = Field(30, ge=1, le=1440)  # manuelles Schalten pausiert die Regelung so lange
    no_data_min: int = Field(10, ge=2, le=240)      # so lange kein Messwert -> Heizstab aus und Alarm
    max_on_min: int = Field(120, ge=10, le=1440)    # längste Laufzeit am Stück, danach aus und Alarm
    # Nach einem Wasserwechsel (Modus beendet oder Wasserwechsel eingetragen) braucht frisches, kaltes Wasser länger:
    # so viele Stunden gilt stattdessen das höhere Limit.
    waterchange_max_on_min: int = Field(480, ge=10, le=2880)
    waterchange_window_h: float = Field(12, ge=0, le=72)
    retry_after_min: int = Field(60, ge=0, le=1440)  # nach Abschaltung wegen Laufzeit erneut versuchen (0 = nur von Hand)
    interval_s: int = Field(30, ge=5, le=300)

    @field_validator("device")
    @classmethod
    def _device(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class SchedulerCfg(BaseModel):
    interval_s: int = 30  # so oft wird Soll- mit Ist-Zustand abgeglichen
    # true: Schalten von außen (Shelly-App, Taster) übersteuert den Zeitplan bis zum nächsten Schaltpunkt.
    # false: nur Schalten in dieser App übersteuert; alles andere wird vom Zeitplan zurückgesetzt.
    external_overrides: bool = True


class TankCfg(BaseModel):
    volume_l: float | None = 450.0


class LocationCfg(BaseModel):
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)

    @property
    def set(self) -> bool:
        return self.latitude is not None and self.longitude is not None


class TapwaterCfg(BaseModel):
    kh: float | None = Field(None, ge=0)
    gh: float | None = Field(None, ge=0)
    ph: float | None = Field(None, ge=0, le=14)


class SaltCfg(BaseModel):
    """Herstellerangabe: `grams` Gramm Salz in `liters` Litern Wasser erhöhen KH um `delta_kh` und GH um `delta_gh` (°dH)."""
    name: str = "Mineralsalz"
    grams: float | None = Field(None, gt=0)
    liters: float | None = Field(None, gt=0)
    delta_kh: float | None = None
    delta_gh: float | None = None


class WaterCostCfg(BaseModel):
    price_eur_m3: float | None = Field(None, ge=0)   # Frischwasser pro m³
    sewage_eur_m3: float | None = Field(None, ge=0)  # Abwasser pro m³ (optional, wird addiert)


class PriceSourcesCfg(BaseModel):
    """Preise von außen über ioBroker (z. B. dynamischer Strompreis). Leer = fester Preis aus der Konfiguration."""
    electricity_id: str | None = None
    electricity_unit: str = Field("EUR", pattern="^(EUR|ct)$")  # EUR = €/kWh, ct = ct/kWh
    water_id: str | None = None    # €/m³
    sewage_id: str | None = None   # €/m³ (wird zum Wasserpreis addiert)


class NotificationsCfg(BaseModel):
    contact: str = "mailto:admin@example.com"  # Pflichtangabe für Push-Dienste (VAPID), bitte eigene Adresse eintragen
    temperature: bool = True       # Temperatur außerhalb des Bereichs / veralteter Messwert
    failsafe: bool = True          # Sicherheitsabschaltung des Heizstabs
    reminders: bool = True         # Tägliche Zusammenfassung fälliger Aufgaben
    water_values: bool = True      # Wasserwert außerhalb des Sollbereichs
    waterchange_mode: bool = True  # Wasserwechsel-Modus länger als 2 Stunden aktiv
    connection: bool = True        # ioBroker oder InfluxDB länger nicht erreichbar
    supplies: bool = True          # Vorrat geht zur Neige (Futter, Dünger ...) oder läuft ab
    heating: bool = True           # Heizungsregelung: kein Messwert oder Heizstab läuft zu lange
    system: bool = True            # App selbst: Hintergrundaufgabe hängt, automatische Sicherung fehlgeschlagen
    pump: bool = True              # Strömungspumpe über SmartDrift-Adapter: meldet Fehler oder ist nicht verbunden
    reminder_time: str = Field("09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    repeat_hours: int = Field(6, ge=1, le=48)  # Wiederholung bei anhaltendem Alarm
    all_clear: bool = True         # Entwarnung senden, sobald ein Alarm vorbei ist
    connection_after_min: int = Field(10, ge=1, le=1440)  # ioBroker/InfluxDB so lange weg, bevor gemeldet wird
    # Temperatur-Alarm endet erst, wenn der Wert so weit (°C) wieder innerhalb liegt (verhindert Flattern am Grenzwert)
    hysteresis_c: float = Field(0.3, ge=0, le=2)
    # Wasserwechsel-Modus: Der Fühler hängt meist an der Luft. Temperaturalarme (knapp außerhalb/Alarmbereich) ruhen,
    # solange der Modus läuft, und danach noch so viele Minuten, bis sich das frische Wasser angeglichen hat.
    waterchange_temp_pause: bool = True
    waterchange_temp_after_min: int = Field(30, ge=0, le=240)
    # Urlaubsmodus: täglicher Statusbericht und strengere Alarmzeiten, solange ein Urlaub läuft
    vacation_report_time: str = Field("19:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    vacation_repeat_hours: int = Field(2, ge=1, le=48)          # Wiederholung bei anhaltendem Alarm
    vacation_connection_after_min: int = Field(5, ge=1, le=1440)  # ioBroker/InfluxDB-Ausfall schneller melden

    @field_validator("contact")
    @classmethod
    def _contact(cls, v: str) -> str:
        v = v.strip()
        if v.startswith(("mailto:", "https://")):
            return v
        if "@" in v:
            return "mailto:" + v
        raise ValueError("E-Mail-Adresse oder https-Adresse erwartet")


class OpenWaSendCfg(BaseModel):
    """Welche Meldungen zusätzlich per WhatsApp gehen (Schlüssel wie in notifications). Standard: Alarme,
    Entwarnungen und Urlaubsbericht ja, Erinnerungen und Vorrat nein."""
    temperature: bool = True
    failsafe: bool = True
    heating: bool = True
    water_values: bool = True
    waterchange_mode: bool = True
    connection: bool = True
    system: bool = True
    pump: bool = True
    vacation: bool = True    # Urlaubsbericht und Zusammenfassung danach
    reminders: bool = False  # Wartung fällig, tägliche Übersicht
    supplies: bool = False   # Vorrat nachkaufen / Haltbarkeit
    all_clear: bool = True   # Entwarnung für einen per WhatsApp gemeldeten Alarm


class OpenWaCfg(BaseModel):
    """Benachrichtigungen zusätzlich per WhatsApp über ein selbst betriebenes OpenWA (ab 2.29.0, app/whatsapp.py).

    `url`: Adresse von OpenWA ohne /api (z. B. http://192.168.1.20:2785). `session_id`: UUID der WhatsApp-Sitzung.
    `target`: genau ein Empfänger, Telefonnummer mit Ländervorwahl oder Gruppen-ID; gespeichert wird die Chat-ID
    (491711234567@c.us bzw. …@g.us). Der API-Token steht nicht hier: Er wird in der App eingegeben und verschlüsselt in
    der Datenbank gespeichert, oder er steht in AQUARIUM_OPENWA_TOKEN. `monitor`: Push „WhatsApp-Versand gestört“, wenn
    OpenWA oder die Sitzung `monitor_after_min` Minuten lang nicht geht."""
    enabled: bool = False
    url: str | None = None
    session_id: str | None = None
    session_name: str | None = None  # nur Anzeige
    target: str | None = None
    target_name: str | None = None   # nur Anzeige (Name der Gruppe)
    send: OpenWaSendCfg = OpenWaSendCfg()
    monitor: bool = True
    monitor_after_min: int = Field(15, ge=1, le=1440)
    max_per_hour: int = Field(20, ge=1, le=200)

    @field_validator("url", "session_id", "session_name", "target", "target_name", mode="before")
    @classmethod
    def _blank(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.rstrip("/")
        if v.lower().endswith("/api"):
            v = v[:-4].rstrip("/")
        try:
            u = urlsplit(v)
            u.port  # noqa: B018 - wirft bei ungültigem Port
        except ValueError:
            raise ValueError(_("Adresse wie http://192.168.1.20:2785 erwartet")) from None
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ValueError(_("Adresse wie http://192.168.1.20:2785 erwartet"))
        return v

    @field_validator("session_id")
    @classmethod
    def _session(cls, v: str | None) -> str | None:
        if v is not None and not re.fullmatch(r"[A-Za-z0-9-]{1,128}", v):
            raise ValueError(_("Nur Buchstaben, Ziffern und Bindestriche erlaubt (die UUID der Sitzung aus OpenWA)"))
        return v

    @field_validator("target")
    @classmethod
    def _target(cls, v: str | None) -> str | None:
        if v is None:
            return v
        from .whatsapp import normalize_target

        return normalize_target(v)

    @model_validator(mode="after")
    def _complete(self) -> OpenWaCfg:
        if self.enabled and not (self.url and self.session_id and self.target):
            raise ValueError(_("Für WhatsApp werden Server-URL, Sitzung (Session ID) und Empfänger gebraucht."))
        return self


class LabcomParamCfg(BaseModel):
    """Zuordnung eines Wasserwerts zu einem Parameter in LabCom."""
    parameter: str = Field(min_length=1, max_length=120)  # Name in LabCom, z. B. "PL pH"
    limits: bool = True  # Grenzwerte aus LabCom nehmen, wenn dort welche stehen (sonst die eigenen)
    factor: float | None = Field(None, gt=0, le=100_000)  # Umrechnung von Hand, leer = automatisch nach Einheit
    # Skalierungsfaktor für den Messwert (2.33.0), zusätzlich zur Umrechnung, z. B. 2 bei 1:1 verdünnter Probe. Gilt nur
    # für neue Messungen und nicht für die Grenzwerte aus LabCom
    scale: float = Field(1.0, gt=0, le=100_000)
    # Messung unter dem Messbereich (UnderRange) als 0 übernehmen statt ignorieren (2.34.0), z. B. bei Nitrit
    under_zero: bool = False


class LabcomCfg(BaseModel):
    """Wasserwerte aus der LabCom-Cloud (Photometer PoolLab/PrimeLab, app/labcom.py): je zugeordnetem Parameter holt die
    App den letzten Messwert. `account_id`: Messstelle (Account) in LabCom. `parameters`: Schlüssel des Wasserwerts
    (z. B. ph) -> Parameter in LabCom. Der API-Token steht nicht hier, sondern verschlüsselt in der Datenbank oder in
    AQUARIUM_LABCOM_TOKEN."""
    enabled: bool = False
    account_id: int | None = Field(None, ge=0)
    account_name: str | None = Field(None, max_length=200)  # nur Anzeige
    interval_min: int = Field(15, ge=5, le=1440)
    parameters: dict[str, LabcomParamCfg] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _complete(self) -> LabcomCfg:
        if self.enabled and (self.account_id is None or not self.parameters):
            raise ValueError(_("Für LabCom bitte eine Messstelle auswählen und mindestens einen Wasserwert zuordnen."))
        return self


class DisplayCfg(BaseModel):
    """Anzeige: Temperatureinheit. Gespeichert und gerechnet wird immer in °C, umgerechnet wird nur für die Anzeige."""
    temperature_unit: str = Field("C", pattern="^(C|F)$")


class TemperatureSourceCfg(BaseModel):
    """Datenpunkt des Temperatursensors und Sensorüberwachung (ab 2.27.0, app/sensor_watch.py).

    `fallback_state`: Liefert die InfluxDB nichts (Ausfall oder veralteter Wert), liest die App die Temperatur direkt
    aus diesem ioBroker-Datenpunkt. Gilt für Heizungsregelung, Sicherheitsabschaltung, Alarme und Übersicht.

    Sensorüberwachung (jede Prüfung einzeln, leer = aus): `shelly_url` fragt den Fühler direkt am Shelly ab (ab Gen2,
    RPC Temperature.GetStatus) und liefert dann auch den aktuellen Wert; `online_state` ist der Erreichbarkeits-Datenpunkt
    des Geräts in ioBroker; `heartbeat_state` ein Datenpunkt, dessen Zeitstempel sich regelmäßig ändert (beim Shelly-Adapter
    `<Gerät>.uptime`). `on_fault`: Heizstab bei einem Ausfall anlassen und seinem eingebauten Regler/Begrenzer überlassen
    (thermostat) oder ausschalten (off)."""
    fallback_state: str | None = None
    shelly_url: str | None = None
    shelly_component: int = Field(100, ge=0, le=999)        # Komponente temperature:<id>, Add-on-Fühler ab 100
    online_state: str | None = None
    heartbeat_state: str | None = None
    heartbeat_timeout_min: int = Field(3, ge=1, le=60)      # Lebenszeichen so lange unverändert = Ausfall
    notify_after_min: int = Field(1, ge=0, le=60)           # Ausfall so lange am Stück, bevor gemeldet wird
    on_fault: str = Field("thermostat", pattern="^(thermostat|off)$")

    @field_validator("fallback_state", "online_state", "heartbeat_state")
    @classmethod
    def _state(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("shelly_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        v = (v or "").strip().rstrip("/")
        if not v:
            return None
        if "://" not in v:
            v = "http://" + v  # „172.16.1.50“ reicht
        if not v.startswith(("http://", "https://")):
            raise ValueError("Adresse muss mit http:// oder https:// beginnen")
        return v

    def monitored(self) -> bool:
        """Ist mindestens eine Prüfung der Sensorüberwachung eingerichtet?"""
        return bool(self.shelly_url or self.online_state or self.heartbeat_state)


class HeartbeatCfg(BaseModel):
    """Lebenszeichen nach außen: Solange alle Hintergrundaufgaben laufen, meldet sich die App regelmäßig bei einem
    externen Wächter (healthchecks.io, Uptime Kuma „Push“ …) und/oder schreibt die Uhrzeit in einen ioBroker-Datenpunkt.
    Bleibt das Lebenszeichen aus (App abgestürzt, hängt, LXC aus), schlägt der Wächter Alarm."""
    url: str | None = None             # wird per GET aufgerufen
    iobroker_state: str | None = None  # bekommt die aktuelle Zeit in ms
    interval_s: int = Field(60, ge=30, le=600)

    @field_validator("url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v:
            return None
        if not v.startswith(("http://", "https://")):
            raise ValueError("Adresse muss mit http:// oder https:// beginnen")
        return v

    @field_validator("iobroker_state")
    @classmethod
    def _state(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class BackupCfg(BaseModel):
    """Tägliche automatische Sicherung der Datenbank (Einstellungen → Sicherung)."""
    auto: bool = True
    time: str = Field("03:30", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    keep_days: int = Field(7, ge=1, le=90)    # die letzten n Tage je eine Sicherung
    keep_weeks: int = Field(4, ge=0, le=52)   # dazu je Woche die letzte, so viele Wochen zurück
    copy_to: str | None = None                # zusätzlich hierhin kopieren (z. B. eingehängte NAS-Freigabe)

    @field_validator("copy_to")
    @classmethod
    def _copy_to(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v:
            return None
        if not v.startswith("/"):
            raise ValueError("Bitte einen absoluten Pfad angeben, z. B. /mnt/nas/aquarium")
        return v.rstrip("/") or "/"


class UpdatesCfg(BaseModel):
    """Hinweis auf neue Versionen (Abfrage der GitHub-Releases, nur Admins sehen ihn)."""
    enabled: bool = True
    repo: str = Field("ThorstenBoettler/aquarium_manager", pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    interval_h: int = Field(12, ge=1, le=168)  # so oft wird höchstens nachgefragt


class FeaturesCfg(BaseModel):
    """Funktionen, die sich unter Einstellungen → Funktionen abschalten lassen. Aus = ausgeblendet, Schnittstellen
    gesperrt, Hintergrundaufgaben ruhen; die Daten bleiben erhalten."""
    scenes: bool = True       # Szenen (auch zeitgesteuerte)
    vacation: bool = True     # Urlaubsmodus mit Statusbericht
    journal: bool = True      # Tagebuch (und Markierungen in den Diagrammen)
    stock: bool = True        # Bestandsbuch
    maintenance: bool = True  # Wartungsaufgaben und -erinnerungen
    supplies: bool = True     # Vorrat (Abbuchen, Einkaufsliste, Nachkauf-Hinweise)
    export: bool = True       # CSV-Export (die Datenbank-Sicherung bleibt)


class Config(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _one_target(cls, data: object) -> object:
        """Bis 2.9.1 hatte die Heizungsregelung eine eigene Solltemperatur (heating.target_c). Seit 2.9.2 gibt es nur
        noch temperature_limits.target. Ein alter Wert wird übernommen, wenn ein Heizstab geregelt wird."""
        if isinstance(data, dict) and isinstance(data.get("heating"), dict) and "target_c" in data["heating"]:
            heating = dict(data["heating"])
            old = heating.pop("target_c")
            data = {**data, "heating": heating}
            if heating.get("device") and old is not None:
                data["temperature_limits"] = {**(data.get("temperature_limits") or {}), "target": old}
        return data

    def heater_key(self) -> str | None:
        """Gerät mit der Rolle Heizstab (nur wenn es auch in den Geräten existiert)."""
        key = self.heating.device
        return key if key and key in self.devices else None

    def failsafe_device(self) -> str:
        """Die Sicherheitsabschaltung gilt dem Heizstab der Regelung, sonst dem eigens eingestellten Gerät."""
        return self.heater_key() or self.failsafe.device

    app: AppCfg = AppCfg()
    influx: InfluxCfg = InfluxCfg()
    iobroker: IoBrokerCfg = IoBrokerCfg()
    devices: dict[str, DeviceCfg] = Field(default_factory=dict)
    pump: PumpCfg | None = None
    feeding: FeedingCfg | None = None
    waterchange: WaterchangeCfg | None = None
    failsafe: FailsafeCfg = FailsafeCfg()
    heating: HeatingCfg = HeatingCfg()
    scheduler: SchedulerCfg = SchedulerCfg()
    electricity_price_eur_kwh: float = 0.35
    tank: TankCfg = TankCfg()
    water: WaterCostCfg = WaterCostCfg()
    price_sources: PriceSourcesCfg = PriceSourcesCfg()
    location: LocationCfg = LocationCfg()
    tapwater: TapwaterCfg = TapwaterCfg()
    salt: SaltCfg = SaltCfg()
    salt2: SaltCfg = SaltCfg(name="Mineralsalz 2")  # optional zweites Salz, kombinierbar mit dem ersten
    notifications: NotificationsCfg = NotificationsCfg()
    openwa: OpenWaCfg = OpenWaCfg()
    labcom: LabcomCfg = LabcomCfg()
    temperature_limits: TemperatureLimits = TemperatureLimits()
    auth: AuthCfg = AuthCfg()
    updates: UpdatesCfg = UpdatesCfg()
    display: DisplayCfg = DisplayCfg()
    features: FeaturesCfg = FeaturesCfg()
    temperature_source: TemperatureSourceCfg = TemperatureSourceCfg()
    heartbeat: HeartbeatCfg = HeartbeatCfg()
    backup: BackupCfg = BackupCfg()


DEMO_DEVICES = {
    "heater": DeviceCfg(name="Heizstab", switch_id="demo.heater", power=MeterCfg(measurement="demo")),
    "filter": DeviceCfg(name="Filter", switch_id="demo.filter", confirm_off=True, power=MeterCfg(measurement="demo")),
    "light": DeviceCfg(name="Licht", switch_id="demo.light", schedulable=True, power=MeterCfg(measurement="demo")),
    "uvc": DeviceCfg(name="UV-C Klärer", switch_id="demo.uvc", confirm_off=True, power=MeterCfg(measurement="demo")),
}


class Secrets(BaseModel):
    iobroker_user: str = ""
    iobroker_pass: str = ""
    influx_token: str = ""
    pin_hash: str = ""
    secret_key: str = ""
    github_token: str = ""  # optional: Lesezugriff für den Update-Hinweis bei privatem Repository
    shelly_pass: str = ""   # optional: Passwort des Shellys für die Direktabfrage (nur bei eingeschaltetem Shelly-Login)
    openwa_token: str = ""  # optional: API-Token für OpenWA (WhatsApp); sonst in der App eingegeben (verschlüsselt in der DB)
    labcom_token: str = ""  # optional: API-Token für die LabCom-Cloud (Wasserwerte); sonst wie bei OpenWA in der App


# ---------------------------------------------------------------------------
# Einstellungen aus der Einstellungsseite liegen als JSON in der SQLite-Datenbank und überschreiben je Abschnitt
# die config.yaml. Verbindungsdaten (URLs, Org, Auth) und Geheimnisse bleiben bewusst nur in Datei/Umgebung.
# Abschnitt -> (Pfad im Config-Dict, sofort wirksam ohne Neustart)
SECTIONS: dict[str, tuple[tuple[str, ...], bool]] = {
    "tank": (("tank",), True),
    "electricity": (("electricity_price_eur_kwh",), True),
    "location": (("location",), True),
    "water": (("water",), True),
    "price_sources": (("price_sources",), True),
    "tapwater": (("tapwater",), True),
    "salt": (("salt",), True),
    "salt2": (("salt2",), True),
    "notifications": (("notifications",), True),
    "openwa": (("openwa",), True),
    "labcom": (("labcom",), True),
    "temperature_limits": (("temperature_limits",), True),
    "temperature_series": (("influx", "temperature"), False),
    "devices": (("devices",), False),
    "pump": (("pump",), False),
    "feeding": (("feeding",), False),
    "waterchange": (("waterchange",), False),
    "failsafe": (("failsafe",), False),
    "heating": (("heating",), True),
    "scheduler": (("scheduler",), False),
    "updates": (("updates",), True),
    "display": (("display",), True),
    "features": (("features",), True),
    "temperature_source": (("temperature_source",), True),
    "heartbeat": (("heartbeat",), True),
    "backup": (("backup",), True),
}
_mem_overrides: dict[str, object] = {}  # Demo-Modus (Datenbank im Speicher)


def _yaml_path() -> Path:
    return Path(os.environ.get("AQUARIUM_CONFIG", "/etc/aquarium/config.yaml"))


def raw_yaml() -> dict:
    path = _yaml_path()
    if not path.exists():
        raise RuntimeError(f"Config nicht gefunden: {path} (Pfad per AQUARIUM_CONFIG setzen)")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


# Pfade, die eine Umgebungsvariable vorgibt (z. B. im Docker-Container). Sie haben Vorrang vor config.yaml;
# ohne Variable gilt wie bisher config.yaml bzw. der Standardwert.
ENV_PATHS = {"db_path": "AQUARIUM_DB_PATH", "frontend_dir": "AQUARIUM_FRONTEND_DIR"}


def _env_paths(data: dict) -> dict:
    """config.yaml-Daten mit den per Umgebungsvariable gesetzten Pfaden unter app.*."""
    env = {key: os.environ[var].strip() for key, var in ENV_PATHS.items() if os.environ.get(var, "").strip()}
    if not env:
        return data
    return {**data, "app": {**(data.get("app") or {}), **env}}


def _db_path(data: dict) -> str:
    app = _env_paths(data).get("app") or {}
    if app.get("demo") and "db_path" not in app:
        return ":memory:"
    return app.get("db_path") or AppCfg().db_path


def read_overrides(data: dict | None = None) -> dict[str, object]:
    data = data if data is not None else raw_yaml()
    path = _db_path(data)
    if path == ":memory:":
        return dict(_mem_overrides)
    if not Path(path).exists():
        return {}
    try:
        with closing(sqlite3.connect(path)) as con:
            rows = con.execute("SELECT section, value FROM config_overrides").fetchall()
        return {sec: json.loads(val) for sec, val in rows if sec in SECTIONS}
    except sqlite3.Error:  # Tabelle existiert noch nicht
        return {}


def write_override(section: str, value: object, reset: bool = False) -> None:
    path = _db_path(raw_yaml())
    if path == ":memory:":
        _mem_overrides.pop(section, None) if reset else _mem_overrides.__setitem__(section, value)
        return
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    # closing(): der Kontextmanager von sqlite3 schreibt nur fest, schließen muss man selbst
    with closing(sqlite3.connect(path, timeout=15)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS config_overrides (section TEXT PRIMARY KEY, value TEXT NOT NULL)")
        if reset:
            con.execute("DELETE FROM config_overrides WHERE section = ?", (section,))
        else:
            con.execute("INSERT INTO config_overrides(section, value) VALUES (?, ?) "
                        "ON CONFLICT(section) DO UPDATE SET value = excluded.value", (section, json.dumps(value)))


def apply_overrides(data: dict, overrides: dict[str, object]) -> dict:
    out = copy.deepcopy(data)
    for section, value in overrides.items():
        path, _ = SECTIONS[section]
        node = out
        for key in path[:-1]:
            node = node.setdefault(key, {}) if isinstance(node.get(key), dict) or key not in node else node[key]
        node[path[-1]] = value
    return out


def section_value(cfg: Config, section: str) -> object:
    """Aktueller Wert eines Abschnitts als JSON-taugliche Struktur (für die Einstellungsseite)."""
    path, _ = SECTIONS[section]
    node: object = cfg
    for key in path:
        node = getattr(node, key)
    if section == "electricity":
        return {"price_eur_kwh": node}
    return node.model_dump() if isinstance(node, BaseModel) else {k: v.model_dump() for k, v in node.items()} if isinstance(node, dict) else node


def to_raw_value(section: str, value: object) -> object:
    """Wert der Einstellungsseite -> Wert im Config-Dict."""
    return value["price_eur_kwh"] if section == "electricity" and isinstance(value, dict) else value


def _finish(cfg: Config, data: dict) -> Config:
    if cfg.app.demo:  # Demo-Modus funktioniert auch mit minimaler Config
        if "db_path" not in (data.get("app") or {}):
            cfg.app.db_path = ":memory:"
        if not cfg.devices:
            cfg.devices = dict(DEMO_DEVICES)
        cfg.pump = cfg.pump or PumpCfg(speed_id="demo.pump", power=MeterCfg(measurement="demo"))
        if not cfg.price_sources.electricity_id:  # Demo: dynamischer Strompreis zum Ausprobieren
            cfg.price_sources = PriceSourcesCfg(electricity_id="demo.price.electricity")
        if cfg.water.price_eur_m3 is None:
            cfg.water = WaterCostCfg(price_eur_m3=2.1, sewage_eur_m3=2.8)
        cfg.waterchange = cfg.waterchange or WaterchangeCfg(trigger_id="demo.wc.trigger", active_id="demo.wc.active")
        cfg.feeding = cfg.feeding or FeedingCfg(trigger_id="demo.feed.trigger", active_id="demo.feed.active", remaining_id="demo.feed.remaining")
        if "temperature_source" not in data:  # Demo: Sensorüberwachung mit simuliertem Shelly (sensor_watch)
            cfg.temperature_source = TemperatureSourceCfg(
                fallback_state="demo.temp", shelly_url="http://demo-shelly.local", shelly_component=100,
                online_state="demo.temp.online", heartbeat_state="demo.temp.uptime")
        if "openwa" not in data:  # Demo: simuliertes OpenWA (app/whatsapp.py), zum Ausprobieren nur einschalten
            from .whatsapp import DEMO_SESSION, DEMO_URL

            cfg.openwa = OpenWaCfg(url=DEMO_URL, session_id=DEMO_SESSION, session_name="aquarium", target="491711234567@c.us")
        if "labcom" not in data:  # Demo: simulierte LabCom-Cloud (app/labcom.py), zum Ausprobieren nur einschalten
            from .labcom import demo_config

            cfg.labcom = demo_config()
    return cfg


def build_config(overrides: dict[str, object] | None = None) -> Config:
    data = _env_paths(raw_yaml())
    ov = read_overrides(data) if overrides is None else overrides
    merged = apply_overrides(data, {k: to_raw_value(k, v) for k, v in ov.items()})
    return _finish(Config.model_validate(merged), merged)


# Gespeicherte Abschnitte, die beim letzten Laden ungültig waren (Abschnitt -> Fehlertext); Anzeige unter System
invalid_sections: dict[str, str] = {}


def error_text(e: ValidationError) -> str:
    """Kurze Fehlerbeschreibung („feld.unterfeld: Meldung; …“) für Log und Oberfläche."""
    return "; ".join(f"{'.'.join(str(x) for x in err['loc'])}: {err['msg'].replace('Value error, ', '')}"
                     for err in e.errors())


def valid_overrides() -> dict[str, object]:
    """Gespeicherte Einstellungen, die zusammen mit der config.yaml gültig sind.

    Passt ein Abschnitt nicht (z. B. nach einem Update mit strengeren Regeln), wird nur dieser übergangen und in
    `invalid_sections` vermerkt; alle anderen gelten weiter. Bis 2.15 fielen dann alle Einstellungen aus der App weg,
    auch die Rolle Heizstab."""
    overrides = read_overrides()
    try:
        build_config(overrides)
        invalid_sections.clear()
        return overrides
    except ValidationError:
        pass
    good: dict[str, object] = {}
    bad: dict[str, str] = {}
    for section, value in overrides.items():
        try:
            build_config({**good, section: value})
            good[section] = value
        except ValidationError as e:
            bad[section] = error_text(e)
            log.error("Gespeicherte Einstellung „%s“ ist ungültig und wird ignoriert: %s", section, bad[section])
    invalid_sections.clear()
    invalid_sections.update(bad)
    return good


@lru_cache
def get_config() -> Config:
    return build_config(valid_overrides())


@lru_cache
def get_secrets() -> Secrets:
    return Secrets(
        iobroker_user=os.environ.get("IOBROKER_USER", ""),
        iobroker_pass=os.environ.get("IOBROKER_PASS", ""),
        influx_token=os.environ.get("INFLUX_TOKEN", ""),
        pin_hash=os.environ.get("AQUARIUM_PIN_HASH", ""),
        secret_key=os.environ.get("AQUARIUM_SECRET_KEY", ""),
        github_token=os.environ.get("AQUARIUM_GITHUB_TOKEN", "").strip(),
        shelly_pass=os.environ.get("AQUARIUM_SHELLY_PASS", ""),
        openwa_token=os.environ.get("AQUARIUM_OPENWA_TOKEN", "").strip(),
        labcom_token=os.environ.get("AQUARIUM_LABCOM_TOKEN", "").strip(),
    )

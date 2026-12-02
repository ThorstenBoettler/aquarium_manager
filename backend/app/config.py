"""Konfiguration: config.yaml (Struktur/IDs) + Umgebungsvariablen (Geheimnisse)."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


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
    target: float | None = 25.5  # Zielwert (gestrichelte Linie im Diagramm)
    # Außerhalb min/max, aber innerhalb dieser Toleranz = "Warnung", darüber "Alarm"
    warn_margin: float = 0.5
    # Messwert älter als X Minuten gilt als veraltet
    stale_after_min: int = 15


class AuthCfg(BaseModel):
    mode: str = "pin"  # pin | none
    token_days: int = 90
    max_attempts: int = 5
    lockout_min: int = 5


class AppCfg(BaseModel):
    demo: bool = False  # Demo-Daten statt echter Influx/ioBroker (zum Ausprobieren)
    timezone: str = "Europe/Berlin"  # für Zeitpläne und Tageswerte
    db_path: str = "/var/lib/aquarium/aquarium.db"  # SQLite (Zeitpläne, später Wasserwechsel usw.)
    frontend_dir: str = "../frontend/dist/aquarium/browser"
    title: str = "Aquarium"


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
    schedulable: bool = False  # Zeitpläne möglich (Phase 4)
    power: MeterCfg | None = None   # aktuelle Leistung in W (Phase 5)
    energy: MeterCfg | None = None  # Energiezähler (Phase 5)


class PumpCfg(BaseModel):
    name: str = "Strömungspumpe"
    speed_id: str
    speed_min: int = 0
    speed_max: int = 100
    power: MeterCfg | None = None
    energy: MeterCfg | None = None


class FeedingCfg(BaseModel):
    trigger_id: str  # true = starten, false = abbrechen
    active_id: str
    remaining_id: str


class WaterchangeCfg(BaseModel):
    trigger_id: str  # true = Wasserwechsel-Modus starten, false = beenden
    active_id: str   # Status (wird nicht automatisch zurückgesetzt, kein Timer)


class FailsafeCfg(BaseModel):
    """Zusätzliche Software-Absicherung des Heizstabs. Ersetzt NICHT den Hardware-Schutz (Thermostat/Shelly/ioBroker)."""
    enabled: bool = False
    device: str = "heater"           # Schlüssel in "devices"
    max_temp: float = 28.0           # ab hier wird abgeschaltet
    release_temp: float = 27.5       # erst darunter ist der Heizstab wieder freigegeben
    off_if_no_data_min: int | None = None  # Messwert so lange fehlt -> abschalten (leer = aus)
    interval_s: int = 30


class SchedulerCfg(BaseModel):
    interval_s: int = 30  # so oft wird Soll- mit Ist-Zustand abgeglichen
    # true: Schalten von außen (Shelly-App, Taster) übersteuert den Zeitplan bis zum nächsten Schaltpunkt.
    # false: nur Schalten in dieser App übersteuert; alles andere wird vom Zeitplan zurückgesetzt.
    external_overrides: bool = True


class TankCfg(BaseModel):
    volume_l: float | None = 450.0


class Config(BaseModel):
    app: AppCfg = AppCfg()
    influx: InfluxCfg = InfluxCfg()
    iobroker: IoBrokerCfg = IoBrokerCfg()
    devices: dict[str, DeviceCfg] = Field(default_factory=dict)
    pump: PumpCfg | None = None
    feeding: FeedingCfg | None = None
    waterchange: WaterchangeCfg | None = None
    failsafe: FailsafeCfg = FailsafeCfg()
    scheduler: SchedulerCfg = SchedulerCfg()
    electricity_price_eur_kwh: float = 0.35
    tank: TankCfg = TankCfg()
    temperature_limits: TemperatureLimits = TemperatureLimits()
    auth: AuthCfg = AuthCfg()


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


@lru_cache
def get_config() -> Config:
    path = Path(os.environ.get("AQUARIUM_CONFIG", "/etc/aquarium/config.yaml"))
    if not path.exists():
        raise RuntimeError(f"Config nicht gefunden: {path} (Pfad per AQUARIUM_CONFIG setzen)")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg = Config.model_validate(data)
    if cfg.app.demo:  # Demo-Modus funktioniert auch mit minimaler Config
        if "db_path" not in (data.get("app") or {}):
            cfg.app.db_path = ":memory:"
        if not cfg.devices:
            cfg.devices = dict(DEMO_DEVICES)
        cfg.pump = cfg.pump or PumpCfg(speed_id="demo.pump", power=MeterCfg(measurement="demo"))
        cfg.waterchange = cfg.waterchange or WaterchangeCfg(trigger_id="demo.wc.trigger", active_id="demo.wc.active")
        cfg.feeding = cfg.feeding or FeedingCfg(trigger_id="demo.feed.trigger", active_id="demo.feed.active", remaining_id="demo.feed.remaining")
    return cfg


@lru_cache
def get_secrets() -> Secrets:
    return Secrets(
        iobroker_user=os.environ.get("IOBROKER_USER", ""),
        iobroker_pass=os.environ.get("IOBROKER_PASS", ""),
        influx_token=os.environ.get("INFLUX_TOKEN", ""),
        pin_hash=os.environ.get("AQUARIUM_PIN_HASH", ""),
        secret_key=os.environ.get("AQUARIUM_SECRET_KEY", ""),
    )

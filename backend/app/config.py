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
    demo: bool = False  # Demo-Daten statt echter Influx (zum Ausprobieren)
    frontend_dir: str = "../frontend/dist/aquarium/browser"
    title: str = "Aquarium"


class Config(BaseModel):
    app: AppCfg = AppCfg()
    influx: InfluxCfg = InfluxCfg()
    temperature_limits: TemperatureLimits = TemperatureLimits()
    auth: AuthCfg = AuthCfg()


class Secrets(BaseModel):
    influx_token: str = ""
    pin_hash: str = ""
    secret_key: str = ""


@lru_cache
def get_config() -> Config:
    path = Path(os.environ.get("AQUARIUM_CONFIG", "/etc/aquarium/config.yaml"))
    if not path.exists():
        raise RuntimeError(f"Config nicht gefunden: {path} (Pfad per AQUARIUM_CONFIG setzen)")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Config.model_validate(data)


@lru_cache
def get_secrets() -> Secrets:
    return Secrets(
        influx_token=os.environ.get("INFLUX_TOKEN", ""),
        pin_hash=os.environ.get("AQUARIUM_PIN_HASH", ""),
        secret_key=os.environ.get("AQUARIUM_SECRET_KEY", ""),
    )

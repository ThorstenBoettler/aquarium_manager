"""Gemeinsamer InfluxDB-Client."""
from functools import lru_cache

from influxdb_client import InfluxDBClient

from .config import get_config, get_secrets


@lru_cache
def get_client() -> InfluxDBClient:
    cfg = get_config().influx
    return InfluxDBClient(url=cfg.url, token=get_secrets().influx_token, org=cfg.org, timeout=10_000)

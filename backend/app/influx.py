"""Gemeinsamer InfluxDB-Client."""
from functools import lru_cache

from influxdb_client import InfluxDBClient

from .config import get_config, get_secrets


@lru_cache
def get_client() -> InfluxDBClient:
    cfg = get_config().influx
    return InfluxDBClient(url=cfg.url, token=get_secrets().influx_token, org=cfg.org, timeout=10_000)


_bucket_checked = False


def ensure_bucket() -> None:
    """Legt den App-Bucket an, falls er fehlt (benötigt entsprechende Token-Rechte)."""
    global _bucket_checked
    if _bucket_checked:
        return
    _bucket_checked = True
    cfg = get_config().influx
    try:
        api = get_client().buckets_api()
        if api.find_bucket_by_name(cfg.app_bucket) is None:
            api.create_bucket(bucket_name=cfg.app_bucket, org=cfg.org)
    except Exception:  # noqa: BLE001 - Token hat evtl. keine Rechte dafür
        pass

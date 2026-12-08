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


def esc(v: str) -> str:
    """Wert für eine Zeichenkette in einer Flux-Abfrage maskieren (Backslash und Anführungszeichen)."""
    return v.replace("\\", "\\\\").replace('"', '\\"')


_esc = esc


def meter_flux(m, start: str, stop: str) -> str:  # noqa: ANN001
    """Flux-Grundabfrage für eine Messreihe (MeterCfg) – so wie ioBroker sie in die InfluxDB schreibt."""
    cfg = get_config().influx
    q = (f'from(bucket: "{_esc(m.bucket or cfg.temperature.bucket)}") |> range(start: {start}, stop: {stop}) '
         f'|> filter(fn: (r) => r._measurement == "{_esc(m.measurement)}") '
         f'|> filter(fn: (r) => r._field == "{_esc(m.field)}") ')
    for k, v in m.filter_tags.items():
        q += f'|> filter(fn: (r) => r["{_esc(k)}"] == "{_esc(v)}") '
    return q + "|> group() "


def last_value(m) -> tuple[float, int] | None:  # noqa: ANN001
    """(Wert, Zeitstempel ms) des letzten Punkts einer Messreihe der letzten 30 Tage – zum Testen der Einstellungen."""
    flux = meter_flux(m, "-30d", "now()") + '|> sort(columns: ["_time"]) |> last()'
    for table in get_client().query_api().query(flux):
        for rec in table.records:
            v = rec.get_value()
            try:
                return float(v), int(rec.get_time().timestamp() * 1000)
            except (TypeError, ValueError):
                return (1.0 if v else 0.0), int(rec.get_time().timestamp() * 1000)
    return None

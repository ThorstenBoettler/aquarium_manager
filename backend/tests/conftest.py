"""Gemeinsame Fixtures: jede Test-Funktion bekommt eine eigene config.yaml und frische Caches/Singletons."""
from __future__ import annotations

import importlib
from collections.abc import Callable
from functools import _lru_cache_wrapper
from pathlib import Path

import pytest
import yaml

# Module mit Caches (lru_cache) oder globalen Singletons, die zwischen Tests zurückgesetzt werden
_MODULES = ("config", "db", "water", "temperature", "power", "influx", "controls", "schedules", "failsafe", "prices",
            "notifier", "costs", "auth", "heating", "sensor_watch", "whatsapp", "labcom")
_SINGLETONS = {"controls": "_controls", "schedules": "_scheduler", "failsafe": "_failsafe", "prices": "_book",
               "notifier": "_notifier", "heating": "_heating", "sensor_watch": "_watch", "whatsapp": "_sender",
               "labcom": "_syncer"}


def reset_state() -> None:
    from app import db

    db.close()  # Verbindungen der vorigen Test-Datenbank schließen, bevor der Cache geleert wird
    db._remove_temp()  # und ihre Wegwerf-Datei (db_path :memory:) löschen
    for name in _MODULES:
        try:
            mod = importlib.import_module(f"app.{name}")
        except ImportError:
            continue
        for obj in vars(mod).values():
            if isinstance(obj, _lru_cache_wrapper):
                obj.cache_clear()
        attr = _SINGLETONS.get(name)
        if attr and hasattr(mod, attr):
            setattr(mod, attr, None)
    from app import backup, config, costs, i18n, main, mode_runner, modes, scenes, sensor_watch, updates, watchdog

    sensor_watch._sim = None
    from app import labcom, whatsapp

    whatsapp._transport = None
    labcom._transport = None
    labcom._readings = None

    modes.reset()
    mode_runner.reset()

    backup._retry_at = 0.0
    watchdog.reset()
    watchdog.last_ping.update(time=None, ok=None, error=None)

    scenes._running.clear()
    scenes._fired.clear()
    scenes._last_tick = None

    config._mem_overrides.clear()
    updates._cache.clear()
    costs._cache.clear()
    i18n.set_lang("de")
    i18n.set_request_lang(None)
    main._overview_cache = None


@pytest.fixture
def make_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """Schreibt eine config.yaml (Demo-Modus, Datenbank im Speicher) und setzt AQUARIUM_CONFIG darauf."""

    def _make(data: dict | None = None, **env: str) -> Path:
        # Tests fragen nie GitHub; die Sensorüberwachung der Demo ist aus, außer ein Test stellt sie ein
        cfg = {"app": {"demo": True, "frontend_dir": str(tmp_path / "kein-frontend")}, "auth": {"mode": "none"},
               "updates": {"enabled": False}, "temperature_source": {}}
        for key, value in (data or {}).items():
            if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                cfg[key] = {**cfg[key], **value}
            else:
                cfg[key] = value
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
        monkeypatch.setenv("AQUARIUM_CONFIG", str(path))
        for var in ("AQUARIUM_PIN_HASH", "AQUARIUM_SECRET_KEY", "INFLUX_TOKEN", "IOBROKER_USER", "IOBROKER_PASS",
                    "AQUARIUM_GITHUB_TOKEN", "INVOCATION_ID", "AQUARIUM_SUPERVISED", "AQUARIUM_OPENWA_TOKEN",
                    "AQUARIUM_LABCOM_TOKEN"):
            monkeypatch.delenv(var, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        reset_state()
        return path

    yield _make
    reset_state()


@pytest.fixture
def demo_config(make_config) -> Path:
    return make_config()

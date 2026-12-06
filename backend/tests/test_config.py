import pytest
from pydantic import ValidationError

from app import config
from app.config import NotificationsCfg, apply_overrides, build_config, get_config, section_value, to_raw_value


def test_demo_modus_fuellt_geraete(demo_config):
    cfg = get_config()
    assert cfg.app.demo
    assert cfg.app.db_path == ":memory:"
    assert set(cfg.devices) == {"heater", "filter", "light", "uvc"}
    assert cfg.pump is not None and cfg.feeding is not None and cfg.waterchange is not None
    assert cfg.price_sources.electricity_id == "demo.price.electricity"


def test_fehlende_config(monkeypatch, tmp_path):
    monkeypatch.setenv("AQUARIUM_CONFIG", str(tmp_path / "gibt-es-nicht.yaml"))
    with pytest.raises(RuntimeError):
        config.raw_yaml()


def test_overrides_ueberschreiben_abschnitte():
    data = {"tank": {"volume_l": 100}, "influx": {"url": "http://x", "temperature": {"bucket": "a", "measurement": "b"}}}
    out = apply_overrides(data, {"tank": {"volume_l": 250}, "temperature_series": {"bucket": "c", "measurement": "d"}})
    assert out["tank"]["volume_l"] == 250
    assert out["influx"]["url"] == "http://x"  # Verbindungsdaten bleiben
    assert out["influx"]["temperature"] == {"bucket": "c", "measurement": "d"}
    assert data["tank"]["volume_l"] == 100  # Original unverändert


def test_override_legt_fehlende_eltern_an():
    out = apply_overrides({}, {"temperature_series": {"bucket": "c", "measurement": "d"}})
    assert out == {"influx": {"temperature": {"bucket": "c", "measurement": "d"}}}


def test_strompreis_wird_umgewandelt(demo_config):
    assert to_raw_value("electricity", {"price_eur_kwh": 0.42}) == 0.42
    assert to_raw_value("tank", {"volume_l": 1}) == {"volume_l": 1}
    cfg = build_config({"electricity": {"price_eur_kwh": 0.42}})
    assert cfg.electricity_price_eur_kwh == 0.42
    assert section_value(cfg, "electricity") == {"price_eur_kwh": 0.42}
    assert section_value(cfg, "tank") == {"volume_l": 450.0}
    assert set(section_value(cfg, "devices")) == {"heater", "filter", "light", "uvc"}


def test_overrides_im_speicher(demo_config):
    config.write_override("tank", {"volume_l": 300})
    assert config.read_overrides() == {"tank": {"volume_l": 300}}
    config.get_config.cache_clear()
    assert get_config().tank.volume_l == 300
    config.write_override("tank", None, reset=True)
    assert config.read_overrides() == {}


def test_overrides_in_sqlite(make_config, tmp_path):
    db = tmp_path / "data" / "aquarium.db"
    make_config({"app": {"demo": False, "db_path": str(db)}})
    assert config.read_overrides() == {}  # Datenbank existiert noch nicht
    config.write_override("tank", {"volume_l": 123})
    config.write_override("salt", {"name": "X", "grams": 5, "liters": 10, "delta_kh": 1, "delta_gh": 1})
    assert db.exists()
    assert config.read_overrides()["tank"] == {"volume_l": 123}
    cfg = build_config()
    assert cfg.tank.volume_l == 123 and cfg.salt.grams == 5
    config.write_override("tank", None, reset=True)
    assert "tank" not in config.read_overrides()


def test_ungueltige_overrides_werden_ignoriert(demo_config, caplog):
    config.write_override("tank", {"volume_l": "viel"})
    config.get_config.cache_clear()
    assert get_config().tank.volume_l == 450.0
    assert "ungültig" in caplog.text


def test_benachrichtigung_kontakt():
    assert NotificationsCfg(contact="ich@example.com").contact == "mailto:ich@example.com"
    assert NotificationsCfg(contact=" https://example.com ").contact == "https://example.com"
    with pytest.raises(ValidationError):
        NotificationsCfg(contact="kein kontakt")
    with pytest.raises(ValidationError):
        NotificationsCfg(reminder_time="25:00")


def test_geheimnisse_aus_umgebung(make_config):
    make_config(INFLUX_TOKEN="tok", AQUARIUM_SECRET_KEY="key")
    s = config.get_secrets()
    assert s.influx_token == "tok" and s.secret_key == "key" and s.pin_hash == ""


def test_pfade_aus_umgebung(make_config, tmp_path):
    """Docker: AQUARIUM_DB_PATH/AQUARIUM_FRONTEND_DIR gehen vor config.yaml; ohne Variable bleibt alles wie bisher."""
    make_config({"app": {"demo": False, "db_path": "/var/lib/aquarium/aquarium.db"}})
    assert get_config().app.db_path == "/var/lib/aquarium/aquarium.db"

    db = tmp_path / "daten" / "aquarium.db"
    make_config({"app": {"demo": False, "db_path": "/var/lib/aquarium/aquarium.db"}},
                AQUARIUM_DB_PATH=str(db), AQUARIUM_FRONTEND_DIR="/opt/fe")
    cfg = get_config()
    assert cfg.app.db_path == str(db) and cfg.app.frontend_dir == "/opt/fe"
    assert config._db_path(config.raw_yaml()) == str(db)


def test_pfad_aus_umgebung_auch_im_demo_modus(make_config, tmp_path):
    db = str(tmp_path / "demo.db")
    make_config(AQUARIUM_DB_PATH=db)
    assert get_config().app.db_path == db
    make_config(AQUARIUM_DB_PATH="  ")
    assert get_config().app.db_path == ":memory:"

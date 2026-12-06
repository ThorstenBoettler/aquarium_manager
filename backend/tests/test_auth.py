import time
from datetime import timedelta

from app import auth, db

from .conftest import reset_state


def test_pin_hash_und_pruefung():
    stored = auth.hash_pin("1234")
    assert stored.startswith("scrypt$")
    assert auth.verify_pin("1234", stored)
    assert not auth.verify_pin("4321", stored)
    assert auth.hash_pin("1234") != stored  # zufälliges Salz


def test_pin_pruefung_mit_ungueltigem_hash():
    assert not auth.verify_pin("1234", "")
    assert not auth.verify_pin("1234", "kaputt")
    assert not auth.verify_pin("1234", "md5$abc$def")


def _pin_config(make_config, key="geheim", pin="1234", **auth_cfg):
    return make_config({"auth": {"mode": "pin", **auth_cfg}}, AQUARIUM_SECRET_KEY=key, AQUARIUM_PIN_HASH=auth.hash_pin(pin))


def test_token(make_config):
    _pin_config(make_config, token_days=1)
    token = auth.create_token()
    assert auth.token_valid(token)
    sid, payload, sig = token.split(".")
    assert not auth.token_valid(f"{sid}.{int(payload) + 1}.{sig}")  # verändertes Ablaufdatum
    assert not auth.token_valid(f"{sid}x.{payload}.{sig}")  # veränderte Sitzungs-ID
    assert not auth.token_valid(f"{sid}.{payload}.{'0' * len(sig)}")
    assert not auth.token_valid("unsinn")
    assert not auth.token_valid("a.b")
    assert not auth.token_valid("a.b.c.d")


def test_altes_tokenformat_ungueltig(make_config):
    _pin_config(make_config)
    payload = str(int(time.time()) + 3600)
    assert not auth.token_valid(f"{payload}.{auth._sign(payload)}")  # Format bis 1.7.3 ohne Sitzung


def test_abgelaufener_token(make_config):
    _pin_config(make_config)
    payload = f"{auth.create_token().split('.')[0]}.{int(time.time()) - 10}"
    assert not auth.token_valid(f"{payload}.{auth._sign(payload)}")


def test_signiertes_token_ohne_sitzung_ungueltig(make_config):
    _pin_config(make_config)
    payload = f"erfunden.{int(time.time()) + 3600}"
    assert not auth.token_valid(f"{payload}.{auth._sign(payload)}")


def test_token_mit_anderem_schluessel_ungueltig(make_config):
    _pin_config(make_config, key="eins")
    token = auth.create_token()
    _pin_config(make_config, key="zwei")
    assert not auth.token_valid(token)


def test_neue_pin_macht_token_ungueltig(make_config, monkeypatch):
    from app.config import get_secrets

    _pin_config(make_config, pin="1234")
    token = auth.create_token()
    assert auth.token_valid(token)
    monkeypatch.setenv("AQUARIUM_PIN_HASH", auth.hash_pin("9876"))  # wird beim Neustart der App wirksam
    get_secrets.cache_clear()
    assert not auth.token_valid(token)


def test_widerruf_einzeln_und_alle(make_config):
    _pin_config(make_config)
    a, b, c = (auth.create_token(ua) for ua in ("Handy", "Tablet", "PC"))
    sid_a = auth.token_session(a)
    auth.revoke(sid_a)
    assert not auth.token_valid(a)
    assert auth.token_valid(b) and auth.token_valid(c)

    sessions = auth.list_sessions(auth.token_session(b))
    assert sorted(s["user_agent"] for s in sessions) == ["PC", "Tablet"]
    assert [s["current"] for s in sessions if s["user_agent"] == "Tablet"] == [True]

    assert auth.revoke_all(keep_sid=auth.token_session(b)) == 1
    assert auth.token_valid(b) and not auth.token_valid(c)
    assert auth.revoke_all() == 1
    assert not auth.token_valid(b)


def test_widerruf_per_id(make_config):
    _pin_config(make_config)
    token = auth.create_token("Handy")
    (entry,) = auth.list_sessions(None)
    assert entry["current"] is False and entry["expires"] > entry["created"]
    assert auth.revoke_id(entry["id"]) == auth._parse(token)
    assert auth.revoke_id(entry["id"]) is None
    assert not auth.token_valid(token)


def test_abgelaufene_sitzungen_werden_aufgeraeumt(make_config):
    from datetime import timedelta

    from app import db

    _pin_config(make_config)
    old = auth.create_token()
    with db.session() as s:
        row = s.scalars(db.select(db.AuthSession)).one()
        row.expires = auth._utcnow() - timedelta(minutes=1)
    assert not auth.token_valid(old)
    auth.create_token()
    with db.session() as s:
        assert len(s.scalars(db.select(db.AuthSession)).all()) == 1


def test_sperre_nach_fehlversuchen(make_config):
    make_config({"auth": {"mode": "pin", "max_attempts": 3, "lockout_min": 5}})
    ip = "192.0.2.1"
    for _ in range(2):
        auth.register_failure(ip)
    assert auth.check_lockout(ip) == 0
    auth.register_failure(ip)
    wait = auth.check_lockout(ip)
    assert 0 < wait <= 300
    assert auth.check_lockout("192.0.2.2") == 0  # andere IP nicht betroffen
    auth.clear_failures(ip)
    assert auth.check_lockout(ip) == 0


def _alte_fehlversuche(client: str, *minuten_her: float) -> None:
    with db.session() as s:
        for m in minuten_her:
            s.add(db.LoginFailure(client=client, time=auth._utcnow() - timedelta(minutes=m)))


def test_alte_fehlversuche_verfallen_und_werden_aufgeraeumt(make_config):
    make_config({"auth": {"mode": "pin", "max_attempts": 2, "lockout_min": 1}})
    _alte_fehlversuche("ip", 2, 1.5)
    _alte_fehlversuche("andere-ip", 3)
    assert auth.check_lockout("ip") == 0
    with db.session() as s:  # verfallene Einträge aller Clients sind weg
        assert s.scalars(db.select(db.LoginFailure)).all() == []


def test_sperre_endet_wenn_aeltester_versuch_verfaellt(make_config):
    make_config({"auth": {"mode": "pin", "max_attempts": 2, "lockout_min": 5}})
    _alte_fehlversuche("ip", 4, 1)
    assert 0 < auth.check_lockout("ip") <= 60  # ältester Versuch verfällt in ca. 1 Minute


def test_fehlversuche_ueberstehen_neustart(make_config, tmp_path):
    cfg = {"app": {"db_path": str(tmp_path / "aquarium.db")}, "auth": {"mode": "pin", "max_attempts": 2}}
    make_config(cfg)
    auth.register_failure("192.0.2.9")
    auth.register_failure("192.0.2.9")
    assert auth.check_lockout("192.0.2.9") > 0
    reset_state()  # wie ein Neustart: Caches und Datenbankverbindung weg, Datei bleibt
    assert auth.check_lockout("192.0.2.9") > 0
    auth.clear_failures("192.0.2.9")
    reset_state()
    assert auth.check_lockout("192.0.2.9") == 0


# ------------------------------------------------------------ Client-IP hinter Reverse Proxy
def _request(host: str, *xff: str):
    from starlette.requests import Request

    headers = [(b"x-forwarded-for", v.encode()) for v in xff]
    return Request({"type": "http", "method": "POST", "path": "/", "headers": headers, "client": (host, 50000)})


def test_ohne_proxy_konfig_zaehlt_verbindungs_ip(make_config):
    make_config({"auth": {"mode": "pin"}})
    assert auth.client_key(_request("192.168.1.5", "203.0.113.7")) == "192.168.1.5"  # Header wird ignoriert


def test_vertrauenswuerdiger_proxy_liefert_geraete_ip(make_config):
    make_config({"auth": {"mode": "pin", "trusted_proxies": ["192.168.1.5"]}})
    assert auth.client_key(_request("192.168.1.5", "192.168.1.40")) == "192.168.1.40"
    assert auth.client_key(_request("192.168.1.5")) == "192.168.1.5"  # kein Header: Proxy selbst
    assert auth.client_key(_request("192.168.1.99", "1.2.3.4")) == "192.168.1.99"  # fremder Absender


def test_gefaelschter_header_wird_nicht_uebernommen(make_config):
    make_config({"auth": {"mode": "pin", "trusted_proxies": ["192.168.1.5"]}})
    # Gerät schickt selbst „X-Forwarded-For: 10.9.9.9“, der Proxy hängt die echte IP an
    assert auth.client_key(_request("192.168.1.5", "10.9.9.9, 192.168.1.40")) == "192.168.1.40"
    assert auth.client_key(_request("192.168.1.5", "10.9.9.9", "192.168.1.40")) == "192.168.1.40"


def test_proxy_kette_und_netze(make_config):
    make_config({"auth": {"mode": "pin", "trusted_proxies": ["10.0.0.0/24", "::1"]}})
    assert auth.client_key(_request("::1", "192.168.1.40, 10.0.0.2")) == "192.168.1.40"
    assert auth.client_key(_request("10.0.0.3", "10.0.0.1")) == "10.0.0.1"  # nur Proxys: linkester Eintrag


def test_ungueltiger_proxy_eintrag_wird_abgelehnt():
    import pytest
    from pydantic import ValidationError

    from app.config import AuthCfg

    assert AuthCfg(trusted_proxies=[" 192.168.1.0/24 ", "192.168.1.5"]).trusted_proxies == ["192.168.1.0/24",
                                                                                            "192.168.1.5/32"]
    with pytest.raises(ValidationError):
        AuthCfg(trusted_proxies=["proxy.lan"])


# ------------------------------------------------------------ Secret Key
_PIN_HASH = auth.hash_pin("1234")


def _pin_ohne_key(make_config, tmp_path):
    return make_config({"app": {"db_path": str(tmp_path / "daten" / "aquarium.db")}, "auth": {"mode": "pin"}},
                       AQUARIUM_PIN_HASH=_PIN_HASH)


def test_fehlender_key_wird_erzeugt_und_gespeichert(make_config, tmp_path):
    _pin_ohne_key(make_config, tmp_path)
    key = auth.signing_secret()
    assert len(key) == 64
    datei = tmp_path / "daten" / auth.SECRET_FILE
    assert datei.read_text().strip() == key
    assert datei.stat().st_mode & 0o777 == 0o600
    token = auth.create_token()
    # Neustart: derselbe Schlüssel aus der Datei, das Token bleibt gültig
    _pin_ohne_key(make_config, tmp_path)
    assert auth.signing_secret() == key
    assert auth.token_valid(token)


def test_ohne_key_nicht_mit_leerem_schluessel_signiert(make_config, tmp_path):
    """Ein mit leerem Secret Key gefälschtes Token (Lücke bis 1.8.1) wird nicht mehr angenommen."""
    import hashlib
    import hmac as _hmac

    _pin_ohne_key(make_config, tmp_path)
    sid = auth.create_token().split(".")[0]
    payload = f"{sid}.{int(time.time()) + 3600}"
    leer = hashlib.sha256(f"\0{auth.get_secrets().pin_hash}".encode()).digest()
    gefaelscht = f"{payload}.{_hmac.new(leer, payload.encode(), hashlib.sha256).hexdigest()}"
    assert not auth.token_valid(gefaelscht)


def test_env_key_hat_vorrang(make_config, tmp_path):
    make_config({"app": {"db_path": str(tmp_path / "aquarium.db")}, "auth": {"mode": "pin"}},
                AQUARIUM_SECRET_KEY="  " + "k" * 40 + " ", AQUARIUM_PIN_HASH=auth.hash_pin("1234"))
    assert auth.signing_secret() == "k" * 40
    assert not (tmp_path / auth.SECRET_FILE).exists()


def test_kurzer_key_warnt(make_config, caplog):
    _pin_config(make_config, key="kurz")
    assert auth.signing_secret() == "kurz"
    assert "kürzer als" in caplog.text


def test_leerzeichen_key_gilt_als_fehlend(make_config, tmp_path):
    make_config({"app": {"db_path": str(tmp_path / "aquarium.db")}, "auth": {"mode": "pin"}},
                AQUARIUM_SECRET_KEY="   ", AQUARIUM_PIN_HASH=auth.hash_pin("1234"))
    assert auth.signing_secret().strip()
    assert (tmp_path / auth.SECRET_FILE).exists()


def test_demo_ohne_key_zufallsschluessel_im_speicher(make_config):
    make_config({"auth": {"mode": "pin"}}, AQUARIUM_PIN_HASH=auth.hash_pin("1234"))  # Demo: Datenbank im Speicher
    assert auth.secret_file() is None
    assert len(auth.signing_secret()) == 64


def test_nicht_beschreibbares_verzeichnis_startet_trotzdem(make_config, tmp_path, caplog):
    (tmp_path / "blockiert").write_text("eine Datei, kein Verzeichnis")
    make_config({"app": {"db_path": str(tmp_path / "blockiert" / "aquarium.db")}, "auth": {"mode": "pin"}},
                AQUARIUM_PIN_HASH=auth.hash_pin("1234"))
    assert len(auth.signing_secret()) == 64
    assert "nicht nutzbar" in caplog.text


def test_start_ohne_key_mit_pin(make_config, tmp_path):
    """Die App startet ohne Secret Key und legt den Ersatzschlüssel an."""
    from fastapi.testclient import TestClient

    _pin_ohne_key(make_config, tmp_path)
    from app.main import app

    with TestClient(app) as client:
        r = client.post("/api/auth/login", json={"pin": "1234"})
        assert r.status_code == 200
        assert client.get("/api/dashboard", headers={"Authorization": f"Bearer {r.json()['token']}"}).status_code == 200
    assert (tmp_path / "daten" / auth.SECRET_FILE).exists()


def test_auth_none_braucht_keinen_key(make_config, tmp_path):
    from fastapi.testclient import TestClient

    make_config({"app": {"db_path": str(tmp_path / "aquarium.db")}})
    from app.main import app

    with TestClient(app) as client:
        assert client.get("/api/dashboard").status_code == 200
    assert not (tmp_path / auth.SECRET_FILE).exists()

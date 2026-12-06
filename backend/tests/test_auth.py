import time

from app import auth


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


def test_alte_fehlversuche_verfallen(make_config):
    make_config({"auth": {"mode": "pin", "max_attempts": 2, "lockout_min": 1}})
    auth._failures["ip"] = [time.time() - 120, time.time() - 90]
    assert auth.check_lockout("ip") == 0

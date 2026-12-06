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


def test_token(make_config):
    make_config({"auth": {"mode": "pin", "token_days": 1}}, AQUARIUM_SECRET_KEY="geheim")
    token = auth.create_token()
    assert auth.token_valid(token)
    payload, sig = token.split(".")
    assert not auth.token_valid(f"{int(payload) + 1}.{sig}")  # verändertes Ablaufdatum
    assert not auth.token_valid(f"{payload}.{'0' * len(sig)}")
    assert not auth.token_valid("unsinn")
    assert not auth.token_valid("a.b.c")


def test_abgelaufener_token(make_config):
    make_config({"auth": {"mode": "pin"}}, AQUARIUM_SECRET_KEY="geheim")
    payload = str(int(time.time()) - 10)
    assert not auth.token_valid(f"{payload}.{auth._sign(payload)}")


def test_token_mit_anderem_schluessel_ungueltig(make_config):
    make_config({"auth": {"mode": "pin"}}, AQUARIUM_SECRET_KEY="eins")
    token = auth.create_token()
    make_config({"auth": {"mode": "pin"}}, AQUARIUM_SECRET_KEY="zwei")
    assert not auth.token_valid(token)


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

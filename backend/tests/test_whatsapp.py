"""WhatsApp über OpenWA (2.29.0): Empfänger, Token-Speicher, API-Fehler, Warteschlange, Notifier und Einstellungen."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

URL = "http://openwa.test:2785"
SID = "8f3c2b1a-9d4e-4c7a-8b2f-1e6d5a4c3b2a"
TOKEN = "owa_k1_geheimer-schluessel-1234"
WA = {"enabled": True, "url": URL, "session_id": SID, "target": "+49 171 1234567"}


class FakeOpenWa:
    """OpenWA im Test: merkt sich Anfragen, antwortet mit `replies` (Liste von (Status, JSON)) oder 201."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.replies: list[tuple[int, object]] = []
        self.session = {"id": SID, "name": "aquarium", "status": "ready", "phone": "4915100000000"}
        self.groups = [{"id": "120363000000000001@g.us", "name": "Aquarium-Alarm"}]
        self.exists = True
        self.fail: Exception | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            raise self.fail
        path = request.url.path
        if path.endswith("/messages/send-text"):
            if self.replies:
                status, body = self.replies.pop(0)
                return httpx.Response(status, json=body)
            return httpx.Response(201, json={"messageId": "m1", "timestamp": 1})
        if path.endswith("/groups"):
            return httpx.Response(200, json=self.groups)
        if "/contacts/check/" in path:
            nr = path.rsplit("/", 1)[1]
            return httpx.Response(200, json={"number": nr, "exists": self.exists, "whatsappId": f"{nr}@c.us" if self.exists else None})
        if path == "/api/sessions":
            return httpx.Response(200, json=[self.session])
        if path == f"/api/sessions/{SID}":
            return httpx.Response(200, json=self.session)
        return httpx.Response(404, json={"statusCode": 404, "message": "Session not found"})

    def sends(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests if r.url.path.endswith("/send-text")]


@pytest.fixture
def wa(make_config):  # noqa: ANN001, ANN201
    """Demo-App mit eingeschaltetem WhatsApp, OpenWA simuliert, Token gespeichert."""
    make_config({"openwa": WA}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app import db, whatsapp

    db.init_db()
    fake = FakeOpenWa()
    whatsapp._transport = httpx.MockTransport(fake)
    whatsapp.set_token(TOKEN, URL)
    return SimpleNamespace(fake=fake, w=whatsapp, sender=whatsapp.get_sender())


# ------------------------------------------------------------------ Empfänger
@pytest.mark.parametrize("raw, chat", [
    ("+49 171 1234567", "491711234567@c.us"),
    ("0049 (0)171/1234567", "491711234567@c.us"),
    ("491711234567", "491711234567@c.us"),
    ("491711234567@s.whatsapp.net", "491711234567@c.us"),
    ("120363000000000001@g.us", "120363000000000001@g.us"),
    ("120363000000000001", "120363000000000001@g.us"),
    ("491711234567-1600000000", "491711234567-1600000000@g.us"),
    ("12345678901@lid", "12345678901@lid"),
])
def test_empfaenger_wird_chat_id(demo_config, raw, chat):  # noqa: ANN001
    from app.whatsapp import normalize_target

    assert normalize_target(raw) == chat


@pytest.mark.parametrize("raw, part", [
    ("0171 1234567", "Ländervorwahl"),
    ("https://chat.whatsapp.com/AbCdEf", "Einladungslink"),
    ("Thorsten", "Unbekanntes Format"),
    ("+49 12", "zu kurz"),
    ("123@example.com", "Unbekanntes Format"),
])
def test_empfaenger_fehler(demo_config, raw, part):  # noqa: ANN001
    from app.whatsapp import normalize_target

    with pytest.raises(ValueError, match=part):
        normalize_target(raw)


def test_config_prueft_und_normalisiert(demo_config):  # noqa: ANN001
    from pydantic import ValidationError

    from app.config import OpenWaCfg

    c = OpenWaCfg(url=" http://1.2.3.4:2785/api/ ", session_id=SID, target="+49 171 1234567")
    assert (c.url, c.target, c.enabled) == ("http://1.2.3.4:2785", "491711234567@c.us", False)
    assert c.send.temperature and c.send.all_clear and not c.send.reminders and not c.send.supplies
    for bad in ({"url": "ftp://x"}, {"session_id": "a b"}, {"enabled": True, "url": URL}):
        with pytest.raises(ValidationError):
            OpenWaCfg(**bad)


# ------------------------------------------------------------------ Token
def test_token_verschluesselt_und_an_server_gebunden(wa):  # noqa: ANN001
    from app.db import Setting, session

    with session() as s:
        stored = s.get(Setting, wa.w.TOKEN_KEY).value
    assert TOKEN not in stored and "openwa.test" not in stored
    assert wa.w.token_for(URL) == TOKEN
    assert wa.w.token_for("https://openwa.test") == TOKEN       # gleicher Server, anderes Schema/Port
    assert wa.w.token_for("http://anderer.server:2785") is None  # nie an einen anderen Server
    info = wa.w.token_info(URL)
    assert info == {"set": True, "source": "app", "hint": "…1234", "other_host": False, "unreadable": False}
    assert wa.w.token_info("http://anderer.server")["other_host"] is True
    wa.w.clear_token()
    assert wa.w.token_for(URL) is None and wa.w.token_info(URL)["set"] is False


def test_token_anderer_geheimschluessel_und_umgebung(wa, monkeypatch):  # noqa: ANN001
    from app import auth, config

    monkeypatch.setattr(auth, "signing_secret", lambda: "ganz-anderer-schluessel")
    assert wa.w.token_for(URL) is None and wa.w.token_info(URL)["unreadable"] is True
    monkeypatch.setenv("AQUARIUM_OPENWA_TOKEN", "owa_k1_aus-der-umgebung-9876")
    config.get_secrets.cache_clear()
    assert wa.w.token_for("http://egal") == "owa_k1_aus-der-umgebung-9876"
    assert wa.w.token_info(None)["source"] == "env"
    with pytest.raises(ValueError):
        wa.w.set_token("mit leerzeichen drin", URL)


# ------------------------------------------------------------------ OpenWA-API
def test_senden_mit_header_und_idempotency_key(wa):  # noqa: ANN001
    asyncio.run(wa.w.send_text(URL + "/api/", TOKEN, SID, "491711234567@c.us", "Hallo", "schluessel-1"))
    req = wa.fake.requests[-1]
    assert str(req.url) == f"{URL}/api/sessions/{SID}/messages/send-text"
    assert req.headers["X-API-Key"] == TOKEN and req.headers["Idempotency-Key"] == "schluessel-1"
    assert json.loads(req.content) == {"chatId": "491711234567@c.us", "text": "Hallo"}


@pytest.mark.parametrize("status, body, kind, retry", [
    (401, {"message": "Unauthorized"}, "auth", False),
    (403, {"message": "API key not authorized for this session"}, "forbidden", False),
    (404, {"message": "Session not found"}, "not_found", False),
    (400, {"message": "Session is not active"}, "not_ready", True),
    (400, {"message": ["chatId must be a valid chat JID"]}, "bad_request", False),
    (409, {"code": "IDEMPOTENCY_OUTCOME_UNKNOWN", "message": "x"}, "unknown_outcome", False),
    (409, {"code": "ENGINE_PAGE_RELOADING", "retryAfterSeconds": 5}, "not_ready", True),
    (429, {"code": "SEND_PACING_LIMITED", "retryAfterSeconds": 120, "message": "cap"}, "pacing", True),
    (500, {"code": "ENGINE_PAGE_ERROR", "message": "page"}, "server", True),
    (503, {"message": "not ready"}, "not_ready", True),
    (302, {}, "redirect", False),
])
def test_fehler_von_openwa(wa, status, body, kind, retry):  # noqa: ANN001
    wa.fake.replies.append((status, body))
    with pytest.raises(wa.w.OpenWaError) as e:
        asyncio.run(wa.w.send_text(URL, TOKEN, SID, "491711234567@c.us", "x", "k"))
    assert (e.value.kind, e.value.retry) == (kind, retry)
    assert TOKEN not in e.value.text


def test_nicht_erreichbar_ohne_token_im_text(wa):  # noqa: ANN001
    wa.fake.fail = httpx.ConnectError("Connection refused")
    with pytest.raises(wa.w.OpenWaError) as e:
        asyncio.run(wa.w.get_session(URL, TOKEN, SID))
    assert e.value.kind == "unreachable" and e.value.retry and TOKEN not in e.value.text
    wa.fake.fail = httpx.ReadTimeout("zu langsam")
    with pytest.raises(wa.w.OpenWaError) as e:
        asyncio.run(wa.w.get_session(URL, TOKEN, SID))
    assert e.value.kind == "timeout"


# ------------------------------------------------------------------ Warteschlange
def test_buendeln_und_text(wa):  # noqa: ANN001
    s = wa.sender
    assert wa.w.enqueue("down:iobroker", "ioBroker nicht erreichbar", "Geräte …", icon="alarm") == 1
    assert wa.w.enqueue("down:influx", "InfluxDB nicht erreichbar", "Verlauf fehlt", icon="warn") == 1
    asyncio.run(s.send_due(s.queue[0].at + 1))
    assert wa.fake.sends() == []  # wartet noch auf weitere Meldungen
    asyncio.run(s.send_due(s.queue[0].at + 5))
    (msg,) = wa.fake.sends()
    assert msg["chatId"] == "491711234567@c.us"
    assert msg["text"].startswith("*Aquarium: 2 Meldungen*\n\n🔴 *ioBroker nicht erreichbar*\nGeräte …\n\n⚠️ *InfluxDB")
    assert s.recent[-1]["state"] == "sent" and s.queue == [] and s.batch is None


def test_einzelne_meldung_und_ueberlange_buendel(wa):  # noqa: ANN001
    from app.whatsapp import MAX_TEXT, Item, message_text

    assert message_text([Item("temp", "Temperatur im Alarmbereich", "28,1 °C …")]) == "🔴 *Aquarium: Temperatur im Alarmbereich*\n28,1 °C …"
    text = message_text([Item(f"k{i}", f"Titel {i}", "x" * 900, "info") for i in range(10)])
    assert len(text) <= MAX_TEXT and "weitere Meldungen" in text


def test_entwarnung_verwirft_wartenden_alarm_und_neuere_ersetzt(wa):  # noqa: ANN001
    s = wa.sender
    wa.w.enqueue("temp", "Temperatur knapp außerhalb", "27,2 °C", icon="warn")
    wa.w.enqueue("temp", "Temperatur im Alarmbereich", "28,0 °C", icon="alarm")
    assert [q.title for q in s.queue] == ["Temperatur im Alarmbereich"]
    assert wa.w.enqueue("temp", "Temperatur wieder normal", "25,5 °C", icon="clear", clear=True) == 1
    assert s.queue == []


def test_wiederholung_mit_gleichem_schluessel_und_aufgeben(wa):  # noqa: ANN001
    s = wa.sender
    wa.fake.replies += [(503, {"message": "x"})] * 20
    wa.w.enqueue("temp", "Alarm", "Text")
    t0 = s.queue[0].at + 5
    asyncio.run(s.send_due(t0))
    assert s.batch is not None and s.batch.next_try == t0 + 60 and s.recent[-1]["state"] == "retry"
    asyncio.run(s.send_due(t0 + 30))  # noch nicht dran
    assert len(wa.fake.sends()) == 1
    asyncio.run(s.send_due(t0 + 60))
    keys = {r.headers["Idempotency-Key"] for r in wa.fake.requests if r.url.path.endswith("/send-text")}
    assert len(wa.fake.sends()) == 2 and len(keys) == 1
    t = t0 + 60
    while s.batch is not None:
        t = s.batch.next_try
        asyncio.run(s.send_due(t))
    assert t - t0 <= 3600 and s.recent[-1]["state"] == "failed"
    since, text, immediate = s.problem()
    assert immediate and "nicht zugestellt" in text
    # nächste erfolgreiche Nachricht hebt die Störung auf
    wa.fake.replies.clear()
    wa.w.enqueue("temp", "Alarm", "Text")
    asyncio.run(s.send_due(s.queue[0].at + 5))
    assert s.problem() is None


def test_endgueltiger_fehler_sofort_und_unklar_nicht_doppelt(wa):  # noqa: ANN001
    s = wa.sender
    wa.fake.replies.append((401, {"message": "Unauthorized"}))
    wa.w.enqueue("a", "A", "a")
    asyncio.run(s.send_due(s.queue[0].at + 5))
    assert s.batch is None and s.recent[-1]["state"] == "failed" and s.health.kind == "auth"
    wa.fake.replies.append((409, {"code": "IDEMPOTENCY_OUTCOME_UNKNOWN"}))
    wa.w.enqueue("b", "B", "b")
    asyncio.run(s.send_due(s.queue[0].at + 5))
    assert s.batch is None and s.recent[-1]["state"] == "unclear"


def test_stundenlimit_sammelt(wa, make_config):  # noqa: ANN001
    make_config({"openwa": {**WA, "max_per_hour": 1}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app import db, whatsapp

    db.init_db()
    whatsapp._transport = httpx.MockTransport(wa.fake)
    whatsapp.set_token(TOKEN, URL)
    s = whatsapp.get_sender()
    whatsapp.enqueue("a", "A", "a")
    t = s.queue[0].at + 5
    asyncio.run(s.send_due(t))
    whatsapp.enqueue("b", "B", "b")
    whatsapp.enqueue("c", "C", "c")
    asyncio.run(s.send_due(t + 600))
    assert len(wa.fake.sends()) == 1 and len(s.queue) == 2
    asyncio.run(s.send_due(t + 3601))
    assert len(wa.fake.sends()) == 2 and "2 Meldungen" in wa.fake.sends()[-1]["text"]


def test_ueberwachung_der_sitzung(wa):  # noqa: ANN001
    s = wa.sender
    asyncio.run(s.step(1000.0))
    assert s.health.ok is True and s.health.status == "ready" and wa.w.problem() is None
    wa.fake.session = {**wa.fake.session, "status": "qr_ready"}
    asyncio.run(s.step(1000.0 + 301))
    since, text, immediate = wa.w.problem()
    assert since == 1301.0 and not immediate and "QR-Code" in text
    wa.fake.session = {**wa.fake.session, "status": "ready"}
    asyncio.run(s.step(1000.0 + 602))
    assert wa.w.problem() is None


def test_aus_heisst_keine_anfragen(make_config):  # noqa: ANN001
    make_config({"openwa": {**WA, "enabled": False}})
    from app import whatsapp

    fake = FakeOpenWa()
    whatsapp._transport = httpx.MockTransport(fake)
    assert whatsapp.enqueue("temp", "A", "B") == 0 and not whatsapp.wants("temperature")
    asyncio.run(whatsapp.get_sender().step())
    assert fake.requests == [] and whatsapp.problem() is None and not whatsapp.unknown()


# ------------------------------------------------------------------ Notifier
@pytest.fixture
def notif(wa, monkeypatch):  # noqa: ANN001, ANN201
    """Notifier ohne Push-Abo, nur WhatsApp; Temperatur aus einem gefälschten Messwert."""
    from app import api_water, notifier, push, temperature

    clock = [1_000_000.0]
    value = [25.5]
    prov = SimpleNamespace(last=lambda: (int(clock[0] * 1000), value[0]))
    ctl = SimpleNamespace(io_ok=True, updated=clock[0], wc_active=False, wc_changed=None)
    pushed: list[str] = []

    async def send_all(title, body, tag="aquarium", url="/", **_):  # noqa: ANN001, ANN202
        pushed.append(tag)
        return 0

    async def reminders():  # noqa: ANN202
        return {"alerts": [], "items": []}

    monkeypatch.setattr(temperature, "get_provider", lambda: prov)
    monkeypatch.setattr(notifier, "get_controls", lambda: ctl)
    monkeypatch.setattr(push, "subscription_count", lambda *a, **k: 0)
    monkeypatch.setattr(push, "send_all", send_all)
    monkeypatch.setattr(api_water, "reminders", reminders)
    monkeypatch.setattr(notifier.time, "time", lambda: clock[0])
    n = notifier.Notifier()

    async def nothing() -> None:
        return None

    n.maintenance_due = n.digest = n.supplies_low = nothing  # type: ignore[method-assign]
    wa.sender.health.good(clock[0])

    def run(advance_s: float = 60) -> list:
        clock[0] += advance_s
        asyncio.run(n.tick())
        out = list(wa.sender.queue)
        wa.sender.queue.clear()
        return out

    return SimpleNamespace(n=n, run=run, value=value, pushed=pushed, clock=clock, wa=wa)


def test_alarm_und_entwarnung_per_whatsapp_ohne_push_abo(notif):  # noqa: ANN001
    assert notif.run() == []
    notif.value[0] = 29.0
    (item,) = notif.run()
    assert (item.key, item.icon, item.clear) == ("temp", "alarm", False) and "29.0 °C" in item.body
    assert notif.n.sent["temp"].wa is True
    notif.value[0] = 25.5
    (item,) = notif.run()
    assert (item.key, item.icon, item.clear, item.title) == ("temp", "clear", True, "Temperatur wieder normal")


def test_auswahl_je_kanal(notif, make_config):  # noqa: ANN001
    from app import config

    cfg = config.get_config()
    cfg.openwa.send.temperature = False
    notif.value[0] = 29.0
    assert notif.run() == []  # Push hat kein Abo, WhatsApp will die Art nicht: niemand
    cfg.openwa.send.temperature = True
    cfg.openwa.send.all_clear = False
    assert [i.key for i in notif.run()] == ["temp"]
    notif.value[0] = 25.5
    assert notif.run() == []


def test_stoerung_nur_per_push_nach_wartezeit(notif, monkeypatch):  # noqa: ANN001
    from app import push

    monkeypatch.setattr(push, "subscription_count", lambda *a, **k: 1)

    async def send_all(title, body, tag="aquarium", url="/", **_):  # noqa: ANN001, ANN202
        notif.pushed.append(tag)
        return 1

    monkeypatch.setattr(push, "send_all", send_all)
    s = notif.wa.sender
    s.health.bad("not_ready", "Sitzung getrennt", notif.clock[0])
    notif.run()
    assert "whatsapp:down" not in notif.pushed  # erst nach 15 Minuten
    queued = notif.run(15 * 60)
    assert "whatsapp:down" in notif.pushed and all(i.key != "whatsapp:down" for i in queued)
    s.health.good(notif.clock[0])
    notif.pushed.clear()
    assert all(i.key != "whatsapp:down" for i in notif.run())
    assert notif.pushed == ["whatsapp:down"]  # Entwarnung per Push, nicht per WhatsApp


def test_erinnerungen_nur_wenn_gewaehlt(wa, monkeypatch):  # noqa: ANN001
    from app import config, notifier, push

    async def send_all(*a, **k):  # noqa: ANN002, ANN003, ANN202
        return 0

    monkeypatch.setattr(push, "send_all", send_all)
    n = notifier.Notifier()
    assert asyncio.run(n.send("reminders", lambda: "Wartung fällig", lambda: "Filter", tag="mt:Filter")) == 0
    assert wa.sender.queue == []
    config.get_config().openwa.send.reminders = True
    assert asyncio.run(n.send("reminders", lambda: "Wartung fällig", lambda: "Filter", tag="mt:Filter")) == 1
    assert wa.sender.queue[0].icon == "info" and wa.sender.queue[0].title == "Wartung fällig"


# ------------------------------------------------------------------ Einstellungen (HTTP)
@pytest.fixture
def client(make_config):  # noqa: ANN001, ANN201
    """Demo-App mit Benutzerkonten, angemeldet als Admin; OpenWA simuliert (FakeOpenWa statt Demo-OpenWA)."""
    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app import whatsapp
    from app.main import app

    from .test_users import PASSWORT, login

    fake = FakeOpenWa()
    whatsapp._transport = httpx.MockTransport(fake)
    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h).status_code == 200
        c.headers.update(login(c, "admin"))
        c.fake = fake
        yield c


def test_einstellungen_token_nie_in_antwort(client):  # noqa: ANN001
    c = client
    r = c.put("/api/settings/openwa/token", json={"token": TOKEN, "url": URL})
    assert r.status_code == 200 and r.json()["hint"] == "…1234" and TOKEN not in r.text
    assert c.put("/api/settings/openwa/token", json={"token": "kurz", "url": URL}).status_code == 422
    assert c.put("/api/settings/openwa", json={"value": WA}).status_code == 200
    d = c.get("/api/settings")
    assert TOKEN not in d.text
    sec, st = d.json()["sections"]["openwa"], d.json()["openwa"]
    assert sec["target"] == "491711234567@c.us" and st["enabled"] is True and st["token"]["set"] is True
    assert c.get("/api/auth/status").json()["whatsapp"] is True
    assert c.put("/api/settings/openwa", json={"value": {**WA, "target": "0171 123"}}).status_code == 422
    assert c.delete("/api/settings/openwa/token").json()["set"] is False


def test_einschalten_braucht_token_fuer_diesen_server(make_config, tmp_path):  # noqa: ANN001
    """Ohne Demo: Einschalten und Testen nur mit einem Token, der für genau diesen Server eingegeben wurde."""
    from fastapi import HTTPException

    make_config({"app": {"demo": False, "db_path": str(tmp_path / "aquarium.db")}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app import api_settings, db, whatsapp
    from app.config import OpenWaCfg

    db.init_db()
    with pytest.raises(HTTPException) as e:
        api_settings._check("openwa", WA)
    assert e.value.status_code == 422 and "API-Token" in e.value.detail
    api_settings._check("openwa", {**WA, "enabled": False})  # ausgeschaltet geht auch ohne
    whatsapp.set_token(TOKEN, URL)
    api_settings._check("openwa", WA)
    with pytest.raises(HTTPException) as e:
        api_settings._check("openwa", {**WA, "url": "http://neu.test:2785"})
    assert "noch kein API-Token" in e.value.detail
    with pytest.raises(HTTPException) as e:
        api_settings._wa_token(OpenWaCfg(url="http://neu.test:2785"), None)
    assert "anderen Server" in e.value.detail
    assert api_settings._wa_token(OpenWaCfg(url="http://neu.test:2785"), " neu-eingegeben-123 ") == "neu-eingegeben-123"
    assert api_settings._wa_token(OpenWaCfg(url=URL), None) == TOKEN


def test_verbindungstest_schritte(client):  # noqa: ANN001
    c = client
    c.put("/api/settings/openwa/token", json={"token": TOKEN, "url": URL})
    r = c.post("/api/settings/openwa/test", json={"value": WA}).json()
    assert r["ok"] is True and [x["key"] for x in r["steps"]] == ["reach", "token", "session", "target", "send"]
    sent = c.fake.sends()[-1]
    assert sent["chatId"] == "491711234567@c.us" and "Testnachricht" in sent["text"] and "admin" in sent["text"]
    c.fake.exists = False
    r = c.post("/api/settings/openwa/test", json={"value": WA}).json()
    assert r["ok"] is False and r["steps"][-1]["key"] == "target" and "nicht bei WhatsApp" in r["steps"][-1]["text"]
    r = c.post("/api/settings/openwa/test", json={"value": {**WA, "target": "120363000000000999@g.us"}}).json()
    assert r["ok"] is False and "nicht Mitglied" in r["steps"][-1]["text"]
    r = c.post("/api/settings/openwa/test", json={"value": {**WA, "target": "4915100000000"}}).json()
    assert r["ok"] is False and "Nummer der OpenWA-Sitzung selbst" in r["steps"][-1]["text"]
    c.fake.session = {**c.fake.session, "status": "disconnected"}
    r = c.post("/api/settings/openwa/test", json={"value": WA}).json()
    assert r["steps"][-1]["key"] == "session" and "getrennt" in r["steps"][-1]["text"]
    r = c.post("/api/settings/openwa/test", json={"value": WA, "token": "owa_k1_falsch-falsch"}).json()
    assert r["ok"] is False  # eingegebener Token wird benutzt
    assert c.fake.requests[-1].headers["X-API-Key"] == "owa_k1_falsch-falsch"


def test_sitzungen_und_gruppen_laden(client):  # noqa: ANN001
    c = client
    r = c.post("/api/settings/openwa/sessions", json={"value": {"url": URL}, "token": TOKEN}).json()
    assert r["ok"] and r["sessions"][0]["id"] == SID and r["sessions"][0]["status_text"] == "verbunden"
    r = c.post("/api/settings/openwa/groups", json={"value": {"url": URL, "session_id": SID}, "token": TOKEN}).json()
    assert r == {"ok": True, "groups": [{"id": "120363000000000001@g.us", "name": "Aquarium-Alarm"}]}
    assert c.post("/api/settings/openwa/groups", json={"value": {"url": URL}, "token": TOKEN}).status_code == 422


def test_demo_simuliert_openwa(make_config):  # noqa: ANN001
    make_config({"auth": {"mode": "users"}})
    from app.main import app

    from .test_users import PASSWORT, login

    with TestClient(app) as c:
        h = login(c, "admin", "aquarium")
        c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=h)
        h = login(c, "admin")
        sec = c.get("/api/settings", headers=h).json()["sections"]["openwa"]
        assert sec["enabled"] is False and sec["session_id"] and sec["target"]
        r = c.post("/api/settings/openwa/test", json={"value": sec}, headers=h).json()
        assert r["ok"] is True
        assert c.put("/api/settings/openwa", json={"value": {**sec, "enabled": True}}, headers=h).status_code == 200
        recent = c.get("/api/settings", headers=h).json()["openwa"]["recent"]
        assert recent[0]["state"] == "test"

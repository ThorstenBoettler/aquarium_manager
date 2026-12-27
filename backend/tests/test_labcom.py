"""Wasserwerte aus der LabCom-Cloud (2.32.0): Schnittstelle, Einheiten, Abgleich, Grenzwerte, Einstellungen."""
from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

TOKEN = "labcom-geheimer-schluessel-1234"
H = 3600
CFG = {"enabled": True, "account_id": 7, "account_name": "Aquarium", "parameters": {
    "ph": {"parameter": "PL pH"}, "kh": {"parameter": "PL T-Alka"}, "nitrat": {"parameter": "PL Nitrate"}}}


class FakeLabcom:
    """LabCom im Test: Messstelle 7 mit `rows`; `reply` ersetzt die Antwort."""

    def __init__(self) -> None:
        self.now = int(time.time())
        self.requests: list[httpx.Request] = []
        self.rows: list[dict] = []
        self.reply: httpx.Response | None = None
        self.fail: Exception | None = None

    def add(self, mid: int, name: str, value: object, hours_ago: float, unit: str = "", lo=None, hi=None) -> dict:  # noqa: ANN001
        row = {"id": mid, "parameter": name, "unit": unit, "value": value, "ideal_low": lo, "ideal_high": hi,
               "timestamp": int(self.now - hours_ago * H)}
        self.rows.append(row)
        return row

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail:
            raise self.fail
        if self.reply:
            return self.reply
        acc = {"id": 7, "forename": "Aquarium", "surname": "", "Measurements": self.rows}
        return httpx.Response(200, json={"data": {"CloudAccount": {"Accounts": [acc]}}})


@pytest.fixture
def lab(make_config):  # noqa: ANN001, ANN201
    """Demo-App mit eingeschaltetem LabCom (simuliert) und leerem Speicher für Wasserwerte."""
    make_config({"labcom": CFG}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app import db, labcom, water

    db.init_db()
    fake = FakeLabcom()
    labcom._transport = httpx.MockTransport(fake)
    labcom.set_token(TOKEN)
    store = water.get_store()
    store.rows.clear()

    def sync(later: float = 0) -> object:
        syncer = labcom.get_syncer()
        syncer.next = 0
        asyncio.run(syncer.step(now=time.time() + later))
        return syncer.health

    return SimpleNamespace(fake=fake, l=labcom, store=store, sync=sync, values=lambda: {(r["key"], r["value"]) for r in store.rows})


def param(key: str):  # noqa: ANN201
    from app.api_water import _load_params

    return next(p for p in _load_params() if p.key == key)


# ------------------------------------------------------------------ Schnittstelle
def test_anfrage_wie_labcom_sie_erwartet(lab):  # noqa: ANN001
    lab.fake.add(1, "PL pH", "8.1", 2, "pH")
    assert lab.sync().ok is True
    r = lab.fake.requests[0]
    assert (r.method, str(r.url)) == ("POST", "https://backend.labcom.cloud/graphql")
    assert r.headers["authorization"] == TOKEN  # ohne „Bearer“
    q = json.loads(r.content)["query"]
    assert "Accounts(id: [7])" in q and "Measurements(from: " in q and "mutation" not in q


@pytest.mark.parametrize("reply, kind", [
    (httpx.Response(401, json={}), "auth"),
    (httpx.Response(200, json={"errors": [{"message": "Unauthorized"}]}), "auth"),
    (httpx.Response(200, json={"data": {"CloudAccount": None}}), "auth"),
    (httpx.Response(200, json={"errors": [{"message": "Cannot query field x"}]}), "other"),
    (httpx.Response(503, text="kaputt"), "server"),
    (httpx.Response(302, headers={"location": "https://anderswo.example/"}), "other"),
    (httpx.Response(200, json={"data": {"CloudAccount": {"Accounts": []}}}), "no_account"),
])
def test_fehler_lassen_werte_stehen(lab, reply, kind):  # noqa: ANN001
    lab.fake.add(1, "PL pH", "8.1", 2)
    lab.sync()
    lab.fake.reply = reply
    h = lab.sync()
    assert (h.ok, h.kind) == (False, kind) and h.error and TOKEN not in h.error
    assert h.success and lab.values() == {("ph", 8.1)}
    lab.fake.reply = None
    assert lab.sync().ok is True and lab.l.get_syncer().health.error is None


def test_nicht_erreichbar_und_gebremst(lab):  # noqa: ANN001
    lab.fake.fail = httpx.ConnectError("weg")
    assert lab.sync().kind == "unreachable"
    lab.fake.fail = None
    lab.fake.reply = httpx.Response(429, headers={"retry-after": "7200"})
    lab.sync()
    assert lab.l.get_syncer().next - time.time() > 7000


# ------------------------------------------------------------------ Einheiten und Zuordnung
@pytest.mark.parametrize("src, dst, factor", [
    ("pH", "", 1.0), ("mg/l", "mg/l", 1.0), ("ppm", "mg/l", 1.0), ("mg/l CaCO3", "°dH", 1 / 17.848), ("(ppm)", "°dH", 1 / 17.848),
    ("°dH", "°dH", 1.0), ("mS/cm", "µS/cm", 1000.0), ("μS/cm", "µS/cm", 1.0), ("µg/l", "mg/l", 0.001),
    ("mmol/l", "°dH", None), ("mV", "mg/l", None),
])
def test_umrechnung(src, dst, factor):  # noqa: ANN001
    from app.labcom import auto_factor

    f = auto_factor(src, dst)
    assert f is None if factor is None else f == pytest.approx(factor)


def test_vorschlag_unterscheidet_nitrit_und_nitrat(lab):  # noqa: ANN001
    from app.api_water import _load_params

    names = ["PL pH", "PL T-Alka", "Nitrite LR", "Nitrate HR", "PL Total Hardness", "PL Calcium Hardness", "Phosphat (PO₄)", "Ammonia", "Conductivity"]
    rows = [lab.l.Measurement(n, 1, "1") for n in names]
    assert lab.l.suggest(_load_params(), rows) == {
        "ph": "PL pH", "kh": "PL T-Alka", "gh": "PL Total Hardness", "nitrit": "Nitrite LR", "nitrat": "Nitrate HR",
        "phosphat": "Phosphat (PO₄)", "ammonium": "Ammonia", "leitwert": "Conductivity"}


# ------------------------------------------------------------------ Abgleich
def test_nur_der_letzte_messwert_mit_zeit_und_umrechnung(lab):  # noqa: ANN001
    lab.fake.add(1, "PL pH", "7.9", 50, "pH")
    new = lab.fake.add(3, "PL pH", "8.14", 2, "pH")
    lab.fake.add(2, "PL pH", "8.0", 20, "pH")
    lab.fake.add(4, "PL T-Alka", "178.48", 2, "mg/l CaCO3")
    lab.fake.add(5, "Unbekannt", "1", 1)
    lab.sync()
    assert lab.values() == {("ph", 8.14), ("kh", 10.0)}
    assert lab.store.latest()["ph"] == (new["timestamp"] * 1000, 8.14)


def test_jede_messung_nur_einmal(lab):  # noqa: ANN001
    row = lab.fake.add(1, "PL pH", "8.1", 5)
    lab.sync()
    lab.store.delete("ph", row["timestamp"] * 1000)  # in der App gelöscht
    lab.sync()
    assert lab.values() == set()
    lab.fake.add(2, "PL pH", "8.2", 1)
    lab.sync()
    assert lab.values() == {("ph", 8.2)}


def test_verlauf_waechst_mit_jeder_messung(lab):  # noqa: ANN001
    lab.fake.add(1, "PL pH", "8.1", 5)
    lab.sync()
    lab.fake.add(2, "PL pH", "8.2", 1)
    lab.sync()
    assert lab.values() == {("ph", 8.1), ("ph", 8.2)}


def test_in_labcom_geaendert_oder_geloescht(lab):  # noqa: ANN001
    lab.fake.add(1, "PL pH", "8.0", 30)
    row = lab.fake.add(2, "PL pH", "81", 5)
    lab.sync()
    row.update(value="8.1", timestamp=row["timestamp"] - 60)  # Tippfehler und Uhrzeit in LabCom berichtigt
    lab.sync()
    assert lab.values() == {("ph", 8.1)}
    lab.fake.rows.remove(row)  # Messung in LabCom gelöscht: die davor ist wieder die letzte
    lab.sync()
    assert lab.values() == {("ph", 8.0)}


def test_von_hand_geaenderter_wert_bleibt(lab):  # noqa: ANN001
    from datetime import datetime, timezone

    lab.fake.add(1, "PL pH", "8.0", 30)
    row = lab.fake.add(2, "PL pH", "8.3", 5)
    lab.sync()
    lab.store.write({"ph": 8.25}, datetime.fromtimestamp(row["timestamp"], timezone.utc))
    lab.fake.rows.remove(row)
    lab.sync()
    assert ("ph", 8.25) in lab.values()


def test_ausserhalb_messbereich_und_uhr_falsch(lab):  # noqa: ANN001
    lab.fake.add(1, "PL Nitrate", "40", 30, "mg/l")
    lab.fake.add(2, "PL Nitrate", "OVERRANGE", 2, "mg/l")
    lab.fake.add(3, "PL pH", "8.1", -30)
    lab.sync()
    assert lab.values() == {("nitrat", 40.0)}
    assert lab.l.param_view(param("nitrat"), None)["issue"] == "over"
    assert lab.l.param_view(param("ph"), None)["issue"] == "future"
    assert lab.l.param_view(param("kh"), None)["issue"] == "empty"
    assert lab.l.param_view(param("gh"), None) is None  # nicht zugeordnet


@pytest.mark.parametrize("raw, unit, issue", [
    ("1000000", "mg/l", "over"), ("-1000000.0", "mg/l", "under"), ("1000000", "pH", "over"), ("1000000", "", "over"),
    ("56028.5", "°dH", "over"), ("100000", "°fH", "over"), ("9991.3", "mmol/l", "over"), ("1000", "g/l", "over"),
    ("1000000", "µg/l", "over"), ("1000000000", "µg/l", "over"), ("-56028,5", "°dH", "under"), ("OVERRANGE", "mg/l", "over"),
    ("UNDERRANGE", "mg/l", "under"), (">500", "mg/l", "over"), ("inf", "mg/l", "over"),
    ("5.2", "°dH", None), ("500", "mg/l CaCO3", None), ("1350", "mg/l", None), ("53000", "µS/cm", None), ("35000", "ppm", None),
    ("8.1", "pH", None), ("0", "mg/l", None), ("-120", "mV", None), ("", "mg/l", None), ("nan", "mg/l", None), ("kaputt", "", None),
])
def test_ausserhalb_messbereich_erkennen(raw, unit, issue):  # noqa: ANN001
    from app.labcom import Measurement, range_issue

    assert range_issue(raw, unit) == issue
    if issue:
        assert Measurement("PL x", 1, raw, unit).value is None


def test_overrange_als_zahl_wird_ignoriert(lab):  # noqa: ANN001
    lab.fake.add(1, "PL T-Alka", "5.2", 30, "°dH")
    lab.sync()
    lab.fake.add(2, "PL T-Alka", "56028.5", 2, "°dH")
    lab.sync()
    assert lab.values() == {("kh", 5.2)}
    assert lab.l.param_view(param("kh"), None)["issue"] == "over"


def _uebernommen_wie_2_32(lab, key: str, row: dict, value: float) -> None:  # noqa: ANN001
    """Stand nach 2.32.0: Die Messung `row` ist als `value` übernommen."""
    from datetime import datetime, timezone

    from app.db import LabcomReading, session

    lab.store.write({key: value}, datetime.fromtimestamp(row["timestamp"], timezone.utc))
    with session() as s:
        s.merge(LabcomReading(parameter=key, account_id=7, name=row["parameter"], measurement_id=str(row["id"]), t=row["timestamp"] * 1000,
                              raw=str(row["value"]), unit=row["unit"], value=value))
    lab.l._readings = None


def test_uebernommener_overrange_verschwindet(lab):  # noqa: ANN001
    from datetime import datetime, timezone

    first = lab.fake.add(1, "PL T-Alka", "5.2", 30, "°dH")
    _uebernommen_wie_2_32(lab, "kh", first, 5.2)
    lab.store.write({"kh": 5.4}, datetime.fromtimestamp(first["timestamp"], timezone.utc))  # in der App berichtigt
    for i, h in ((2, 20), (3, 2)):
        _uebernommen_wie_2_32(lab, "kh", lab.fake.add(i, "PL T-Alka", "56028.5", h, "°dH"), 56028.5)
    ph = lab.fake.add(4, "PL pH", "1000000", 2, "pH")
    _uebernommen_wie_2_32(lab, "ph", ph, 1_000_000.0)
    by_hand = lab.fake.add(5, "PL Nitrate", "1000000", 2, "mg/l")
    _uebernommen_wie_2_32(lab, "nitrat", by_hand, 1_000_000.0)
    lab.store.write({"nitrat": 60.0}, datetime.fromtimestamp(by_hand["timestamp"], timezone.utc))
    for _ in range(2):
        lab.sync()
        assert lab.values() == {("kh", 5.4), ("nitrat", 60.0)}
    assert lab.l.param_view(param("ph"), None)["issue"] == "over"


def test_uebernommener_overrange_auch_wenn_in_labcom_geloescht(lab):  # noqa: ANN001
    row = lab.fake.add(2, "PL T-Alka", "56028.5", 2, "°dH")
    _uebernommen_wie_2_32(lab, "kh", row, 56028.5)
    lab.fake.rows.clear()
    lab.fake.add(1, "PL T-Alka", "5.2", 30, "°dH")
    lab.sync()
    assert lab.values() == {("kh", 5.2)}


def _hinweis(lab, key: str) -> str | None:  # noqa: ANN001
    """Hinweis auf der Kachel zum aktuellen Stand des Speichers."""
    last = lab.store.latest().get(key)
    return lab.l.param_view(param(key), last[0] if last else None)["issue"]


@pytest.mark.parametrize("raw, issue", [("OVERRANGE", "over"), ("56028.5", "over"), ("UNDERRANGE", "under"), ("-56028.5", "under"), ("Fehler", "text")])
def test_hinweis_verschwindet_mit_neuerem_wert_von_hand(lab, raw, issue):  # noqa: ANN001
    from datetime import datetime, timedelta, timezone

    lab.fake.add(1, "PL T-Alka", "5.2", 30, "°dH")
    row = lab.fake.add(2, "PL T-Alka", raw, 2, "°dH")
    lab.sync()
    assert _hinweis(lab, "kh") == issue
    at = datetime.fromtimestamp(row["timestamp"], timezone.utc)
    lab.store.write({"kh": 7.0}, at - timedelta(hours=1))  # älter als die Messung: Hinweis bleibt
    assert _hinweis(lab, "kh") == issue
    lab.store.write({"kh": 7.5}, at.replace(second=0))  # gleiche Minute, Formular ohne Sekunden
    for _ in range(2):
        assert _hinweis(lab, "kh") is None
        assert lab.l.param_view(param("kh"), lab.store.latest()["kh"][0])["current"] is False
        lab.sync()
    lab.fake.add(3, "PL T-Alka", raw, 1, "°dH")  # neue Messung außerhalb: wieder ein Hinweis
    lab.sync()
    assert _hinweis(lab, "kh") == issue and lab.store.latest()["kh"][1] == 7.5


# ------------------------------------------------------------------ UnderRange als 0
@pytest.mark.parametrize("raw, unit", [("UNDERRANGE", "mg/l"), ("-1000000", "mg/l"), ("-56028.5", "°dH"), ("<0.05", "mg/l")])
def test_underrange_ignorieren_oder_als_null(lab, raw, unit):  # noqa: ANN001
    from app.config import get_config

    cfg = get_config().labcom.parameters["nitrat"]
    lab.fake.add(1, "PL Nitrate", "5", 30, "mg/l")
    row = lab.fake.add(2, "PL Nitrate", raw, 2, unit)
    lab.sync()
    assert lab.values() == {("nitrat", 5.0)} and _hinweis(lab, "nitrat") == "under"  # Standard: ignorieren

    cfg.under_zero, cfg.scale = True, 2  # noch nicht übernommen: kommt jetzt
    lab.sync()
    assert lab.values() == {("nitrat", 5.0), ("nitrat", 0.0)}
    t = row["timestamp"] * 1000
    assert lab.store.latest()["nitrat"] == (t, 0.0)
    view = lab.l.param_view(param("nitrat"), t)
    assert (view["issue"], view["current"], view["under"]) == (None, True, True)

    lab.store.delete("nitrat", t)  # in der App gelöscht: kommt nicht wieder
    lab.sync()
    assert lab.values() == {("nitrat", 5.0)}


def test_underrange_als_null_bleibt_und_folgt_labcom(lab):  # noqa: ANN001
    from app.config import get_config

    cfg = get_config().labcom.parameters["nitrat"]
    cfg.under_zero = True
    lab.fake.add(1, "PL Nitrate", "5", 30, "mg/l")
    lab.sync()
    row = lab.fake.add(2, "PL Nitrate", "UNDERRANGE", 2, "?")
    lab.sync()
    cfg.under_zero = False  # abgewählt: übernommene Werte bleiben
    for _ in range(2):
        lab.sync()
        assert lab.values() == {("nitrat", 5.0), ("nitrat", 0.0)}
    cfg.under_zero = True
    row.update(value="0.4", unit="mg/l")  # in LabCom berichtigt
    lab.sync()
    assert lab.values() == {("nitrat", 5.0), ("nitrat", 0.4)}
    row.update(value="UNDERRANGE")
    lab.sync()
    lab.fake.rows.remove(row)  # in LabCom gelöscht
    lab.sync()
    assert lab.values() == {("nitrat", 5.0)}


def test_overrange_bleibt_auch_mit_underrange_als_null_ignoriert(lab):  # noqa: ANN001
    from app.config import get_config

    get_config().labcom.parameters["nitrat"].under_zero = True
    lab.fake.add(1, "PL Nitrate", "5", 30, "mg/l")
    lab.fake.add(2, "PL Nitrate", "1000000", 2, "mg/l")
    lab.sync()
    assert lab.values() == {("nitrat", 5.0)} and _hinweis(lab, "nitrat") == "over"


# ------------------------------------------------------------------ Skalierungsfaktor
def test_skalierungsfaktor_nur_fuer_neue_messungen(lab):  # noqa: ANN001
    from app.config import get_config

    lab.fake.add(1, "PL T-Alka", "5.0", 50, "°dH", 6, 10)
    lab.sync()
    get_config().labcom.parameters["kh"].scale = 2
    lab.sync()
    assert lab.values() == {("kh", 5.0)}  # schon übernommen, bleibt
    row = lab.fake.add(2, "PL T-Alka", "5.2", 2, "°dH", 6, 10)
    lab.sync()
    assert lab.values() == {("kh", 5.0), ("kh", 10.4)}
    lim = lab.l.limits(param("kh"))
    assert (lim.min, lim.max) == (6, 10)  # Grenzwerte gelten für den echten Wert, ohne Faktor
    assert lab.l.param_view(param("kh"), None)["scale"] == 2

    get_config().labcom.parameters["kh"].scale = 3
    lab.sync()
    assert ("kh", 10.4) in lab.values()
    row["value"] = "5.3"  # in LabCom berichtigt: gleiche Messung, gleicher Faktor
    lab.sync()
    assert lab.values() == {("kh", 5.0), ("kh", 10.6)}
    lab.fake.rows.remove(row)  # gelöscht: Der ältere Wert bleibt, wie er übernommen wurde
    for _ in range(2):
        lab.sync()
        assert lab.values() == {("kh", 5.0)}


def test_skalierungsfaktor_zusaetzlich_zur_umrechnung(lab):  # noqa: ANN001
    from app.config import LabcomParamCfg, get_config

    p = get_config().labcom.parameters
    p["kh"].scale, p["nitrat"].factor, p["nitrat"].scale = 2, 4.43, 2
    lab.fake.add(1, "PL T-Alka", "89.24", 2, "mg/l CaCO3")
    lab.fake.add(2, "PL Nitrate", "1.5", 2, "mg/l")
    lab.sync()
    assert lab.values() == {("kh", 10.0), ("nitrat", 13.29)}
    p["nitrat"].factor = 4  # Umrechnung der Einheit berichtigt: gilt auch für den letzten Wert
    lab.sync()
    assert lab.values() == {("kh", 10.0), ("nitrat", 12.0)}
    for bad in (0, -1, 1e9):
        with pytest.raises(ValueError):
            LabcomParamCfg(parameter="PL pH", scale=bad)


def test_fremde_einheit_braucht_faktor(lab):  # noqa: ANN001
    from app.config import get_config

    lab.fake.add(1, "PL T-Alka", "3.5", 2, "mmol/l")
    lab.sync()
    assert lab.values() == set() and lab.l.param_view(param("kh"), None)["issue"] == "unit"
    get_config().labcom.parameters["kh"].factor = 2.804
    lab.sync()
    assert lab.values() == {("kh", 9.814)}


# ------------------------------------------------------------------ Grenzwerte
def test_grenzwerte_aus_labcom_sonst_eigene(lab):  # noqa: ANN001
    from app.config import get_config

    lab.fake.add(1, "PL pH", "8.7", 2, "pH", "7.9", "8.5")
    lab.fake.add(2, "PL T-Alka", "178.48", 2, "mg/l", 142.784, 214.176)
    lab.fake.add(3, "PL Nitrate", "15", 2, "mg/l", 0, 0)  # in LabCom nicht gepflegt
    lab.sync()
    ph, kh, no3 = (lab.l.limits(param(k)) for k in ("ph", "kh", "nitrat"))
    assert (ph.min, ph.max, ph.target, ph.source) == (7.9, 8.5, 8.2, "labcom")
    assert (kh.min, kh.max, kh.source) == (8.0, 12.0, "labcom")
    assert (no3.min, no3.max, no3.source) == (None, 20.0, "app")
    get_config().labcom.parameters["ph"].limits = False
    assert lab.l.limits(param("ph")).source == "app"
    get_config().labcom.parameters["ph"].limits = True
    get_config().labcom.enabled = False
    assert lab.l.limits(param("ph")).max == 8.6


@pytest.mark.parametrize("lo, hi, expected", [
    (None, None, None), (0, 0, None), (7, 7, None), (8, 7, None), (0, None, None),
    (0, 20, (0, 20)), (None, 20, (None, 20)), (7.2, 0, (7.2, None)),
])
def test_idealbereich_leer(lo, hi, expected):  # noqa: ANN001
    from app.labcom import ideal_range

    assert ideal_range(lo, hi) == expected


# ------------------------------------------------------------------ API und Einstellungen
@pytest.fixture
def client(make_config):  # noqa: ANN001, ANN201
    make_config({"auth": {"mode": "users"}}, AQUARIUM_SECRET_KEY="test-schluessel")
    from app import labcom
    from app.main import app

    from .test_users import PASSWORT, login, login_ready, make_user

    fake = FakeLabcom()
    labcom._transport = httpx.MockTransport(fake)
    with TestClient(app) as c:
        c.admin = login(c, "admin", "aquarium")
        assert c.post("/api/auth/password", json={"current": "aquarium", "new": PASSWORT}, headers=c.admin).status_code == 200
        make_user(c, c.admin, "pfleger", "user")
        c.user = login_ready(c, "pfleger")
        c.fake = fake
        yield c


def test_einrichten_ueber_die_api(client):  # noqa: ANN001
    c, fake = client, client.fake
    fake.add(1, "PL pH", "8.7", 2, "pH", 7.9, 8.5)
    fake.add(2, "PL T-Alka", "178.48", 2, "mg/l")
    assert c.get("/api/water/labcom", headers=c.user).json()["enabled"] is False

    probe = c.post("/api/settings/labcom/probe", json={"token": TOKEN}, headers=c.admin).json()
    acc = probe["accounts"][0]
    assert (acc["id"], acc["name"], acc["suggest"]) == (7, "Aquarium", {"ph": "PL pH", "kh": "PL T-Alka"})
    ph = next(p for p in acc["parameters"] if p["name"] == "PL pH")
    assert (ph["value"], ph["min"], ph["max"]) == (8.7, 7.9, 8.5)
    assert next(p for p in acc["parameters"] if p["name"] == "PL T-Alka")["factors"]["kh"] == pytest.approx(1 / 17.848)

    assert c.put("/api/settings/labcom/token", json={"token": "kurz"}, headers=c.admin).status_code == 422
    r = c.put("/api/settings/labcom/token", json={"token": TOKEN}, headers=c.admin)
    assert r.json() == {"set": True, "source": "app", "hint": "…1234", "unreadable": False}
    r = c.put("/api/settings/labcom", json={"value": {"enabled": True, "parameters": {}}}, headers=c.admin)
    assert r.status_code == 422 and "Messstelle" in r.text
    assert c.put("/api/settings/labcom", json={"value": CFG}, headers=c.admin).json() == {"ok": True, "restart_required": False}

    assert c.post("/api/water/labcom/refresh", headers=c.user).json()["ok"] is True
    p = next(x for x in c.get("/api/water/parameters", headers=c.user).json() if x["key"] == "ph")
    assert (p["last"]["value"], p["target_max"], p["limits_source"], p["own"]["target_max"]) == (8.7, 8.5, "labcom", 8.6)
    assert p["status"] == "alarm" or p["status"] == "warn"
    assert p["labcom"]["current"] is True
    assert c.get("/api/water/values/ph", headers=c.user).json()["target_max"] == 8.5
    alerts = c.get("/api/water/reminders", headers=c.user).json()["alerts"]
    assert any("pH 8,70" in a["text"] and "7,90–8,50" in a["text"] for a in alerts)

    page = c.get("/api/settings/labcom", headers=c.admin)
    assert TOKEN not in page.text and page.json()["token"]["hint"] == "…1234" and page.json()["config"]["account_id"] == 7
    before = len(fake.requests)
    c.post("/api/water/labcom/refresh", headers=c.user)  # gleich noch einmal: keine neue Abfrage
    assert len(fake.requests) == before
    assert c.delete("/api/settings/labcom/token", headers=c.admin).json()["set"] is False


def test_token_verschluesselt_und_umgebung_hat_vorrang(lab, monkeypatch):  # noqa: ANN001
    from app import config
    from app.db import Setting, session

    with session() as s:
        assert TOKEN not in s.get(Setting, lab.l.TOKEN_KEY).value
    assert lab.l.get_token() == TOKEN
    monkeypatch.setenv("AQUARIUM_LABCOM_TOKEN", "aus-der-umgebung-9876")
    config.get_secrets.cache_clear()
    assert lab.l.get_token() == "aus-der-umgebung-9876" and lab.l.token_info()["source"] == "env"
    monkeypatch.delenv("AQUARIUM_LABCOM_TOKEN")
    monkeypatch.setenv("AQUARIUM_SECRET_KEY", "anderer-schluessel")
    config.get_secrets.cache_clear()
    from app import auth

    auth.signing_secret.cache_clear()
    assert lab.l.token_info() == {"set": False, "source": "app", "hint": None, "unreadable": True}


def test_demo_simuliert_labcom(make_config):  # noqa: ANN001
    make_config()
    from app import db, labcom
    from app.config import get_config

    db.init_db()
    assert labcom.enabled() is False
    get_config().labcom.enabled = True
    asyncio.run(labcom.get_syncer().step())
    assert labcom.get_syncer().health.ok is True
    assert {k: r.value for k, r in labcom.readings().items()} == {"ph": 8.14, "kh": 9.581, "nitrat": 17.5, "phosphat": 0.16}
    assert labcom.limits(param("ph")).source == "labcom" and labcom.limits(param("nitrat")).source == "app"

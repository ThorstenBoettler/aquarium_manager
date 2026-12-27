"""Wasserwerte aus der LabCom-Cloud (https://labcom.cloud, Photometer PoolLab und PrimeLab), ab 2.32.0.

LabCom ist eine wählbare zweite Quelle neben dem Eintragen von Hand: Je zugeordnetem Wasserwert holt die App den
letzten Messwert und legt ihn mit dem Zeitpunkt der Messung bei den eigenen Wasserwerten ab. Ampel, Trend, Diagramm,
Erinnerung, Alarme, Salzrechner und Export arbeiten damit wie mit einem selbst eingetragenen Wert.

Schnittstelle: GraphQL per POST an API_URL, der Token steht unverändert im Header `Authorization`. Die App liest nur.
Zeiten kommen als Unix-Sekunden, Messwerte als Text ("7.2", außerhalb des Messbereichs "OVERRANGE"/"UNDERRANGE" oder eine
unmöglich große Zahl, siehe range_issue).

Grenzwerte: Stehen in LabCom welche (ideal_low/ideal_high der neuesten Messung) und ist das für den Wert nicht
abgewählt, gelten sie; sonst gelten die aus dem Aquarien Manager. Die eigenen bleiben immer gespeichert.

Der Token liegt verschlüsselt in der Tabelle `settings` oder in AQUARIUM_LABCOM_TOKEN; er steht in keiner Antwort und
keinem Log.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING

import httpx

from . import vault, watchdog
from .config import LabcomCfg, get_config, get_secrets
from .i18n import _

if TYPE_CHECKING:
    from .db import LabcomReading, WaterParameter

log = logging.getLogger("aquarium.labcom")

API_URL = "https://backend.labcom.cloud/graphql"
TOKEN_KEY = "labcom_token"      # Tabelle settings: Token, verschlüsselt (Fernet)
LOOKBACK_DAYS = 1095            # so weit zurück wird der letzte Messwert gesucht (wie water.HISTORY_DAYS)
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
TOTAL_TIMEOUT_S = 60            # eine Abfrage insgesamt (der Watchdog wartet länger)
LOOP_S = 5
MIN_GAP_S = 15                  # „Jetzt abrufen“ fragt LabCom höchstens so oft
FUTURE_MS = 5 * 60_000          # Messungen, die weiter in der Zukunft liegen, zählen noch nicht
MAX_VALUE = 1_000_000
MG_CACO3_PER_DH = 17.848        # 1 °dH = 17,848 mg/l CaCO₃
# Außerhalb des Messbereichs schreibt das Photometer 1000000 bzw. -1000000 statt eines Messwerts. LabCom rechnet auch
# diese Zahl in die gewählte Einheit um (KH in °dH: rund 56028), deshalb zählt ab hier alles als „außerhalb“, je Art der
# Einheit in deren Grundeinheit (_unit). Echte Messwerte liegen weit darunter.
OUT_OF_RANGE_RAW = 900_000
OUT_OF_RANGE = {"mass": 100_000, "none": 100_000, "hardness": 100_000 / MG_CACO3_PER_DH, "conductivity": 500_000, "molar": 1000}
_transport: httpx.AsyncBaseTransport | None = None  # Tests: httpx.MockTransport statt Netz


def enabled() -> bool:
    c = get_config().labcom
    return bool(c.enabled and c.account_id is not None and c.parameters)


# ------------------------------------------------------------------ Token
def _stored() -> tuple[str | None, bool]:
    """(Token, lesbar). Nicht lesbar = mit einem anderen Geheimschlüssel verschlüsselt (Sicherung von einer anderen
    Installation zurückgespielt)."""
    from .db import Setting, session

    with session() as s:
        row = s.get(Setting, TOKEN_KEY)
        enc = row.value if row else None
    if not enc:
        return None, True
    try:
        return vault.fernet("labcom-token").decrypt(enc.encode()).decode(), True
    except Exception:  # noqa: BLE001 - InvalidToken, kaputter Eintrag
        return None, False


def get_token() -> str | None:
    return get_secrets().labcom_token or _stored()[0] or ("demo" if get_config().app.demo else None)


def token_info() -> dict:
    """Für die Einstellungsseite: gesetzt?, Quelle (env/app), letzte 4 Zeichen. Nie der Token selbst."""
    env = get_secrets().labcom_token
    tok, readable = (env, True) if env else _stored()
    return {"set": bool(tok), "source": "env" if env else "app" if tok or not readable else None,
            "hint": "…" + tok[-4:] if tok and len(tok) >= 16 else None, "unreadable": not readable}


def clean_token(token: str) -> str:
    tok = (token or "").strip()
    if not 8 <= len(tok) <= 2000 or any(c.isspace() or not c.isascii() or not c.isprintable() for c in tok):
        raise ValueError(_("Ungültiger LabCom-Token (8 bis 2000 Zeichen ohne Leerzeichen)."))
    return tok


def set_token(token: str) -> None:
    from .db import set_setting

    set_setting(TOKEN_KEY, vault.fernet("labcom-token").encrypt(clean_token(token).encode()).decode())
    log.info("LabCom: API-Token gespeichert")


def clear_token() -> None:
    from .db import Setting, session

    with session() as s:
        row = s.get(Setting, TOKEN_KEY)
        if row:
            s.delete(row)


# ------------------------------------------------------------------ Schnittstelle
class LabcomError(Exception):
    """Fehler beim Abruf. `kind`: unreachable, timeout, auth, pacing, server, no_token, no_account, other."""

    def __init__(self, kind: str, text: str, retry_after: float | None = None) -> None:
        super().__init__(text)
        self.kind, self.text, self.retry_after = kind, text, retry_after


@dataclass
class Measurement:
    parameter: str
    t: int                     # ms (UTC)
    raw: str
    unit: str = ""
    id: str | None = None
    ideal_low: float | None = None
    ideal_high: float | None = None

    @property
    def range_issue(self) -> str | None:
        return range_issue(self.raw, self.unit)

    @property
    def value(self) -> float | None:
        """Messwert oder None (kein Zahlenwert, außerhalb des Messbereichs)."""
        return None if self.range_issue else number(self.raw)

    def usable(self, under_zero: bool) -> float | None:
        """Wert, den die App übernimmt: der Messwert, bei `under_zero` für „unter dem Messbereich“ 0, sonst None."""
        return 0.0 if under_zero and self.range_issue == "under" else self.value


@dataclass
class Account:
    id: int
    name: str
    rows: list[Measurement] = field(default_factory=list)  # neueste zuerst


def number(v: object) -> float | None:
    """Zahl aus "7.2", "7,2" oder 7.2; sonst None ("OVERRANGE", "", null, "<0.05")."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        n = float(v) if isinstance(v, (int, float)) else float(str(v).strip().replace(",", "."))
    except ValueError:
        return None
    return n if math.isfinite(n) and abs(n) <= MAX_VALUE else None


def range_issue(raw: str, unit: str) -> str | None:
    """"over"/"under", wenn das Photometer über bzw. unter seinem Messbereich war, sonst None. LabCom liefert dann einen
    Text ("OVERRANGE", "<0.05") oder die Kennzahl des Photometers (siehe OUT_OF_RANGE)."""
    s = raw.strip().upper()
    if "OVER" in s or s.startswith(">"):
        return "over"
    if "UNDER" in s or s.startswith("<"):
        return "under"
    try:
        v = float(s.replace(",", "."))
    except ValueError:
        return None
    if math.isnan(v):
        return None
    art, factor = ("molar", 1.0) if re.search(r"mol|eq/l|val/l", unit.lower()) else _unit(unit)
    if abs(v) < OUT_OF_RANGE_RAW and abs(v * factor) < OUT_OF_RANGE.get(art, OUT_OF_RANGE_RAW):
        return None
    return "over" if v > 0 else "under"


def _time_ms(v: object) -> int | None:
    """Zeitpunkt aus Unix-Sekunden (Zahl oder Text) in ms."""
    try:
        n = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return int(n * 1000) if math.isfinite(n) and 0 < n < 1e11 else None


def _account(a: dict) -> Account | None:
    try:
        acc = Account(int(a["id"]), " ".join(str(a.get(k) or "").strip() for k in ("forename", "surname")).strip())
    except (KeyError, TypeError, ValueError):
        return None
    for m in a.get("Measurements") or []:
        name = str(m.get("parameter") or "").strip()[:120]
        t = _time_ms(m.get("timestamp"))
        if not name or t is None:
            continue
        acc.rows.append(Measurement(
            parameter=name, t=t, raw=str("" if m.get("value") is None else m["value"]).strip()[:40],
            unit=str(m.get("unit") or "").strip()[:40], id=None if m.get("id") is None else str(m["id"])[:40],
            ideal_low=number(m.get("ideal_low")), ideal_high=number(m.get("ideal_high"))))
    acc.rows.sort(key=lambda m: (m.t, int(m.id) if (m.id or "").isdigit() else 0), reverse=True)
    return acc


def _query(account_id: int | None, since_s: int) -> str:
    only = f"(id: [{int(account_id)}])" if account_id is not None else ""
    return (f"query {{ CloudAccount {{ Accounts{only} {{ id forename surname Measurements(from: {int(since_s)}) "
            "{ id parameter unit value ideal_low ideal_high timestamp } } } }")


AUTH_RE = re.compile(r"unauth|not authori[sz]ed|forbidden|token|permission|credential|log ?in", re.I)


def _client() -> httpx.AsyncClient:
    transport = _transport or (httpx.MockTransport(_demo) if get_config().app.demo else None)
    # Keine Weiterleitungen: Der Token soll nur an LabCom gehen
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False, transport=transport)


def _auth_error() -> LabcomError:
    return LabcomError("auth", _("LabCom lehnt den API-Token ab. Bitte in LabCom prüfen oder einen neuen anlegen."))


async def fetch(token: str, account_id: int | None = None) -> list[Account]:
    """Messstellen mit ihren Messwerten (alle oder nur eine). Wirft LabcomError."""
    query = _query(account_id, int(time.time()) - LOOKBACK_DAYS * 86_400)
    try:
        async with asyncio.timeout(TOTAL_TIMEOUT_S), _client() as client:
            r = await client.post(API_URL, json={"query": query}, headers={"Authorization": token, "Accept": "application/json"})
    except (httpx.TimeoutException, TimeoutError):
        raise LabcomError("timeout", _("Keine Antwort von LabCom (Zeitüberschreitung).")) from None
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        raise LabcomError("unreachable", _("LabCom nicht erreichbar ({e}). Hat der Server Internet?", e=type(e).__name__)) from None
    try:
        body = r.json()
    except ValueError:
        body = None
    body = body if isinstance(body, dict) else {}
    errors = body.get("errors")
    msg = "; ".join(str(e.get("message") if isinstance(e, dict) else e) for e in errors)[:300] if isinstance(errors, list) else ""
    if r.status_code in (401, 403):
        raise _auth_error()
    if r.status_code == 429:
        after = r.headers.get("retry-after", "")
        raise LabcomError("pacing", _("LabCom bremst die Abfragen. Nächster Versuch später."), float(after) if after.isdigit() else None)
    if r.status_code >= 500:
        raise LabcomError("server", _("LabCom ist gerade gestört ({s}).", s=r.status_code))
    data = body.get("data")
    cloud = data.get("CloudAccount") if isinstance(data, dict) else None
    if not isinstance(cloud, dict):
        if AUTH_RE.search(msg) or (r.status_code == 200 and isinstance(data, dict) and not msg):
            raise _auth_error()
        raise LabcomError("other", _("Unerwartete Antwort von LabCom ({m}).", m=msg or r.status_code))
    if msg:
        log.warning("LabCom meldet: %s", msg)
    accounts = [_account(a) for a in cloud.get("Accounts") or [] if isinstance(a, dict)]
    return [a for a in accounts if a is not None]


# ------------------------------------------------------------------ Einheiten
def _unit(u: str) -> tuple[str, float]:
    """(Art, Faktor zur Grundeinheit). Gleiche Art = umrechenbar."""
    s = re.sub(r"[\s()\[\]]", "", unicodedata.normalize("NFKC", u or "").lower()).replace("μ", "µ")
    if s in ("", "-", "ph"):
        return "none", 1.0
    if "dh" in s:
        return "hardness", 1.0
    if re.match(r"°?fh|°f$", s):
        return "hardness", 0.5603
    if re.match(r"°e|°?clark", s):
        return "hardness", 0.7985
    if re.match(r"[µu]g/l|ppb", s):
        return "mass", 0.001
    if re.match(r"mg/l|ppm", s):
        return "mass", 1.0
    if re.match(r"g/l|ppt|‰", s):
        return "mass", 1000.0
    if re.match(r"[µu]s/cm", s):
        return "conductivity", 1.0
    if re.match(r"ms/cm", s):
        return "conductivity", 1000.0
    return s, 1.0


def auto_factor(src: str, dst: str) -> float | None:
    """Faktor von der LabCom-Einheit in die Einheit der App; None = nicht automatisch umrechenbar.

    mg/l und °dH sind nur bei Härte und Alkalinität beides üblich; LabCom rechnet dort in mg/l CaCO₃. Fehlt auf einer
    Seite die Einheit (pH), bleibt der Wert, wie er ist."""
    (a, fa), (b, fb) = _unit(src), _unit(dst)
    if "none" in (a, b):
        return 1.0
    if a == b:
        return fa / fb
    if (a, b) == ("mass", "hardness"):
        return fa / MG_CACO3_PER_DH / fb
    if (a, b) == ("hardness", "mass"):
        return fa * MG_CACO3_PER_DH / fb
    return None


def _round(v: float, decimals: int) -> float:
    return round(v, decimals + 2)


# ------------------------------------------------------------------ Zuordnung vorschlagen
KINDS = [  # Reihenfolge zählt: „Nitrit“ vor „Nitrat“, Calciumhärte vor Gesamthärte
    ("nitrite", r"nitrit|\bno2\b"), ("nitrate", r"nitrat|\bno3\b"), ("ammonia", r"ammoni|\bnh[34]\b"),
    ("phosphate", r"phosph|\bpo4\b"), ("calcium", r"calcium|kalzium|\bca\b"), ("magnesium", r"magnesium|\bmg\b"),
    ("kh", r"\bkh\b|alka|karbonat|carbonat|saurekap"), ("gh", r"\bgh\b|gesamthart|total ?hard|general ?hard"),
    ("conductivity", r"leitwert|leitfah|conductiv|\bec\b"), ("iron", r"\biron\b|eisen|\bfe\b"),
    ("copper", r"copper|kupfer|\bcu\b"), ("silicate", r"silic|silik|kiesel|\bsio2\b"),
    ("potassium", r"potassium|kalium"), ("oxygen", r"oxygen|sauerstoff"), ("ph", r"\bph\b"),
]


def kind(name: str) -> str | None:
    s = unicodedata.normalize("NFKD", name.lower().replace("ß", "ss")).encode("ascii", "ignore").decode()
    s = re.sub(r"[_\-/().]+", " ", s)
    return next((k for k, pattern in KINDS if re.search(pattern, s)), None)


def suggest(params: list[WaterParameter], rows: list[Measurement]) -> dict[str, str]:
    """Wasserwert -> LabCom-Parameter gleicher Art (der zuletzt gemessene)."""
    by_kind: dict[str, str] = {}
    for m in rows:  # neueste zuerst
        k = kind(m.parameter)
        if k:
            by_kind.setdefault(k, m.parameter)
    out = {}
    for p in params:
        k = kind(p.name) or kind(p.key)
        if k in by_kind:
            out[p.key] = by_kind[k]
    return out


# ------------------------------------------------------------------ Grenzwerte und letzter Stand
_readings: dict[str, LabcomReading] | None = None  # Zwischenspeicher der Tabelle labcom_readings


def readings() -> dict[str, LabcomReading]:
    """Zuletzt übernommener Stand je Wasserwert, nur soweit er zur aktuellen Zuordnung gehört."""
    global _readings
    if _readings is None:
        from sqlalchemy import select

        from .db import LabcomReading, session

        with session() as s:
            rows = list(s.scalars(select(LabcomReading)))
            s.expunge_all()
        _readings = {r.parameter: r for r in rows}
    if not enabled():
        return {}
    c = get_config().labcom
    return {k: r for k, r in _readings.items()
            if k in c.parameters and r.name == c.parameters[k].parameter and r.account_id == c.account_id}


def ideal_range(lo: float | None, hi: float | None) -> tuple[float | None, float | None] | None:
    """Idealbereich aus LabCom oder None, wenn dort keiner steht (leer oder 0 bis 0)."""
    hi = hi or None
    if hi is None and not lo:
        return None
    if lo is not None and hi is not None and hi <= lo:
        return None
    return lo, hi


@dataclass
class Limits:
    target: float | None
    min: float | None
    max: float | None
    source: str = "app"  # app | labcom


def limits(p: WaterParameter) -> Limits:
    """Grenzwerte, die für diesen Wasserwert gelten: aus LabCom, wenn dort welche stehen, sonst die eigenen."""
    own = Limits(p.target_value, p.target_min, p.target_max)
    r = readings().get(p.key)
    m = get_config().labcom.parameters.get(p.key)
    if r is None or m is None or not m.limits:
        return own
    rng, f = ideal_range(r.ideal_low, r.ideal_high), m.factor or auto_factor(r.unit, p.unit)
    if rng is None or f is None:
        return own
    lo, hi = (None if x is None else _round(x * f, p.decimals) for x in rng)
    t = own.target  # Zielwert gibt es in LabCom nicht; der eigene gilt, solange er im Bereich liegt
    if t is not None and ((lo is not None and t < lo) or (hi is not None and t > hi)):
        t = None
    return Limits(t, lo, hi, "labcom")


def param_view(p: WaterParameter, last_ms: int | None) -> dict | None:
    """Für die Seite Wasserwerte: Herkunft und Hinweise; None = Wert kommt nicht aus LabCom."""
    m = get_config().labcom.parameters.get(p.key) if enabled() else None
    if m is None:
        return None
    r = readings().get(p.key)
    current = bool(r and r.t is not None and r.t == last_ms)
    issue, issue_t = (r.issue, r.issue_t) if r else (None, None)
    # Ein neuerer Wert (z. B. von Hand eingetragen) überholt die unbrauchbare Messung. Auf die Minute genau, weil das
    # Formular keine Sekunden hat. Falsche Einheit und Uhrzeit bleiben sichtbar, sie treffen auch die nächste Messung.
    if issue in ("over", "under", "text") and last_ms is not None and issue_t is not None and last_ms // 60_000 >= issue_t // 60_000:
        issue = issue_t = None
    return {"name": m.parameter, "current": current, "under": bool(current and r and range_issue(r.raw or "", r.unit) == "under"),
            "issue": issue, "issue_t": issue_t, "unit": r.unit if r else None, "scale": m.scale}


# ------------------------------------------------------------------ Abgleich
def judge(rows: list[Measurement], now_ms: int, under_zero: bool = False,
          ) -> tuple[Measurement | None, Measurement | None, str | None, int | None]:
    """(neueste Messung, neueste brauchbare, Hinweis, Zeitpunkt dazu) aus den Messungen eines Parameters. Brauchbar ist
    ein Zahlenwert, bei `under_zero` auch eine Messung unter dem Messbereich."""
    ahead = [m for m in rows if m.t > now_ms + FUTURE_MS]
    past = [m for m in rows if m.t <= now_ms + FUTURE_MS]
    if not past:
        return None, None, "future" if ahead else "empty", ahead[0].t if ahead else None
    newest = past[0]
    numeric = next((m for m in past if m.usable(under_zero) is not None), None)
    if newest.usable(under_zero) is None:
        return newest, numeric, newest.range_issue or "text", newest.t
    return newest, numeric, "future" if ahead else None, ahead[0].t if ahead else None


def _stored_at(store, key: str, t: int) -> float | None:  # noqa: ANN001
    """Wert, der in der App zu diesem Zeitpunkt steht."""
    at = datetime.fromtimestamp(t / 1000, timezone.utc)
    end = datetime.fromtimestamp((t + 1) / 1000, timezone.utc)
    return next((v for pt, v in store.series(key, at, end) if pt == t), None)


def _holds(store, key: str, t: int, value: float) -> bool:  # noqa: ANN001
    """Steht in der App zu diesem Zeitpunkt noch genau der übernommene Wert?"""
    v = _stored_at(store, key, t)
    return v is not None and math.isclose(v, value, abs_tol=1e-9)


def _drop_out_of_range(store, key: str, unit: str, times: set[int]) -> int:  # noqa: ANN001
    """Werte entfernen, die 2.32.0 aus Messungen außerhalb des Messbereichs übernommen hat. Von Hand berichtigte Werte
    zum selben Zeitpunkt bleiben."""
    n = 0
    for t in sorted(times):
        v = _stored_at(store, key, t)
        if v is not None and range_issue(str(v), unit):
            store.delete(key, t)
            log.info("LabCom: %s %s entfernt (Messung außerhalb des Messbereichs)", key, v)
            n += 1
    return n


def apply(cfg: LabcomCfg, account: Account, now_ms: int) -> int:
    """Letzte Messwerte einer Messstelle übernehmen. Liefert die Zahl der neuen oder geänderten Werte.

    Jede Messung wird genau einmal übernommen: Wer den Wert danach in der App ändert oder löscht, bekommt ihn nicht
    wieder. Wird die Messung in LabCom geändert oder gelöscht, zieht die App den übernommenen Wert nach.

    Der Skalierungsfaktor (`scale`) gilt nur für neue Messungen: Eine übernommene Messung behält den Faktor, mit dem sie
    übernommen wurde. Eine geänderte Umrechnung der Einheit (`factor`) gilt dagegen auch für den letzten Wert."""
    global _readings
    from sqlalchemy import select

    from .db import LabcomReading, WaterParameter, session
    from .water import get_store

    store = get_store()
    with session() as s:
        params = {p.key: (p.unit, p.decimals) for p in s.scalars(select(WaterParameter))}
        prev = {r.parameter: r for r in s.scalars(select(LabcomReading))}
        s.expunge_all()
    changed = 0
    for key, m in cfg.parameters.items():
        if key not in params:
            continue
        unit, decimals = params[key]
        rows = [r for r in account.rows if r.parameter == m.parameter]
        newest, numeric, issue, issue_t = judge(rows, now_ms, m.under_zero)
        measured = numeric.usable(m.under_zero) if numeric else None
        old = prev.get(key)
        if old and (old.name != m.parameter or old.account_id != account.id):
            old = None
        last_t = old.t if old else None  # Zeitpunkt der zuletzt übernommenen Messung
        invalid = {r.t for r in rows if r.range_issue}
        # Übernommene Messung außerhalb des Messbereichs: bei „unter“ als 0 gewollt (under_zero), sonst von 2.32.0
        if old and old.t is not None and old.value != 0 and range_issue(old.raw or "", old.unit):
            invalid.add(old.t)
            old = None  # war nie ein Messwert: Es zählt die letzte brauchbare Messung davor
        changed += _drop_out_of_range(store, key, unit, invalid)
        out = LabcomReading(parameter=key, account_id=account.id, name=m.parameter, unit="", issue=issue, issue_t=issue_t, scale=m.scale)
        if old:  # übernommene Messung merken, auch wenn gerade nichts Brauchbares kommt
            out.measurement_id, out.t, out.raw, out.value, out.scale = old.measurement_id, old.t, old.raw, old.value, old.scale
        if newest:
            out.unit, out.ideal_low, out.ideal_high = newest.unit, newest.ideal_low, newest.ideal_high
        factor = m.factor or (auto_factor(numeric.unit, unit) if numeric else None) or (1.0 if measured == 0 else None)
        if numeric and factor is None:
            out.issue, out.issue_t, out.unit = "unit", numeric.t, numeric.unit
        elif numeric and measured is not None and factor is not None:
            known = old is not None and (old.measurement_id == numeric.id if numeric.id else old.t == numeric.t)
            scale = old.scale if old and known else m.scale
            value = _round(measured * factor * scale, decimals)
            same = bool(old and old.measurement_id == numeric.id and old.t == numeric.t and old.value == value)
            if not same:
                if old and old.t is not None and old.value is not None and old.t != numeric.t:
                    edited = old.measurement_id is not None and old.measurement_id == numeric.id
                    gone = numeric.t < old.t and all(r.id != old.measurement_id for r in rows)
                    if (edited or gone) and _holds(store, key, old.t, old.value):
                        store.delete(key, old.t)
                # Zurück zu einer älteren Messung: Steht sie schon in der App, bleibt sie, wie sie dort ist
                if known or last_t is None or numeric.t >= last_t or _stored_at(store, key, numeric.t) is None:
                    store.write({key: value}, datetime.fromtimestamp(numeric.t / 1000, timezone.utc))
                    changed += 1
            out.measurement_id, out.t, out.raw, out.value, out.scale = numeric.id, numeric.t, numeric.raw, value, scale
        with session() as s:
            s.merge(out)
        _readings = None
    return changed


@dataclass
class Health:
    ok: bool | None = None        # None = noch nicht abgerufen
    kind: str | None = None
    error: str | None = None
    checked: float | None = None  # letzter Versuch
    success: float | None = None  # letzter erfolgreicher Abruf


class Syncer:
    """Hintergrundaufgabe „LabCom“: alle `interval_min` Minuten abrufen, nach geänderten Einstellungen sofort."""

    def __init__(self) -> None:
        self.health = Health()
        self.next = 0.0
        self.sig: str | None = None
        self.lock = asyncio.Lock()

    async def run(self) -> None:
        while True:
            try:
                await self.step()
            except Exception:  # noqa: BLE001
                log.exception("LabCom-Abruf fehlgeschlagen")
            watchdog.beat("labcom")
            await asyncio.sleep(LOOP_S)

    async def step(self, now: float | None = None, force: bool = False) -> None:
        async with self.lock:
            now = time.time() if now is None else now
            if not enabled():
                self.health, self.sig = Health(), None
                return
            cfg = get_config().labcom.model_copy(deep=True)
            sig = json.dumps(cfg.model_dump(), sort_keys=True)
            if sig != self.sig:  # neue Einstellungen: gleich abrufen
                self.sig, self.next, self.health = sig, now, Health()
            elif force and (self.health.checked is None or now - self.health.checked >= MIN_GAP_S):
                self.next = now
            if now < self.next:
                return
            self.next = now + cfg.interval_min * 60
            await self._sync(cfg, now)

    async def _sync(self, cfg: LabcomCfg, now: float) -> None:
        h = self.health
        h.checked = now
        try:
            token = await asyncio.to_thread(get_token)
            if not token:
                raise LabcomError("no_token", _("Es ist kein gültiger LabCom-Token gespeichert. Bitte unter Einstellungen > Wasserwerte aus LabCom eintragen."))
            accounts = await fetch(token, cfg.account_id)
            account = next((a for a in accounts if a.id == cfg.account_id), None)
            if account is None:
                raise LabcomError("no_account", _("Die Messstelle gibt es in LabCom nicht mehr. Bitte in den Einstellungen neu auswählen."))
        except LabcomError as e:
            if h.kind != e.kind:
                log.warning("LabCom-Abruf fehlgeschlagen (%s): %s", e.kind, e.text)
            h.ok, h.kind, h.error = False, e.kind, e.text
            if e.retry_after:
                self.next = max(self.next, now + e.retry_after)
            return
        try:
            n = await asyncio.to_thread(apply, cfg, account, int(now * 1000))
        except Exception:
            h.ok, h.kind, h.error = False, "store", _("Die Werte aus LabCom konnten nicht gespeichert werden (Details im Log).")
            raise
        h.ok, h.kind, h.error, h.success = True, None, None, now
        if n:
            log.info("LabCom: %d Wasserwerte übernommen", n)


_syncer: Syncer | None = None


def get_syncer() -> Syncer:
    global _syncer
    if _syncer is None:
        _syncer = Syncer()
    return _syncer


def status_view() -> dict:
    """Zustand für die Seite Wasserwerte und die Einstellungen."""
    h, ms = get_syncer().health, lambda x: int(x * 1000) if x else None
    c = get_config().labcom
    return {"enabled": enabled(), "account_name": c.account_name, "interval_min": c.interval_min, "ok": h.ok, "error": h.error,
            "checked": ms(h.checked), "success": ms(h.success)}


# ------------------------------------------------------------------ Einstellungsseite: Messstellen und Parameter
async def probe(token: str, params: list[WaterParameter]) -> dict:
    """Messstellen mit ihren Parametern (letzter Messwert, Einheit, Grenzwerte), Vorschlag für die Zuordnung und
    Umrechnungsfaktoren in die Einheit jedes Wasserwerts (null = nicht automatisch umrechenbar)."""
    try:
        accounts = await fetch(token)
    except LabcomError as e:
        return {"ok": False, "error": e.text, "accounts": []}
    now_ms = int(time.time() * 1000)
    out = []
    for a in accounts:
        names = sorted({m.parameter for m in a.rows}, key=str.lower)
        items = []
        for name in names:
            newest, numeric, issue, _t = judge([m for m in a.rows if m.parameter == name], now_ms)
            show = numeric or newest
            rng = ideal_range(newest.ideal_low, newest.ideal_high) if newest else None
            unit = show.unit if show else ""
            items.append({"name": name, "unit": unit, "value": numeric.value if numeric else None, "t": show.t if show else None,
                          "issue": issue, "min": rng[0] if rng else None, "max": rng[1] if rng else None,
                          "factors": {p.key: auto_factor(unit, p.unit) for p in params}})
        out.append({"id": a.id, "name": a.name or f"#{a.id}", "parameters": items, "suggest": suggest(params, a.rows)})
    return {"ok": True, "error": None, "accounts": sorted(out, key=lambda x: str(x["name"]).lower())}


# ------------------------------------------------------------------ Demo
DEMO_ACCOUNT = 4711
_demo_start = time.time()


def demo_config() -> LabcomCfg:
    """Demo-Modus: vorbelegt, aber ausgeschaltet."""
    names = {"ph": "PL pH", "kh": "PL T-Alka", "nitrat": "PL Nitrate", "phosphat": "PL Phosphate"}
    return LabcomCfg(account_id=DEMO_ACCOUNT, account_name="Aquarium Wohnzimmer",
                     parameters={k: {"parameter": v} for k, v in names.items()})


def _demo(request: httpx.Request) -> httpx.Response:
    """Simulierte LabCom-Cloud: zwei Messstellen, Alkalinität in mg/l CaCO₃, Grenzwerte nur für pH und Alkalinität."""
    query = json.loads(request.content or b"{}").get("query", "")
    n = 0

    def m(parameter: str, unit: str, hours: float, value: str, lo: float | None = None, hi: float | None = None) -> dict:
        nonlocal n
        n += 1
        return {"id": 90_000 + n, "parameter": parameter, "unit": unit, "value": value, "ideal_low": lo, "ideal_high": hi,
                "timestamp": int(_demo_start - hours * 3600)}

    aquarium = {"id": DEMO_ACCOUNT, "forename": "Aquarium", "surname": "Wohnzimmer", "Measurements": [
        m("PL pH", "pH", 3, "8.14", 7.9, 8.5), m("PL pH", "pH", 171, "8.02", 7.9, 8.5),
        m("PL T-Alka", "mg/l CaCO3", 3, "171", 150, 215), m("PL Nitrate", "mg/l", 3, "17.5"), m("PL Nitrate", "mg/l", 171, "15"),
        m("PL Nitrite", "mg/l", 3, "-1000000"), m("PL Phosphate", "mg/l", 3, "1000000"), m("PL Phosphate", "mg/l", 171, "0.16"), m("PL Iron LR", "mg/l", 171, "0.05")]}
    pool = {"id": 4712, "forename": "Pool", "surname": "Garten", "Measurements": [
        m("PL pH", "pH", 2000, "7.21", 7.0, 7.4), m("PL Chlorine Free", "mg/l", 2000, "0.62", 0.3, 1.5)]}
    only = re.search(r"Accounts\(id: \[(\d+)\]\)", query)
    accounts = [a for a in (aquarium, pool) if not only or a["id"] == int(only.group(1))]
    return httpx.Response(200, json={"data": {"CloudAccount": {"Accounts": accounts}}})

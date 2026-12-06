"""CSV-Export: Tabellen so schreiben, dass Excel sie per Doppelklick richtig öffnet.

Deutsch: Semikolon als Trenner, Dezimalkomma, Datum TT.MM.JJJJ HH:MM:SS. Englisch: Komma, Dezimalpunkt, ISO-Datum.
Immer UTF-8 mit BOM (sonst zeigt Excel Umlaute falsch) und Zeiten in der Zeitzone der App (app.timezone).
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi.responses import Response

from . import i18n
from .config import get_config

BOM = "﻿"


@dataclass(frozen=True)
class Style:
    sep: str
    decimal: str
    dt_fmt: str
    date_fmt: str


def style(lang: str | None = None) -> Style:
    if (lang or i18n.get_lang()) == "de":
        return Style(";", ",", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y")
    return Style(",", ".", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d")


class Table:
    """Sammelt Zeilen und formatiert Zahlen, Zeiten und Wahrheitswerte einheitlich."""

    def __init__(self, header: list[str], lang: str | None = None) -> None:
        self.st = style(lang)
        self.tz = ZoneInfo(get_config().app.timezone)
        self.header = header
        self.rows: list[list[str]] = []

    def num(self, v: float | int | None, decimals: int | None = None) -> str:
        if v is None:
            return ""
        if isinstance(v, bool):
            v = int(v)
        if decimals is not None:
            s = f"{v:.{decimals}f}"
        elif isinstance(v, int):
            s = str(v)
        else:
            s = f"{v:.6f}".rstrip("0").rstrip(".")
            if s in ("-0", ""):
                s = "0"
        return s.replace(".", self.st.decimal)

    def time(self, v: int | datetime | None) -> str:
        """Zeitpunkt (ms seit Epoche oder UTC-datetime, auch ohne Zeitzone) in der App-Zeitzone."""
        if v is None:
            return ""
        if isinstance(v, datetime):
            dt = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        else:
            dt = datetime.fromtimestamp(v / 1000, timezone.utc)
        return dt.astimezone(self.tz).strftime(self.st.dt_fmt)

    def day(self, d: date | str) -> str:
        if isinstance(d, str):
            d = date.fromisoformat(d)
        return d.strftime(self.st.date_fmt)

    def add(self, *cells: str | None) -> None:
        self.rows.append(["" if c is None else str(c) for c in cells])

    def text(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=self.st.sep, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        w.writerow(self.header)
        w.writerows(_safe(r) for r in self.rows)
        return BOM + buf.getvalue()

    def response(self, name: str) -> Response:
        stamp = datetime.now(self.tz).strftime("%Y-%m-%d")
        filename = f"aquarium-{name}-{stamp}.csv"
        return Response(self.text().encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"})


def _safe(row: list[str]) -> list[str]:
    """Schützt vor Formel-Einschleusung: Text, der mit =, +, -, @ beginnt, aber keine Zahl ist, bekommt ein Hochkomma."""
    out = []
    for c in row:
        if c and c[0] in "=+-@\t\r" and not _is_number(c):
            c = "'" + c
        out.append(c)
    return out


def _is_number(s: str) -> bool:
    try:
        float(s.replace(",", "."))
        return True
    except ValueError:
        return False


def user_label(name: str | None, gone: set[str]) -> str:
    if not name:
        return ""
    return i18n._("{name} (gelöscht)", name=name) if name in gone else name

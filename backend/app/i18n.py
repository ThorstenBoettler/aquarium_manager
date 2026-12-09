"""Texte des Backends (Fehlermeldungen, Hinweise, Push-Nachrichten) in mehreren Sprachen.

Quelltexte sind deutsch (Basissprache). `_("Text", n=3)` liefert den Text in der aktiven Sprache;
fehlt eine Übersetzung, bleibt der deutsche Text. Neue Sprache: Datei `locales/<code>.py` mit
`MESSAGES = {"deutscher Text": "translation"}` anlegen – sie wird automatisch gefunden.
Die Sprache meldet das Frontend bei jeder Anfrage (Header X-Lang); sie gilt für diese Anfrage und wird
ab 2.19.0 je Benutzer gespeichert, damit jeder seine Push-Nachrichten in seiner Sprache bekommt. Daneben gibt es
die Sprache des Servers (`default_lang`) für Hintergrundmeldungen, das Log und Geräte ohne Benutzerkonto.
"""
from __future__ import annotations

import importlib
import logging
import pkgutil
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

log = logging.getLogger("aquarium")

DEFAULT = "de"
_catalogs: dict[str, dict[str, str]] = {DEFAULT: {}}
_default = DEFAULT  # Sprache des Servers (gespeichert in settings.language)
_current: ContextVar[str | None] = ContextVar("aquarium_lang", default=None)  # Sprache der laufenden Anfrage


def _load() -> None:
    from . import locales

    for m in pkgutil.iter_modules(locales.__path__):
        try:
            _catalogs[m.name] = importlib.import_module(f"{__package__}.locales.{m.name}").MESSAGES
        except Exception:  # defekte Sprachdatei darf die App nicht stoppen
            log.exception("Sprachdatei %s nicht ladbar", m.name)


_load()


def languages() -> list[str]:
    return sorted(_catalogs)


def normalize(code: str | None) -> str | None:
    """Sprachcode aus einem Header o. Ä. ("en-US" -> "en"); None, wenn es die Sprache nicht gibt."""
    code = (code or "").strip().lower()[:2]
    return code if code in _catalogs else None


def get_lang() -> str:
    """Sprache für Texte jetzt: die der Anfrage bzw. des Empfängers (siehe `use`), sonst die des Servers."""
    return _current.get() or _default


def default_lang() -> str:
    return _default


def set_lang(code: str | None) -> bool:
    """Setzt die Sprache des Servers; True, wenn sie sich geändert hat."""
    global _default
    code = normalize(code)
    if code and code != _default:
        _default = code
        return True
    return False


@contextmanager
def use(code: str | None) -> Iterator[None]:
    """Texte im Block in dieser Sprache (unbekannt oder None = Sprache des Servers)."""
    token = _current.set(normalize(code))
    try:
        yield
    finally:
        _current.reset(token)


def set_request_lang(code: str | None) -> None:
    """Sprache der laufenden Anfrage (Middleware); gilt nur in deren Kontext."""
    _current.set(normalize(code))


def _(text: str, **params) -> str:
    out = _catalogs.get(get_lang(), {}).get(text, text)
    out = out.format(**params) if params else out
    if "°C" in out:  # gewählte Temperatureinheit (Zahlen rechnen die Aufrufer um)
        from .units import text as unit_text

        out = unit_text(out)
    return out


def weekday(i: int) -> str:
    return [_("Mo"), _("Di"), _("Mi"), _("Do"), _("Fr"), _("Sa"), _("So")][i]

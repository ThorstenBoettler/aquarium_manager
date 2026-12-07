"""Texte des Backends (Fehlermeldungen, Hinweise, Push-Nachrichten) in mehreren Sprachen.

Quelltexte sind deutsch (Basissprache). `_("Text", n=3)` liefert den Text in der aktiven Sprache;
fehlt eine Übersetzung, bleibt der deutsche Text. Neue Sprache: Datei `locales/<code>.py` mit
`MESSAGES = {"deutscher Text": "translation"}` anlegen – sie wird automatisch gefunden.
Die aktive Sprache meldet das Frontend bei jeder Anfrage (Header X-Lang bzw. Accept-Language)
und sie wird gespeichert, damit Push-Nachrichten und Hintergrundmeldungen dieselbe Sprache nutzen.
"""
from __future__ import annotations

import importlib
import logging
import pkgutil

log = logging.getLogger("aquarium")

DEFAULT = "de"
_catalogs: dict[str, dict[str, str]] = {DEFAULT: {}}
_lang = DEFAULT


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


def get_lang() -> str:
    return _lang


def set_lang(code: str | None) -> bool:
    """Setzt die aktive Sprache; True, wenn sie sich geändert hat."""
    global _lang
    code = (code or "").strip().lower()[:2]
    if code in _catalogs and code != _lang:
        _lang = code
        return True
    return False


def _(text: str, **params) -> str:
    out = _catalogs.get(_lang, {}).get(text, text)
    out = out.format(**params) if params else out
    if "°C" in out:  # gewählte Temperatureinheit (Zahlen rechnen die Aufrufer um)
        from .units import text as unit_text

        out = unit_text(out)
    return out


def weekday(i: int) -> str:
    return [_("Mo"), _("Di"), _("Mi"), _("Do"), _("Fr"), _("Sa"), _("So")][i]

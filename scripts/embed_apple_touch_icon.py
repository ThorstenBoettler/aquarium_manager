#!/usr/bin/env python3
"""Bettet frontend/public/apple-touch-icon.png als Data-URI in frontend/src/index.html ein.

Hintergrund: iOS 27 zeigt bei „Zum Home-Bildschirm“ nur den Anfangsbuchstaben, obwohl der
Server das Icon korrekt ausliefert. Mit dem Icon direkt im href klappt es. Die Einbettung muss
in der Quell-index.html stehen (nicht nachträglich im Build), damit Build und Service Worker
dieselbe Datei sehen.

Aufruf nach jeder Änderung am Icon:
    python3 scripts/embed_apple_touch_icon.py           # Zeile neu schreiben
    python3 scripts/embed_apple_touch_icon.py --check   # nur prüfen (Exit-Code 1 bei Abweichung)

Das PNG muss 180×180 Pixel, 8 Bit RGB und ohne Transparenz sein (iOS ignoriert transparente Icons).
"""
from __future__ import annotations

import base64
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PNG = ROOT / "frontend" / "public" / "apple-touch-icon.png"
INDEX = ROOT / "frontend" / "src" / "index.html"
LINE_RE = re.compile(r'^([ \t]*)<link rel="apple-touch-icon"[^>]*>[ \t]*$', re.M)
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def check_png(data: bytes) -> None:
    """Bricht ab, wenn das PNG nicht 180×180, 8 Bit RGB ohne Transparenz ist."""
    if data[:8] != PNG_SIG or data[12:16] != b"IHDR":
        raise ValueError("apple-touch-icon.png ist kein gültiges PNG")
    width, height, depth, color = struct.unpack(">IIBB", data[16:26])
    if (width, height) != (180, 180):
        raise ValueError(f"apple-touch-icon.png muss 180×180 sein, ist {width}×{height}")
    if depth != 8 or color != 2:  # Farbtyp 2 = RGB ohne Alphakanal
        raise ValueError(f"apple-touch-icon.png muss 8 Bit RGB ohne Alpha sein (Bittiefe {depth}, Farbtyp {color})")
    if b"tRNS" in data[: data.find(b"IDAT")]:
        raise ValueError("apple-touch-icon.png enthält Transparenz (tRNS)")


def expected_line(data: bytes, indent: str = "  ") -> str:
    b64 = base64.b64encode(data).decode("ascii")
    return f'{indent}<link rel="apple-touch-icon" sizes="180x180" href="data:image/png;base64,{b64}">'


def render(index_html: str, data: bytes) -> str:
    m = LINE_RE.search(index_html)
    if not m:
        raise ValueError('In index.html fehlt <link rel="apple-touch-icon" …>')
    return index_html[: m.start()] + expected_line(data, m.group(1)) + index_html[m.end():]


def main(argv: list[str]) -> int:
    data = PNG.read_bytes()
    check_png(data)
    old = INDEX.read_text(encoding="utf-8")
    new = render(old, data)
    if "--check" in argv:
        if new != old:
            print("index.html passt nicht zu apple-touch-icon.png – scripts/embed_apple_touch_icon.py ausführen.")
            return 1
        print("apple-touch-icon in index.html ist aktuell.")
        return 0
    if new != old:
        INDEX.write_text(new, encoding="utf-8")
        print("index.html aktualisiert.")
    else:
        print("index.html war schon aktuell.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

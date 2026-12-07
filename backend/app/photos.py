"""Fotos für das Tagebuch: auf dem Server verkleinern und als JPEG speichern.

Handyfotos haben oft 4–12 MB. Gespeichert wird eine Fassung mit höchstens MAX_SIDE Pixeln an der langen Seite
(reicht für Vollbild auf Handy und Monitor) und eine kleine Vorschau. Die Ausrichtung aus den EXIF-Daten wird
angewendet, alle Metadaten (auch GPS-Position) fallen dabei weg.
"""
from __future__ import annotations

import io
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from .i18n import _

MAX_UPLOAD = 30 * 1024 * 1024  # Bytes je hochgeladenem Foto
MAX_SIDE = 1920
THUMB_SIDE = 480
QUALITY = 82
THUMB_QUALITY = 72
MAX_PIXELS = 80_000_000  # Schutz vor „Dekompressionsbomben“
FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "MPO", "HEIF", "AVIF"}

try:  # HEIC (iPhone) nur, wenn pillow-heif installiert ist; Safari wandelt beim Hochladen meist selbst in JPEG um
    from pillow_heif import register_heif_opener  # type: ignore[import-not-found]

    register_heif_opener()
except ImportError:  # pragma: no cover
    pass


class PhotoError(ValueError):
    """Bild nicht lesbar oder zu groß; Text ist für die Oberfläche."""


@dataclass(frozen=True)
class Processed:
    data: bytes
    thumb: bytes
    width: int
    height: int


def _jpeg(img: Image.Image, side: int, quality: int) -> tuple[bytes, int, int]:
    im = img.copy()
    im.thumbnail((side, side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue(), im.width, im.height


def process(raw: bytes) -> Processed:
    if not raw:
        raise PhotoError(_("Keine Datei erhalten."))
    if len(raw) > MAX_UPLOAD:
        raise PhotoError(_("Das Foto ist zu groß (höchstens {n} MB).", n=MAX_UPLOAD // 2**20))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(raw))
            if img.format not in FORMATS:
                raise PhotoError(_("Dieses Bildformat wird nicht unterstützt. Bitte JPEG, PNG oder WebP verwenden."))
            if img.width * img.height > MAX_PIXELS:
                raise PhotoError(_("Das Foto hat zu viele Pixel."))
            img.load()
            img = ImageOps.exif_transpose(img)
    except PhotoError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise PhotoError(_("Die Datei ist kein lesbares Bild.")) from None
    except (OSError, ValueError, SyntaxError):
        raise PhotoError(_("Die Datei ist kein lesbares Bild.")) from None
    if img.mode in ("RGBA", "LA", "P", "PA"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")
    data, w, h = _jpeg(img, MAX_SIDE, QUALITY)
    thumb, _w, _h = _jpeg(img, THUMB_SIDE, THUMB_QUALITY)
    return Processed(data, thumb, w, h)

"""PWA-Icons: apple-touch-icon als Data-URI in index.html, Manifest-Content-Type."""
import base64
import importlib.util
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "frontend" / "public"
INDEX = ROOT / "frontend" / "src" / "index.html"


def _script():
    spec = importlib.util.spec_from_file_location("embed_icon", ROOT / "scripts" / "embed_apple_touch_icon.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_apple_touch_icon_180_rgb_ohne_alpha():
    data = (PUBLIC / "apple-touch-icon.png").read_bytes()
    width, height, depth, color = struct.unpack(">IIBB", data[16:26])
    assert (width, height, depth, color) == (180, 180, 8, 2)
    assert b"tRNS" not in data
    _script().check_png(data)  # wirft bei Abweichung


def test_index_html_enthaelt_aktuelles_icon_als_data_uri():
    """Schlägt fehl, wenn das PNG geändert, das Skript aber nicht ausgeführt wurde."""
    data = (PUBLIC / "apple-touch-icon.png").read_bytes()
    html = INDEX.read_text(encoding="utf-8")
    href = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
    assert f'<link rel="apple-touch-icon" sizes="180x180" href="{href}">' in html
    assert html.count('rel="apple-touch-icon"') == 1
    assert _script().render(html, data) == html


def test_icon_dateien_und_manifest_bleiben():
    for name in ("apple-touch-icon.png", "icon-192.png", "icon-512.png", "icon-maskable-512.png"):
        assert (PUBLIC / name).is_file()
    manifest = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert {(i["src"], i["purpose"]) for i in manifest["icons"]} == {
        ("icon-192.png", "any"), ("icon-512.png", "any"), ("icon-maskable-512.png", "maskable"),
    }


def test_manifest_content_type(demo_config):
    from app.main import static_media_type

    assert static_media_type(Path("manifest.webmanifest")) == "application/manifest+json"
    assert static_media_type(Path("icon-192.png")) is None

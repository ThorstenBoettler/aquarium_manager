"""Versionsnummer steht an drei Stellen und muss überall gleich sein."""
import json
import re
from pathlib import Path

from app import __version__

ROOT = Path(__file__).resolve().parents[2]


def test_version_wie_frontend():
    pkg = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert pkg["version"] == __version__


def test_version_wie_changelog():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## \[([^\]]+)\]", text, re.M).group(1) == __version__

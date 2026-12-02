#!/usr/bin/env python3
"""Erzeugt PIN-Hash und Secret Key für die aquarium.env.

Aufruf (aus dem Projektordner):  python3 scripts/hash_pin.py
"""
import getpass
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app.auth import hash_pin  # noqa: E402

pin = getpass.getpass("Neue PIN (mind. 4 Zeichen): ")
if len(pin) < 4:
    sys.exit("PIN zu kurz.")
if pin != getpass.getpass("PIN wiederholen: "):
    sys.exit("PINs stimmen nicht überein.")

print("\nIn /etc/aquarium/aquarium.env eintragen:\n")
print(f"AQUARIUM_PIN_HASH='{hash_pin(pin)}'")
print(f"AQUARIUM_SECRET_KEY={secrets.token_hex(32)}")
print("\nHinweis: Ein neuer Secret Key meldet alle Geräte ab.")

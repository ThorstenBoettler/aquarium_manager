"""Verschlüsselung für Tokens, die ein Admin in der App eingibt (OpenWA, LabCom): Fernet mit einem Schlüssel, der per
HMAC aus dem Geheimschlüssel der App abgeleitet wird, je Zweck ein anderer."""
from __future__ import annotations

import base64
import hashlib
import hmac


def fernet(purpose: str):  # noqa: ANN201
    from cryptography.fernet import Fernet

    from .auth import signing_secret

    digest = hmac.new(signing_secret().encode(), f"aquarium:{purpose}".encode(), hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(digest))

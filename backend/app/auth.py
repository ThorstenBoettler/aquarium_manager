"""PIN-Login mit langlebigem, signiertem Token (ohne Extra-Abhängigkeiten)."""
from __future__ import annotations
from .i18n import _

import base64
import hashlib
import hmac
import os
import time
from collections import defaultdict

from fastapi import HTTPException, Request

from .config import get_config, get_secrets

# scrypt-Parameter (müssen zu scripts/hash_pin.py passen)
_N, _R, _P = 2**14, 8, 1

_failures: dict[str, list[float]] = defaultdict(list)


def hash_pin(pin: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(pin.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except ValueError:
        return False
    actual = hashlib.scrypt(pin.encode(), salt=salt, n=_N, r=_R, p=_P)
    return hmac.compare_digest(actual, expected)


def _sign(payload: str) -> str:
    key = get_secrets().secret_key.encode()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def create_token() -> str:
    expires = int(time.time()) + get_config().auth.token_days * 86400
    payload = str(expires)
    return f"{payload}.{_sign(payload)}"


def token_valid(token: str) -> bool:
    try:
        payload, sig = token.split(".")
        if not hmac.compare_digest(sig, _sign(payload)):
            return False
        return int(payload) > time.time()
    except ValueError:
        return False


def auth_required() -> bool:
    return get_config().auth.mode == "pin"


def check_lockout(ip: str) -> int:
    """Verbleibende Sperrsekunden (0 = nicht gesperrt)."""
    cfg = get_config().auth
    window = cfg.lockout_min * 60
    now = time.time()
    _failures[ip] = [t for t in _failures[ip] if now - t < window]
    if len(_failures[ip]) >= cfg.max_attempts:
        return int(window - (now - _failures[ip][0]))
    return 0


def register_failure(ip: str) -> None:
    _failures[ip].append(time.time())


def clear_failures(ip: str) -> None:
    _failures.pop(ip, None)


def is_authenticated(request: Request) -> bool:
    if not auth_required():
        return True
    header = request.headers.get("authorization", "")
    return header.startswith("Bearer ") and token_valid(header[7:])


def require_auth(request: Request) -> None:
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail=_("Nicht angemeldet"))

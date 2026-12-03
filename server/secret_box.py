from __future__ import annotations

import base64

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from server import settings

_PREFIX = "v1:"
_INFO = b"nod:apple-refresh-token"


def _fernet() -> Fernet:
    raw_secret = (settings.AUTH_SECRET or "").encode("utf-8")
    key = base64.urlsafe_b64encode(
        HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=_INFO,
        ).derive(raw_secret)
    )
    return Fernet(key)


def encrypt_token(plain: str) -> str:
    if not plain:
        return ""
    token = _fernet().encrypt(plain.encode("utf-8")).decode("ascii")
    return f"{_PREFIX}{token}"


def decrypt_token(blob: str) -> str | None:
    if not isinstance(blob, str) or not blob.startswith(_PREFIX):
        return None
    token = blob[len(_PREFIX) :]
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except Exception:
        return None

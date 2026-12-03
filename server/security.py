from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Cookie, Header, HTTPException, Request

from server.db import User, db_session
from server.settings import AUTH_DISABLED, AUTH_SECRET, COOKIE_NAME, TOKEN_DAYS

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, stored: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), stored.encode("utf-8"))
    except ValueError:
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_id() -> str:
    return secrets.token_hex(16)


def issue_jwt(user_id: str, email: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=TOKEN_DAYS)).timestamp()),
    }
    return jwt.encode(payload, AUTH_SECRET, algorithm="HS256")


def decode_jwt(token: str) -> dict:
    return jwt.decode(token, AUTH_SECRET, algorithms=["HS256"])


def valid_email(email: str) -> bool:
    return bool(EMAIL_RE.match((email or "").strip().lower()))


def cookie_kwargs(https: bool) -> dict:
    return {
        "key": COOKIE_NAME,
        "httponly": True,
        "samesite": "lax",
        "secure": https,
        "max_age": TOKEN_DAYS * 86400,
        "path": "/",
    }


NATIVE_RETURN_COOKIE = "nod_native_return"
NATIVE_RETURN_PATH = "/api/auth/native-return"
NATIVE_RETURN_MAX_AGE = 60
NATIVE_RETURN_REDIRECT_PREFIX = "nodpilot://auth?token="


def native_return_cookie_kwargs(https: bool) -> dict:
    """Short-lived, path-scoped carrier for the native-return token.

    The token must never appear in a request URL (Cloud Run logs every one), so the
    arm POST parks it here and the GET that answers with the `nodpilot://` 302 reads it
    back. Same Secure rule as ``cookie_kwargs``. It is not the session cookie: it lives
    for about a minute and is scoped to the hop path only.
    """
    return {
        "key": NATIVE_RETURN_COOKIE,
        "httponly": True,
        "samesite": "lax",
        "secure": https,
        "max_age": NATIVE_RETURN_MAX_AGE,
        "path": NATIVE_RETURN_PATH,
    }


def read_token(request: Request, cookie: str | None = None, authorization: str | None = None) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    if cookie:
        return cookie
    return (request.cookies.get(COOKIE_NAME) or "").strip()


def user_from_token(token: str) -> User | None:
    if not token:
        return None
    try:
        payload = decode_jwt(token)
    except jwt.PyJWTError:
        return None
    uid = payload.get("sub")
    if not uid:
        return None
    with db_session() as db:
        user = db.get(User, uid)
        if user is None or user.deleted_at is not None:
            return None
        db.expunge(user)
        return user


def is_local_scope(client_host: str, host_header: str) -> bool:
    host = (client_host or "").strip()
    header = (host_header or "").split(":", 1)[0].strip().lower()
    if host not in {"127.0.0.1", "::1", "localhost"}:
        return False
    return not header or header in {"127.0.0.1", "localhost"}


def is_local_request(request: Request) -> bool:
    return is_local_scope(
        request.client.host if request.client else "",
        request.headers.get("host") or "",
    )


def current_user(
    request: Request,
    nod_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
    authorization: str | None = Header(default=None),
) -> User:
    token = read_token(request, nod_session, authorization)
    user = user_from_token(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in")
    return user


def optional_user(
    request: Request,
    nod_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
    authorization: str | None = Header(default=None),
) -> User | None:
    token = read_token(request, nod_session, authorization)
    return user_from_token(token)


def require_admin(
    request: Request,
    x_admin_token: str | None = Header(default=None),
    nod_admin: str | None = Cookie(default=None, alias="nod_admin"),
) -> None:
    from server.settings import ADMIN_TOKEN

    if not ADMIN_TOKEN:
        raise HTTPException(status_code=503, detail="Admin API is disabled (ADMIN_TOKEN is not set)")
    offered = (x_admin_token or nod_admin or request.cookies.get("nod_admin") or "").strip()
    if not offered or not hmac.compare_digest(offered, ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="Admin token required")


def auth_bypass() -> bool:
    return AUTH_DISABLED

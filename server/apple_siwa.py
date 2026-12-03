from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx
import jwt

from server import settings

log = logging.getLogger("nod.apple")

APPLE_AUDIENCE = "https://appleid.apple.com"
_ALLOWED_APPLE_ERRORS = frozenset(
    {
        "invalid_grant",
        "invalid_client",
        "invalid_request",
        "unauthorized_client",
        "unsupported_grant_type",
        "invalid_scope",
    }
)


@dataclass(frozen=True)
class AppleTokenResult:
    refresh_token: str
    id_token_sub: str


def siwa_configured() -> bool:
    return bool(
        (settings.APPLE_SIWA_KEY_ID or "").strip()
        and (settings.APPLE_SIWA_PRIVATE_KEY or "").strip()
        and (settings.APPLE_BUNDLE_ID or "").strip()
        and (settings.APPLE_TEAM_ID or "").strip()
    )


def build_client_secret(now: int | None = None) -> str:
    iat = int(time.time()) if now is None else int(now)
    claims = {
        "iss": (settings.APPLE_TEAM_ID or "").strip(),
        "iat": iat,
        "exp": iat + 300,
        "aud": APPLE_AUDIENCE,
        "sub": (settings.APPLE_BUNDLE_ID or "").strip(),
    }
    headers = {
        "alg": "ES256",
        "kid": (settings.APPLE_SIWA_KEY_ID or "").strip(),
    }
    private_key = (settings.APPLE_SIWA_PRIVATE_KEY or "").replace("\\n", "\n").strip()
    token = jwt.encode(claims, private_key, algorithm="ES256", headers=headers)
    return token if isinstance(token, str) else token.decode("ascii")


def _make_client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(settings.APPLE_HTTP_TIMEOUT_S))


def _ctx(log_ctx: str) -> str:
    cleaned = (log_ctx or "").strip()
    return f" {cleaned}" if cleaned else ""


def _safe_apple_error(resp: httpx.Response) -> str:
    try:
        data = resp.json()
    except Exception:
        return "other"
    if not isinstance(data, dict):
        return "other"
    raw = data.get("error")
    if isinstance(raw, str) and raw in _ALLOWED_APPLE_ERRORS:
        return raw
    return "other"


def _extract_id_token_sub(id_token: object) -> str:
    if not isinstance(id_token, str) or not id_token.strip():
        return ""
    try:
        claims = jwt.decode(id_token, options={"verify_signature": False})
    except Exception:
        return ""
    if not isinstance(claims, dict):
        return ""
    sub = claims.get("sub")
    return str(sub).strip() if sub is not None else ""


def exchange_authorization_code(code: str, *, log_ctx: str = "") -> AppleTokenResult | None:
    raw_code = (code or "").strip()
    if not siwa_configured() or not raw_code:
        return None
    ctx = _ctx(log_ctx)
    try:
        client_secret = build_client_secret()
        form = {
            "client_id": (settings.APPLE_BUNDLE_ID or "").strip(),
            "client_secret": client_secret,
            "code": raw_code,
            "grant_type": "authorization_code",
        }
        with _make_client() as client:
            resp = client.post(settings.APPLE_TOKEN_URL, data=form)
    except Exception as exc:
        log.warning("apple_token_exchange failed%s err=%s", ctx, type(exc).__name__)
        return None

    if resp.status_code != 200:
        log.warning(
            "apple_token_exchange failed%s status=%d error=%s",
            ctx,
            resp.status_code,
            _safe_apple_error(resp),
        )
        return None

    try:
        payload = resp.json()
    except Exception as exc:
        log.warning(
            "apple_token_exchange failed%s status=%d err=%s",
            ctx,
            resp.status_code,
            type(exc).__name__,
        )
        return None

    if not isinstance(payload, dict):
        log.warning("apple_token_exchange failed%s status=%d error=other", ctx, resp.status_code)
        return None

    refresh_token = payload.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token.strip():
        log.warning(
            "apple_token_exchange failed%s status=%d error=%s",
            ctx,
            resp.status_code,
            _safe_apple_error(resp),
        )
        return None

    return AppleTokenResult(
        refresh_token=refresh_token.strip(),
        id_token_sub=_extract_id_token_sub(payload.get("id_token")),
    )


def revoke_refresh_token(token: str, *, log_ctx: str = "") -> str:
    raw_token = (token or "").strip()
    if not siwa_configured() or not raw_token:
        return "not_configured"
    ctx = _ctx(log_ctx)
    try:
        client_secret = build_client_secret()
    except Exception as exc:
        log.warning("apple_revoke failed%s err=%s", ctx, type(exc).__name__)
        return "failed"

    form = {
        "client_id": (settings.APPLE_BUNDLE_ID or "").strip(),
        "client_secret": client_secret,
        "token": raw_token,
        "token_type_hint": "refresh_token",
    }

    try:
        with _make_client() as client:
            for attempt in (1, 2):
                try:
                    resp = client.post(settings.APPLE_REVOKE_URL, data=form)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    log.warning(
                        "apple_revoke failed%s attempt=%d err=%s",
                        ctx,
                        attempt,
                        type(exc).__name__,
                    )
                    if attempt < 2:
                        continue
                    return "failed"
                except Exception as exc:
                    log.warning(
                        "apple_revoke failed%s attempt=%d err=%s",
                        ctx,
                        attempt,
                        type(exc).__name__,
                    )
                    return "failed"

                if resp.status_code == 200:
                    log.info("apple_revoke ok%s", ctx)
                    return "revoked"

                if resp.status_code == 400:
                    err = _safe_apple_error(resp)
                    if err in ("invalid_grant", "invalid_request"):
                        log.info("apple_revoke ok%s status=400 error=%s", ctx, err)
                        return "already_invalid"
                    log.warning("apple_revoke failed%s status=400 error=%s", ctx, err)
                    return "failed"

                if 500 <= resp.status_code < 600:
                    log.warning(
                        "apple_revoke failed%s attempt=%d status=%d error=%s",
                        ctx,
                        attempt,
                        resp.status_code,
                        _safe_apple_error(resp),
                    )
                    if attempt < 2:
                        continue
                    return "failed"

                log.warning(
                    "apple_revoke failed%s status=%d error=%s",
                    ctx,
                    resp.status_code,
                    _safe_apple_error(resp),
                )
                return "failed"
    except Exception as exc:
        log.warning("apple_revoke failed%s err=%s", ctx, type(exc).__name__)
        return "failed"

    return "failed"

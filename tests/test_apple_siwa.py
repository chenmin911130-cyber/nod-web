from contextlib import ExitStack, contextmanager
import logging
import time
from unittest import mock
from urllib.parse import parse_qs

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from server import apple_siwa, settings


def _generate_ec_keypair():
    private_key = ec.generate_private_key(ec.SECP256R1())
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    return pem, private_key.public_key()


def _parse_form(request: httpx.Request) -> dict[str, str]:
    parsed = parse_qs(request.content.decode("utf-8"), keep_blank_values=True)
    assert all(len(v) == 1 for v in parsed.values())
    return {k: v[0] for k, v in parsed.items()}


@contextmanager
def _siwa_env(
    pem: str,
    *,
    key_id: str = "KEYID12345",
    team_id: str = "5DG3M898Z2",
    bundle_id: str = "com.nodpilot.app",
):
    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(settings, "APPLE_SIWA_KEY_ID", key_id))
        stack.enter_context(mock.patch.object(settings, "APPLE_SIWA_PRIVATE_KEY", pem))
        stack.enter_context(mock.patch.object(settings, "APPLE_TEAM_ID", team_id))
        stack.enter_context(mock.patch.object(settings, "APPLE_BUNDLE_ID", bundle_id))
        stack.enter_context(
            mock.patch.object(settings, "APPLE_TOKEN_URL", "https://appleid.apple.com/auth/token")
        )
        stack.enter_context(
            mock.patch.object(settings, "APPLE_REVOKE_URL", "https://appleid.apple.com/auth/revoke")
        )
        yield


def _patch_client(handler):
    return mock.patch(
        "server.apple_siwa._make_client",
        side_effect=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_build_client_secret():
    pem, pub = _generate_ec_keypair()
    fixed_now = int(time.time())
    with _siwa_env(pem, key_id="KID9876543", team_id="TEAM123456", bundle_id="com.nodpilot.app"):
        secret = apple_siwa.build_client_secret(now=fixed_now)
    header = jwt.get_unverified_header(secret)
    assert header["alg"] == "ES256"
    assert header["kid"] == "KID9876543"
    claims = jwt.decode(
        secret,
        pub,
        algorithms=["ES256"],
        audience="https://appleid.apple.com",
    )
    assert claims["iss"] == "TEAM123456"
    assert claims["sub"] == "com.nodpilot.app"
    assert claims["iat"] == fixed_now
    assert claims["exp"] - claims["iat"] == 300


def test_siwa_configured():
    pem, _ = _generate_ec_keypair()
    with _siwa_env(pem, key_id=""):
        assert apple_siwa.siwa_configured() is False
    with _siwa_env("", key_id="KEYID12345"):
        assert apple_siwa.siwa_configured() is False
    with _siwa_env(pem, key_id="KEYID12345"):
        assert apple_siwa.siwa_configured() is True


def test_exchange_posts_expected_form_and_returns_result():
    pem, pub = _generate_ec_keypair()
    recorded: list[tuple[httpx.Request, dict[str, str]]] = []
    fake_id_token = jwt.encode({"sub": "001.x"}, "k", algorithm="HS256")

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append((request, _parse_form(request)))
        return httpx.Response(
            200,
            json={
                "access_token": "acc.1",
                "refresh_token": "r.tok.1",
                "id_token": fake_id_token,
            },
        )

    with _siwa_env(pem), _patch_client(handler):
        res = apple_siwa.exchange_authorization_code("code-abc", log_ctx="user=u1")

    assert res == apple_siwa.AppleTokenResult(refresh_token="r.tok.1", id_token_sub="001.x")
    assert len(recorded) == 1
    req, form = recorded[0]
    assert req.method == "POST"
    assert str(req.url) == "https://appleid.apple.com/auth/token"
    assert set(form.keys()) == {"client_id", "client_secret", "code", "grant_type"}
    assert form["client_id"] == "com.nodpilot.app"
    assert form["code"] == "code-abc"
    assert form["grant_type"] == "authorization_code"
    decoded = jwt.decode(
        form["client_secret"],
        pub,
        algorithms=["ES256"],
        audience="https://appleid.apple.com",
    )
    assert decoded["sub"] == "com.nodpilot.app"


def test_exchange_failures_return_none_single_attempt():
    pem, _ = _generate_ec_keypair()

    cases = [
        ("400_invalid_grant", lambda _req: httpx.Response(400, json={"error": "invalid_grant"})),
        ("500_error", lambda _req: httpx.Response(500, json={"error": "server_error"})),
        ("timeout", lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout", request=req))),
        ("malformed_json", lambda _req: httpx.Response(200, content=b"{not-json")),
        ("missing_refresh_token", lambda _req: httpx.Response(200, json={"access_token": "a"})),
    ]

    for name, responder in cases:
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return responder(request)

        with _siwa_env(pem), _patch_client(handler):
            res = apple_siwa.exchange_authorization_code("code-fail", log_ctx=f"case={name}")
        assert res is None, name
        assert calls == 1, name


def test_exchange_zero_requests_when_unconfigured_or_blank():
    pem, _ = _generate_ec_keypair()
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"refresh_token": "r.1"})

    with _siwa_env(pem, key_id=""), _patch_client(handler):
        assert apple_siwa.exchange_authorization_code("code-1") is None
    with _siwa_env(pem), _patch_client(handler):
        assert apple_siwa.exchange_authorization_code("") is None
        assert apple_siwa.exchange_authorization_code("   ") is None
    assert calls == 0


def test_revoke_posts_expected_form_and_returns_revoked():
    pem, _ = _generate_ec_keypair()
    recorded: list[tuple[httpx.Request, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append((request, _parse_form(request)))
        return httpx.Response(200)

    with _siwa_env(pem), _patch_client(handler):
        outcome = apple_siwa.revoke_refresh_token("r.tok.9", log_ctx="user=u9")

    assert outcome == "revoked"
    assert len(recorded) == 1
    req, form = recorded[0]
    assert req.method == "POST"
    assert str(req.url) == "https://appleid.apple.com/auth/revoke"
    assert set(form.keys()) == {"client_id", "client_secret", "token", "token_type_hint"}
    assert form["client_id"] == "com.nodpilot.app"
    assert form["token"] == "r.tok.9"
    assert form["token_type_hint"] == "refresh_token"
    assert form["client_secret"]


def test_revoke_400_outcomes():
    pem, _ = _generate_ec_keypair()

    calls = 0

    def invalid_grant(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"error": "invalid_grant"})

    with _siwa_env(pem), _patch_client(invalid_grant):
        assert apple_siwa.revoke_refresh_token("r.tok.1") == "already_invalid"
    assert calls == 1

    calls = 0

    def invalid_client(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"error": "invalid_client"})

    with _siwa_env(pem), _patch_client(invalid_client):
        assert apple_siwa.revoke_refresh_token("r.tok.1") == "failed"
    assert calls == 1


def test_revoke_retry_behavior():
    pem, _ = _generate_ec_keypair()

    # 500, 500 -> failed with 2 requests
    calls = 0

    def always_500(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    with _siwa_env(pem), _patch_client(always_500):
        assert apple_siwa.revoke_refresh_token("r.tok.1") == "failed"
    assert calls == 2

    # ReadTimeout twice -> failed with 2 requests
    calls = 0

    def always_timeout(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timeout", request=request)

    with _siwa_env(pem), _patch_client(always_timeout):
        assert apple_siwa.revoke_refresh_token("r.tok.1") == "failed"
    assert calls == 2

    # 500 then 200 -> revoked with 2 requests
    calls = 0

    def flaky(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(500)
        return httpx.Response(200)

    with _siwa_env(pem), _patch_client(flaky):
        assert apple_siwa.revoke_refresh_token("r.tok.1") == "revoked"
    assert calls == 2


def test_revoke_not_configured_or_blank_makes_zero_requests():
    pem, _ = _generate_ec_keypair()
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200)

    with _siwa_env(pem, key_id=""), _patch_client(handler):
        assert apple_siwa.revoke_refresh_token("r.tok.1") == "not_configured"
    with _siwa_env(pem), _patch_client(handler):
        assert apple_siwa.revoke_refresh_token("") == "not_configured"
        assert apple_siwa.revoke_refresh_token("   ") == "not_configured"
    assert calls == 0


def test_no_secrets_in_logs(caplog):
    pem, _ = _generate_ec_keypair()
    code_secret = "CODE-SECRET-123"
    refresh_secret = "REFRESH-SECRET-456"
    seen_client_secrets: list[str] = []
    pem_lines = [
        line.strip()
        for line in pem.splitlines()
        if line.strip() and not line.startswith("-----")
    ]
    pem_body = "".join(pem_lines)
    pem_chunks = [line for line in pem_lines if len(line) >= 16]

    mode = {"step": "ok"}

    def handler(request: httpx.Request) -> httpx.Response:
        form = _parse_form(request)
        if form.get("client_secret"):
            seen_client_secrets.append(form["client_secret"])
        step = mode["step"]
        if step == "ok":
            if str(request.url).endswith("/token"):
                return httpx.Response(200, json={"refresh_token": refresh_secret})
            return httpx.Response(200)
        if step == "400":
            return httpx.Response(
                400,
                json={"error": f"bad-{code_secret}-{refresh_secret}"},
            )
        if step == "500":
            return httpx.Response(500, content=f"{code_secret} {refresh_secret}".encode("utf-8"))
        raise httpx.ReadTimeout(f"timeout {code_secret} {refresh_secret}", request=request)

    with caplog.at_level(logging.DEBUG), _siwa_env(pem), _patch_client(handler):
        for step in ("ok", "400", "500", "timeout"):
            mode["step"] = step
            apple_siwa.exchange_authorization_code(code_secret, log_ctx="user=abc123")
            apple_siwa.revoke_refresh_token(refresh_secret, log_ctx="user=abc123")

    assert seen_client_secrets
    assert caplog.records
    forbidden = [code_secret, refresh_secret, pem, pem_body, *seen_client_secrets, *pem_chunks]
    for record in caplog.records:
        assert record.exc_info is None
        assert record.exc_text is None
        msg = record.getMessage()
        for secret in forbidden:
            assert secret not in msg

from contextlib import ExitStack, contextmanager
import hashlib
import logging
import secrets
import time
from unittest import mock
from urllib.parse import parse_qs

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from starlette.testclient import TestClient

from server import apple_auth, settings
from server.db import User, db_session
from server.secret_box import decrypt_token, encrypt_token
from server.security import issue_jwt, new_id
from server.settings import COOKIE_NAME

_RSA_PRIV = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_RSA_PUB = _RSA_PRIV.public_key()

_EC_PRIV = ec.generate_private_key(ec.SECP256R1())
_EC_PEM = _EC_PRIV.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
).decode("ascii")
_EC_PEM_LINES = [
    line.strip()
    for line in _EC_PEM.splitlines()
    if line.strip() and not line.startswith("-----")
]
_EC_PEM_BODY = "".join(_EC_PEM_LINES)
_EC_PEM_CHUNKS = [line for line in _EC_PEM_LINES if len(line) >= 16]


def _mint_identity_token(
    *,
    sub: str,
    email: str,
    nonce_raw: str,
    aud: str | None = None,
) -> str:
    nonce = hashlib.sha256(nonce_raw.encode("utf-8")).hexdigest()
    payload = {
        "iss": "https://appleid.apple.com",
        "aud": aud if aud is not None else apple_auth.APPLE_BUNDLE_ID,
        "sub": sub,
        "email": email,
        "email_verified": True,
        "nonce": nonce,
        "exp": int(time.time()) + 3600,
    }
    return jwt.encode(payload, _RSA_PRIV, algorithm="RS256", headers={"kid": "test-kid"})


def _parse_form(request: httpx.Request) -> dict[str, str]:
    parsed = parse_qs(request.content.decode("utf-8"), keep_blank_values=True)
    assert all(len(v) == 1 for v in parsed.values())
    return {k: v[0] for k, v in parsed.items()}


@contextmanager
def _siwa_env(
    *,
    configured: bool = True,
    handler=None,
):
    recorded: list[tuple[str, dict[str, str]]] = []

    def _default_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    inner = handler or _default_handler

    def _wrapped_handler(request: httpx.Request) -> httpx.Response:
        recorded.append((str(request.url), _parse_form(request)))
        return inner(request)

    with ExitStack() as stack:
        mock_jwks = stack.enter_context(mock.patch("server.apple_auth._apple_jwks_client"))
        jwks_client = mock.Mock()
        jwks_client.get_signing_key_from_jwt.return_value = mock.Mock(key=_RSA_PUB)
        mock_jwks.return_value = jwks_client

        stack.enter_context(mock.patch("server.r2.delete_prefix"))
        stack.enter_context(
            mock.patch.object(settings, "APPLE_SIWA_KEY_ID", "KEYID12345" if configured else "")
        )
        stack.enter_context(
            mock.patch.object(settings, "APPLE_SIWA_PRIVATE_KEY", _EC_PEM if configured else "")
        )
        stack.enter_context(mock.patch.object(settings, "APPLE_TEAM_ID", "5DG3M898Z2"))
        stack.enter_context(mock.patch.object(settings, "APPLE_BUNDLE_ID", "com.nodpilot.app"))
        stack.enter_context(
            mock.patch.object(settings, "APPLE_TOKEN_URL", "https://appleid.apple.com/auth/token")
        )
        stack.enter_context(
            mock.patch.object(settings, "APPLE_REVOKE_URL", "https://appleid.apple.com/auth/revoke")
        )
        stack.enter_context(
            mock.patch(
                "server.apple_siwa._make_client",
                side_effect=lambda: httpx.Client(transport=httpx.MockTransport(_wrapped_handler)),
            )
        )
        yield recorded


def _post_apple_login(
    client: TestClient,
    *,
    email: str,
    sub: str,
    name: str = "Ada",
    authorization_code: str | None = None,
):
    nonce_raw = secrets.token_hex(8)
    id_token = _mint_identity_token(sub=sub, email=email, nonce_raw=nonce_raw)
    payload = {
        "identity_token": id_token,
        "nonce": nonce_raw,
        "name": name,
    }
    if authorization_code is not None:
        payload["authorization_code"] = authorization_code
    return client.post(
        "/api/auth/apple",
        json=payload,
        headers={"X-Forwarded-For": f"siwa-test-{secrets.token_hex(6)}"},
    )


def test_login_with_code_stores_encrypted_refresh_token():
    from server.app import app

    email = f"siwa.{secrets.token_hex(4)}@example.com"
    sub = f"apple-sub-{secrets.token_hex(6)}"
    plain_refresh = "r.plain-refresh-token-001"
    id_tok = jwt.encode({"sub": sub}, "k", algorithm="HS256")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"refresh_token": plain_refresh, "id_token": id_tok})

    client = TestClient(app)
    with _siwa_env(configured=True, handler=handler) as recorded:
        res = _post_apple_login(client, email=email, sub=sub, authorization_code="auth-code-001")

    assert res.status_code == 200, res.text
    assert res.json().get("token")
    assert len(recorded) == 1
    url, form = recorded[0]
    assert url == "https://appleid.apple.com/auth/token"
    assert form["code"] == "auth-code-001"

    with db_session() as db:
        row = db.query(User).filter(User.email == email).first()
        assert row is not None
        assert row.apple_refresh_token
        assert row.apple_refresh_token.startswith("v1:")
        assert plain_refresh not in row.apple_refresh_token
        assert decrypt_token(row.apple_refresh_token) == plain_refresh


def test_login_succeeds_when_token_exchange_fails():
    from server.app import app

    cases = [
        ("500", lambda _req: httpx.Response(500)),
        ("timeout", lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout", request=req))),
        ("no_refresh_token", lambda _req: httpx.Response(200, json={"access_token": "acc.1"})),
    ]

    for label, handler in cases:
        email = f"siwa.{label}.{secrets.token_hex(4)}@example.com"
        sub = f"apple-fail-{label}-{secrets.token_hex(4)}"
        client = TestClient(app)
        with _siwa_env(configured=True, handler=handler) as recorded:
            res = _post_apple_login(
                client, email=email, sub=sub, authorization_code=f"code-{label}"
            )
        assert res.status_code == 200, (label, res.text)
        assert res.json().get("token"), label
        assert len(recorded) == 1, label
        with db_session() as db:
            row = db.query(User).filter(User.email == email).first()
            assert row is not None
            assert row.apple_refresh_token == "", label


def test_login_without_authorization_code_makes_zero_http_calls():
    from server.app import app

    email = f"siwa.old.{secrets.token_hex(4)}@example.com"
    sub = f"apple-old-{secrets.token_hex(6)}"
    client = TestClient(app)
    with _siwa_env(configured=True) as recorded:
        res = _post_apple_login(client, email=email, sub=sub, authorization_code=None)

    assert res.status_code == 200, res.text
    assert recorded == []
    with db_session() as db:
        row = db.query(User).filter(User.email == email).first()
        assert row is not None
        assert row.apple_refresh_token == ""


def test_login_when_siwa_not_configured_makes_zero_http_calls():
    from server.app import app

    email = f"siwa.off.{secrets.token_hex(4)}@example.com"
    sub = f"apple-off-{secrets.token_hex(6)}"
    client = TestClient(app)
    with _siwa_env(configured=False) as recorded:
        res = _post_apple_login(client, email=email, sub=sub, authorization_code="code-ignored")

    assert res.status_code == 200, res.text
    assert recorded == []
    with db_session() as db:
        row = db.query(User).filter(User.email == email).first()
        assert row is not None
        assert row.apple_refresh_token == ""


def test_login_with_mismatched_id_token_sub_stores_nothing():
    from server.app import app

    email = f"siwa.sub.{secrets.token_hex(4)}@example.com"
    sub = f"apple-real-{secrets.token_hex(6)}"
    wrong_id_tok = jwt.encode({"sub": "apple-other-sub"}, "k", algorithm="HS256")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"refresh_token": "r.wrong-sub", "id_token": wrong_id_tok})

    client = TestClient(app)
    with _siwa_env(configured=True, handler=handler) as recorded:
        res = _post_apple_login(client, email=email, sub=sub, authorization_code="code-mismatch")

    assert res.status_code == 200, res.text
    assert len(recorded) == 1
    with db_session() as db:
        row = db.query(User).filter(User.email == email).first()
        assert row is not None
        assert row.apple_refresh_token == ""


def test_delete_account_revokes_apple_refresh_token():
    from server.app import app

    uid = new_id()
    email = f"{uid}@test.local"
    plain_refresh = "r.revoke-me-123"
    with db_session() as db:
        db.add(
            User(
                id=uid,
                email=email,
                password_hash="",
                apple_sub=f"apple-del-{uid[:8]}",
                apple_refresh_token=encrypt_token(plain_refresh),
            )
        )
    token = issue_jwt(uid, email)
    client = TestClient(app)

    with _siwa_env(configured=True, handler=lambda _req: httpx.Response(200)) as recorded:
        res = client.delete("/api/account", cookies={COOKIE_NAME: token})

    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}
    assert len(recorded) == 1
    url, form = recorded[0]
    assert url == "https://appleid.apple.com/auth/revoke"
    assert form["client_id"] == "com.nodpilot.app"
    assert form["token"] == plain_refresh
    assert form["token_type_hint"] == "refresh_token"
    assert form["client_secret"]

    with db_session() as db:
        row = db.get(User, uid)
        assert row is not None
        assert row.deleted_at is not None
        assert row.apple_refresh_token == ""


def test_delete_account_succeeds_when_revoke_or_decrypt_fails():
    from server.app import app

    http_cases = [
        ("500", lambda _req: httpx.Response(500), 2),
        ("timeout", lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout", request=req)), 2),
        ("400_invalid_client", lambda _req: httpx.Response(400, json={"error": "invalid_client"}), 1),
    ]

    for label, handler, expected_calls in http_cases:
        uid = new_id()
        email = f"{uid}@test.local"
        with db_session() as db:
            db.add(
                User(
                    id=uid,
                    email=email,
                    password_hash="",
                    apple_sub=f"apple-faildel-{uid[:8]}",
                    apple_refresh_token=encrypt_token(f"r.tok-{label}"),
                )
            )
        token = issue_jwt(uid, email)
        client = TestClient(app)
        with _siwa_env(configured=True, handler=handler) as recorded:
            res = client.delete("/api/account", cookies={COOKIE_NAME: token})
        assert res.status_code == 200, (label, res.text)
        assert res.json() == {"ok": True}, label
        assert len(recorded) == expected_calls, label
        with db_session() as db:
            row = db.get(User, uid)
            assert row is not None
            assert row.deleted_at is not None
            assert row.apple_refresh_token == "", label

    # Decrypt failure when AUTH_SECRET was rotated
    uid = new_id()
    email = f"{uid}@test.local"
    with mock.patch.object(settings, "AUTH_SECRET", "old-auth-secret"):
        blob = encrypt_token("r.tok-rotated")
    with db_session() as db:
        db.add(
            User(
                id=uid,
                email=email,
                password_hash="",
                apple_sub=f"apple-rot-{uid[:8]}",
                apple_refresh_token=blob,
            )
        )
    token = issue_jwt(uid, email)
    client = TestClient(app)
    with mock.patch.object(settings, "AUTH_SECRET", "new-auth-secret"), _siwa_env(
        configured=True
    ) as recorded:
        res = client.delete("/api/account", cookies={COOKIE_NAME: token})
    assert res.status_code == 200, res.text
    assert res.json() == {"ok": True}
    assert recorded == []
    with db_session() as db:
        row = db.get(User, uid)
        assert row is not None
        assert row.deleted_at is not None
        assert row.apple_refresh_token == ""


def test_delete_account_non_apple_user_makes_zero_http_calls():
    from server.app import app

    for stored_token in ("", encrypt_token("r.unexpected-token")):
        uid = new_id()
        email = f"{uid}@test.local"
        with db_session() as db:
            db.add(
                User(
                    id=uid,
                    email=email,
                    password_hash="",
                    apple_sub="",
                    apple_refresh_token=stored_token,
                )
            )
        token = issue_jwt(uid, email)
        client = TestClient(app)
        with _siwa_env(configured=True) as recorded:
            res = client.delete("/api/account", cookies={COOKIE_NAME: token})
        assert res.status_code == 200, res.text
        assert recorded == []
        with db_session() as db:
            row = db.get(User, uid)
            assert row is not None
            assert row.deleted_at is not None
            assert row.apple_refresh_token == ""


def test_delete_account_legacy_apple_user_without_token_makes_zero_http_calls():
    from server.app import app

    uid = new_id()
    email = f"{uid}@test.local"
    with db_session() as db:
        db.add(
            User(
                id=uid,
                email=email,
                password_hash="",
                apple_sub=f"apple-legacy-{uid[:8]}",
                apple_refresh_token="",
            )
        )
    token = issue_jwt(uid, email)
    client = TestClient(app)
    with _siwa_env(configured=True) as recorded:
        res = client.delete("/api/account", cookies={COOKIE_NAME: token})

    assert res.status_code == 200, res.text
    assert recorded == []
    with db_session() as db:
        row = db.get(User, uid)
        assert row is not None
        assert row.deleted_at is not None


def test_no_secrets_in_logs_across_login_and_delete(caplog):
    from server.app import app

    code_secret = "API-CODE-SECRET-789"
    refresh_secret = "API-REFRESH-SECRET-012"
    seen_client_secrets: list[str] = []

    sub_ok = f"apple-log-ok-{secrets.token_hex(4)}"
    email_ok = f"log.ok.{secrets.token_hex(4)}@example.com"
    id_tok_ok = jwt.encode({"sub": sub_ok}, "k", algorithm="HS256")

    def ok_handler(request: httpx.Request) -> httpx.Response:
        form = _parse_form(request)
        if form.get("client_secret"):
            seen_client_secrets.append(form["client_secret"])
        if str(request.url).endswith("/token"):
            return httpx.Response(200, json={"refresh_token": refresh_secret, "id_token": id_tok_ok})
        return httpx.Response(200)

    def fail_handler(request: httpx.Request) -> httpx.Response:
        form = _parse_form(request)
        if form.get("client_secret"):
            seen_client_secrets.append(form["client_secret"])
        if str(request.url).endswith("/token"):
            return httpx.Response(400, json={"error": f"bad-{code_secret}"})
        raise httpx.ReadTimeout(f"timeout {refresh_secret}", request=request)

    with caplog.at_level(logging.DEBUG):
        # Success path: login + delete
        client_ok = TestClient(app)
        with _siwa_env(configured=True, handler=ok_handler):
            login_res = _post_apple_login(
                client_ok, email=email_ok, sub=sub_ok, authorization_code=code_secret
            )
            assert login_res.status_code == 200, login_res.text
            del_res = client_ok.delete(
                "/api/account", cookies={COOKIE_NAME: login_res.json()["token"]}
            )
            assert del_res.status_code == 200, del_res.text

        # Failure path: failed exchange at login + failed revoke at delete
        sub_fail = f"apple-log-fail-{secrets.token_hex(4)}"
        email_fail = f"log.fail.{secrets.token_hex(4)}@example.com"
        client_fail = TestClient(app)
        with _siwa_env(configured=True, handler=fail_handler):
            login_fail = _post_apple_login(
                client_fail, email=email_fail, sub=sub_fail, authorization_code=code_secret
            )
            assert login_fail.status_code == 200, login_fail.text
            uid_fail = login_fail.json()["user"]["id"]
            with db_session() as db:
                row = db.get(User, uid_fail)
                assert row is not None
                row.apple_refresh_token = encrypt_token(refresh_secret)
            del_fail = client_fail.delete(
                "/api/account", cookies={COOKIE_NAME: login_fail.json()["token"]}
            )
            assert del_fail.status_code == 200, del_fail.text

    assert seen_client_secrets
    assert caplog.records
    forbidden = [
        code_secret,
        refresh_secret,
        _EC_PEM,
        _EC_PEM_BODY,
        *seen_client_secrets,
        *_EC_PEM_CHUNKS,
    ]
    for record in caplog.records:
        assert record.exc_info is None
        assert record.exc_text is None
        msg = record.getMessage()
        for secret in forbidden:
            assert secret not in msg


def test_login_succeeds_when_encrypt_raises(caplog):
    from server.app import app

    email = f"siwa.enc.{secrets.token_hex(4)}@example.com"
    sub = f"apple-enc-{secrets.token_hex(6)}"
    auth_code = "auth-code-encrypt-err-001"
    plain_refresh = "r.refresh-encrypt-err-001"
    id_tok = jwt.encode({"sub": sub}, "k", algorithm="HS256")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"refresh_token": plain_refresh, "id_token": id_tok})

    client = TestClient(app)
    with caplog.at_level(logging.DEBUG):
        with (
            _siwa_env(configured=True, handler=handler) as recorded,
            mock.patch(
                "server.commerce.encrypt_token", side_effect=RuntimeError("boom-secret")
            ) as mock_encrypt,
        ):
            res = _post_apple_login(client, email=email, sub=sub, authorization_code=auth_code)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body.get("ok") is True
    token = body.get("token")
    assert isinstance(token, str) and token
    assert res.cookies.get(COOKIE_NAME) == token
    assert len(recorded) == 1
    mock_encrypt.assert_called_once_with(plain_refresh)

    with db_session() as db:
        row = db.query(User).filter(User.email == email).first()
        assert row is not None
        assert row.apple_refresh_token == ""

    me_res = client.get("/api/me", cookies={COOKIE_NAME: token}, headers={"Host": "nodpilot.com"})
    assert me_res.status_code == 200, me_res.text
    assert me_res.json()["email"] == email
    assert me_res.json()["id"] == body["user"]["id"]

    assert caplog.records
    for record in caplog.records:
        assert record.exc_info is None
        assert record.exc_text is None
        msg = record.getMessage()
        for secret in ("boom-secret", auth_code, plain_refresh):
            assert secret not in msg


def test_login_succeeds_when_exchange_raises(caplog):
    from server.app import app

    email = f"siwa.exch.{secrets.token_hex(4)}@example.com"
    sub = f"apple-exch-{secrets.token_hex(6)}"
    auth_code = "auth-code-exchange-err-001"
    plain_refresh = "r.refresh-exchange-err-001"
    id_tok = jwt.encode({"sub": sub}, "k", algorithm="HS256")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"refresh_token": plain_refresh, "id_token": id_tok})

    client = TestClient(app)
    with caplog.at_level(logging.DEBUG):
        with (
            _siwa_env(configured=True, handler=handler) as recorded,
            mock.patch(
                "server.commerce.apple_siwa.exchange_authorization_code",
                side_effect=RuntimeError("boom-secret"),
            ) as mock_exchange,
        ):
            res = _post_apple_login(client, email=email, sub=sub, authorization_code=auth_code)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body.get("ok") is True
    token = body.get("token")
    assert isinstance(token, str) and token
    assert res.cookies.get(COOKIE_NAME) == token
    assert recorded == []
    mock_exchange.assert_called_once()

    with db_session() as db:
        row = db.query(User).filter(User.email == email).first()
        assert row is not None
        assert row.apple_refresh_token == ""

    me_res = client.get("/api/me", cookies={COOKIE_NAME: token}, headers={"Host": "nodpilot.com"})
    assert me_res.status_code == 200, me_res.text
    assert me_res.json()["email"] == email
    assert me_res.json()["id"] == body["user"]["id"]

    assert caplog.records
    for record in caplog.records:
        assert record.exc_info is None
        assert record.exc_text is None
        msg = record.getMessage()
        for secret in ("boom-secret", auth_code, plain_refresh):
            assert secret not in msg


def test_login_succeeds_when_db_store_raises(caplog):
    from server import commerce
    from server.app import app

    email = f"siwa.dberr.{secrets.token_hex(4)}@example.com"
    sub = f"apple-dberr-{secrets.token_hex(6)}"
    auth_code = "auth-code-db-err-001"
    plain_refresh = "r.refresh-db-err-001"
    fake_encrypted = "v1:fake-encrypted-db-err"
    id_tok = jwt.encode({"sub": sub}, "k", algorithm="HS256")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"refresh_token": plain_refresh, "id_token": id_tok})

    real_db_session = commerce.db_session
    arm_db_error = False
    db_error_raised = False

    def fake_encrypt(_plain: str) -> str:
        nonlocal arm_db_error
        arm_db_error = True
        return fake_encrypted

    @contextmanager
    def flaky_db_session():
        nonlocal arm_db_error, db_error_raised
        with real_db_session() as db:
            yield db
            if arm_db_error:
                arm_db_error = False
                db_error_raised = True
                raise RuntimeError("boom-secret")

    client = TestClient(app)
    with caplog.at_level(logging.DEBUG):
        with (
            _siwa_env(configured=True, handler=handler) as recorded,
            mock.patch("server.commerce.encrypt_token", side_effect=fake_encrypt) as mock_encrypt,
            mock.patch("server.commerce.db_session", flaky_db_session),
        ):
            res = _post_apple_login(client, email=email, sub=sub, authorization_code=auth_code)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body.get("ok") is True
    token = body.get("token")
    assert isinstance(token, str) and token
    assert res.cookies.get(COOKIE_NAME) == token
    assert len(recorded) == 1
    mock_encrypt.assert_called_once_with(plain_refresh)
    assert db_error_raised is True

    with db_session() as db:
        row = db.query(User).filter(User.email == email).first()
        assert row is not None
        assert row.apple_refresh_token == ""

    me_res = client.get("/api/me", cookies={COOKIE_NAME: token}, headers={"Host": "nodpilot.com"})
    assert me_res.status_code == 200, me_res.text
    assert me_res.json()["email"] == email
    assert me_res.json()["id"] == body["user"]["id"]

    assert caplog.records
    for record in caplog.records:
        assert record.exc_info is None
        assert record.exc_text is None
        msg = record.getMessage()
        for secret in ("boom-secret", auth_code, plain_refresh, fake_encrypted):
            assert secret not in msg

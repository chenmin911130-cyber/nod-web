"""S-02: a deleted account's Apple refresh token is queued and retried, never lost.

Every Apple call is mocked (``server.apple_siwa.exchange_authorization_code`` /
``revoke_refresh_token``) and ``server.apple_siwa._make_client`` raises if anything
tries a real HTTP request, so no test can leave the process.
"""

import hashlib
import io
import logging
import secrets
import time
import unittest
from datetime import timedelta
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from server.db import User, db_session, utcnow
from server.models import AppleRevokePending
from server.secret_box import decrypt_token, encrypt_token
from server.security import issue_jwt, new_id
from server.settings import COOKIE_NAME

RT_SENTINEL = "RT-SENTINEL-" + secrets.token_hex(8)
CODE_SENTINEL = "CODE-SENTINEL-" + secrets.token_hex(8)
KEY_SENTINEL = "PRIVKEY-SENTINEL-" + secrets.token_hex(8)


def _rsa_keys():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


def _mint_token(private_key, *, sub: str, email: str, nonce_raw: str) -> str:
    payload = {
        "iss": "https://appleid.apple.com",
        "aud": "com.nodpilot.app",
        "sub": sub,
        "email": email,
        "email_verified": True,
        "nonce": hashlib.sha256(nonce_raw.encode()).hexdigest(),
        "exp": int(time.time()) + 3600,
    }
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": "test-kid"})


def _pending_rows(user_id: str) -> list[AppleRevokePending]:
    with db_session() as db:
        return (
            db.query(AppleRevokePending)
            .filter(AppleRevokePending.user_id == user_id)
            .all()
        )


def _pending_count(user_id: str | None = None) -> int:
    with db_session() as db:
        q = db.query(AppleRevokePending)
        if user_id is not None:
            q = q.filter(AppleRevokePending.user_id == user_id)
        return q.count()


class _AppleTestCase(unittest.TestCase):
    def setUp(self):
        from server.app import app
        from server import apple_siwa

        self.client = TestClient(app)
        self.private_key, self.public_key = _rsa_keys()

        self._patchers = []
        jwks = mock.patch("server.apple_auth._apple_jwks_client")
        mock_jwks = jwks.start()
        client = mock.Mock()
        client.get_signing_key_from_jwt.return_value = mock.Mock(key=self.public_key)
        mock_jwks.return_value = client
        self._patchers.append(jwks)

        configured = mock.patch.object(apple_siwa, "siwa_configured", return_value=True)
        configured.start()
        self._patchers.append(configured)

        self.exchange = mock.patch.object(apple_siwa, "exchange_authorization_code", return_value=None)
        self.exchange_mock = self.exchange.start()
        self._patchers.append(self.exchange)

        self.revoke = mock.patch.object(apple_siwa, "revoke_refresh_token", return_value="revoked")
        self.revoke_mock = self.revoke.start()
        self._patchers.append(self.revoke)

        r2 = mock.patch("server.r2.delete_prefix")
        r2.start()
        self._patchers.append(r2)

        # Any real HTTP attempt fails the test instead of leaving the process.
        http = mock.patch.object(apple_siwa, "_make_client", side_effect=AssertionError("real HTTP request"))
        self.http_patcher = http
        http.start()
        self._patchers.append(http)

        # The queue is the only shared state these tests touch; start each one empty.
        with db_session() as db:
            db.query(AppleRevokePending).delete()

        from server.apple_auth import _apple_jwks_client

        self.addCleanup(_apple_jwks_client.cache_clear)

    def tearDown(self):
        for patcher in reversed(self._patchers):
            patcher.stop()

    # --- helpers -----------------------------------------------------------
    def _capture_logs(self) -> io.StringIO:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        level = root.level
        root.setLevel(logging.DEBUG)
        root.addHandler(handler)

        def _restore():
            root.removeHandler(handler)
            root.setLevel(level)

        self.addCleanup(_restore)
        return stream

    def _new_user(self, *, sub: str = "apple-sub", plain_token: str | None = None) -> str:
        uid = new_id()
        with db_session() as db:
            db.add(
                User(
                    id=uid,
                    email=f"{uid}@test.local",
                    password_hash="",
                    apple_sub=sub,
                    apple_refresh_token=encrypt_token(plain_token) if plain_token else "",
                )
            )
        return uid

    def _login(self, *, code: str = "", sub: str | None = None, email: str | None = None, nonce_raw: str | None = None):
        sub = sub or f"apple-{secrets.token_hex(6)}"
        email = email or f"apple.{secrets.token_hex(4)}@example.com"
        nonce_raw = nonce_raw or secrets.token_hex(8)
        token = _mint_token(self.private_key, sub=sub, email=email, nonce_raw=nonce_raw)
        payload = {"identity_token": token, "nonce": nonce_raw, "name": ""}
        if code:
            payload["authorization_code"] = code
        return self.client.post("/api/auth/apple", json=payload), email, sub

    def _delete(self, user_id: str):
        token = issue_jwt(user_id, f"{user_id}@test.local")
        return self.client.delete("/api/account", cookies={COOKIE_NAME: token})

    # --- login paths -------------------------------------------------------
    def test_login_without_code_skips_exchange(self):
        res, _email, _sub = self._login()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.exchange_mock.call_count, 0)

    def test_login_stores_encrypted_token(self):
        from server.apple_siwa import AppleTokenResult

        self.exchange_mock.return_value = AppleTokenResult(refresh_token=RT_SENTINEL, id_token_sub="")
        res, _email, sub = self._login(code=CODE_SENTINEL, sub="apple-sub-store")
        self.assertEqual(res.status_code, 200, res.text)
        with db_session() as db:
            row = db.query(User).filter(User.apple_sub == "apple-sub-store").first()
            stored = row.apple_refresh_token
        self.assertTrue(stored)
        self.assertNotEqual(stored, RT_SENTINEL)
        self.assertNotIn(RT_SENTINEL, stored)
        self.assertEqual(decrypt_token(stored), RT_SENTINEL)
        self.assertEqual(_pending_count(), 0)

    def test_login_survives_exchange_error(self):
        self.exchange_mock.side_effect = RuntimeError(RT_SENTINEL)
        res, email, _sub = self._login(code=CODE_SENTINEL)
        self.assertEqual(res.status_code, 200, res.text)
        with db_session() as db:
            row = db.query(User).filter(User.email == email).first()
            self.assertEqual(row.apple_refresh_token, "")

    def test_invalid_identity_token_returns_401_without_exchange(self):
        res = self.client.post(
            "/api/auth/apple",
            json={"identity_token": "not-a-jwt", "nonce": "nope", "authorization_code": CODE_SENTINEL},
        )
        self.assertEqual(res.status_code, 401)
        self.assertEqual(self.exchange_mock.call_count, 0)

    # --- deletion paths ----------------------------------------------------
    def test_delete_linked_account_revokes_once(self):
        uid = self._new_user(plain_token=RT_SENTINEL)
        res = self._delete(uid)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json().get("ok"), True)
        self.assertEqual(self.revoke_mock.call_count, 1)
        self.assertEqual(self.revoke_mock.call_args.args[0], RT_SENTINEL)
        self.assertEqual(_pending_count(uid), 0)
        with db_session() as db:
            self.assertIsNotNone(db.get(User, uid).deleted_at)

    def test_delete_revoke_failure_persists_pending_then_retry_clears_it(self):
        from server import commerce

        self.revoke_mock.return_value = "failed"
        uid = self._new_user(plain_token=RT_SENTINEL)
        res = self._delete(uid)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json().get("ok"))

        # A fresh db_session sees it: the queue is in the database, not in memory.
        rows = _pending_rows(uid)
        self.assertEqual(len(rows), 1)
        self.assertNotIn(RT_SENTINEL, rows[0].token_ct)
        self.assertEqual(decrypt_token(rows[0].token_ct), RT_SENTINEL)
        self.assertGreaterEqual(rows[0].attempts, 1)
        pending_id = rows[0].id
        with db_session() as db:
            self.assertIsNotNone(db.get(User, uid).deleted_at)
            self.assertEqual(db.get(User, uid).apple_refresh_token, "")

        # Retrying (after the backoff) clears it once Apple accepts.
        with db_session() as db:
            db.query(AppleRevokePending).filter(AppleRevokePending.id == pending_id).update(
                {"next_retry_at": utcnow() - timedelta(seconds=1)}
            )
        self.revoke_mock.reset_mock()
        self.revoke_mock.return_value = "revoked"
        counts = commerce.retry_apple_revokes()
        self.assertEqual(counts["revoked"], 1, counts)
        self.assertEqual(self.revoke_mock.call_count, 1)
        self.assertEqual(_pending_count(uid), 0)

    def test_unlinked_and_tokenless_accounts_call_nothing(self):
        unlinked = self._new_user(sub="")
        tokenless = self._new_user(sub="apple-sub-tokenless")
        self.assertEqual(self._delete(unlinked).status_code, 200)
        self.assertEqual(self._delete(tokenless).status_code, 200)
        self.assertEqual(self.revoke_mock.call_count, 0)
        self.assertEqual(self.exchange_mock.call_count, 0)
        self.assertEqual(_pending_count(unlinked), 0)
        self.assertEqual(_pending_count(tokenless), 0)

    def test_crash_after_delete_commit_before_revoke_is_recoverable(self):
        from server import commerce
        from server.meter import delete_user_data

        uid = self._new_user(plain_token=RT_SENTINEL)
        pending_id = delete_user_data(uid)  # committed; the request never revokes
        self.assertTrue(pending_id)
        self.assertEqual(self.revoke_mock.call_count, 0)
        self.assertEqual(_pending_count(uid), 1)

        counts = commerce.retry_apple_revokes()
        self.assertEqual(counts["revoked"], 1, counts)
        self.assertEqual(self.revoke_mock.call_count, 1)
        self.assertEqual(_pending_count(uid), 0)

    def test_transaction_failure_keeps_token_and_creates_no_pending(self):
        from server import meter

        uid = self._new_user(plain_token=RT_SENTINEL)
        with mock.patch("server.meter.hash_placeholder", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                meter.delete_user_data(uid)
        with db_session() as db:
            row = db.get(User, uid)
            self.assertIsNone(row.deleted_at)
            self.assertEqual(decrypt_token(row.apple_refresh_token), RT_SENTINEL)
        self.assertEqual(_pending_count(uid), 0)

    def test_repeated_delete_queues_once(self):
        from server.meter import delete_user_data

        uid = self._new_user(plain_token=RT_SENTINEL)
        first = delete_user_data(uid)
        second = delete_user_data(uid)
        self.assertTrue(first)
        self.assertIsNone(second)
        self.assertEqual(_pending_count(uid), 1)

    def test_claim_is_exclusive_and_lease_expires(self):
        from server import commerce
        from server.meter import delete_user_data

        uid = self._new_user(plain_token=RT_SENTINEL)
        pending_id = delete_user_data(uid)
        now = utcnow()
        self.assertTrue(commerce._claim_apple_revoke(pending_id, now))
        self.assertIsNone(commerce._claim_apple_revoke(pending_id, now))
        self.assertEqual(self.revoke_mock.call_count, 0)

        later = now + timedelta(seconds=commerce.APPLE_REVOKE_LEASE_S + 1)
        counts = commerce.retry_apple_revokes(now=later)
        self.assertEqual(counts["revoked"], 1, counts)
        self.assertEqual(self.revoke_mock.call_count, 1)

    def test_expired_lease_cannot_delete_the_row_a_new_owner_claimed(self):
        from server import commerce
        from server.meter import delete_user_data

        uid = self._new_user(plain_token=RT_SENTINEL)
        pending_id = delete_user_data(uid)
        taken: dict[str, str | None] = {}

        def slow_revoke(_plain, log_ctx=""):
            # While this worker is still inside Apple, its lease runs out and a second
            # worker claims the same row. The late worker must not delete or reschedule
            # that row any more.
            later = utcnow() + timedelta(seconds=commerce.APPLE_REVOKE_LEASE_S + 1)
            taken["lease"] = commerce._claim_apple_revoke(pending_id, later)
            return "revoked"

        self.revoke_mock.side_effect = slow_revoke
        counts = commerce.retry_apple_revokes()
        self.assertTrue(taken.get("lease"))
        self.assertEqual(counts, {"claimed": 0, "revoked": 0, "retried": 0, "abandoned": 0}, counts)
        self.assertEqual(_pending_count(uid), 1)

    def test_decrypt_failure_keeps_ciphertext_and_backs_off(self):
        from server import commerce

        uid = self._new_user()
        with db_session() as db:
            db.add(
                AppleRevokePending(
                    id=new_id(),
                    user_id=uid,
                    idem_key=hashlib.sha256(b"broken").hexdigest(),
                    token_ct="v1:not-a-fernet-token",
                    attempts=0,
                    last_outcome="",
                    created_at=utcnow(),
                    next_retry_at=utcnow(),
                    lease_token="",
                )
            )
        counts = commerce.retry_apple_revokes()
        self.assertEqual(counts["retried"], 1, counts)
        self.assertEqual(self.revoke_mock.call_count, 0)
        rows = _pending_rows(uid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].token_ct, "v1:not-a-fernet-token")
        self.assertEqual(rows[0].attempts, 1)
        # SQLite hands DateTime back without tzinfo; both sides are UTC.
        self.assertGreater(rows[0].next_retry_at, utcnow().replace(tzinfo=None))

        # Still pending, and not retried again before the backoff elapses.
        self.assertEqual(commerce.retry_apple_revokes()["claimed"], 0)
        self.assertEqual(self.revoke_mock.call_count, 0)

    def test_login_after_delete_is_revoked_through_the_queue(self):
        from server import commerce
        from server.apple_siwa import AppleTokenResult
        from server.meter import delete_user_data

        uid = self._new_user()
        delete_user_data(uid)  # account is soft-deleted now
        self.exchange_mock.return_value = AppleTokenResult(refresh_token=RT_SENTINEL, id_token_sub="")
        commerce._store_apple_refresh_token(uid, "apple-sub", CODE_SENTINEL)

        with db_session() as db:
            self.assertEqual(db.get(User, uid).apple_refresh_token, "")
        rows = _pending_rows(uid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(decrypt_token(rows[0].token_ct), RT_SENTINEL)

        counts = commerce.retry_apple_revokes()
        self.assertEqual(counts["revoked"], 1, counts)
        self.assertEqual(self.revoke_mock.call_args.args[0], RT_SENTINEL)
        self.assertEqual(_pending_count(uid), 0)

    def test_active_login_reencrypting_the_same_token_queues_nothing(self):
        from server import commerce
        from server.apple_siwa import AppleTokenResult

        plain = "RT-SAME-" + secrets.token_hex(6)
        uid = self._new_user(plain_token=plain)
        with db_session() as db:
            before = db.get(User, uid).apple_refresh_token
        # Same plaintext, second sign-in: Fernet randomises the IV, so the new
        # ciphertext differs even though the underlying Apple token does not. That
        # alone must never schedule a revoke of the account's live credential.
        self.exchange_mock.return_value = AppleTokenResult(refresh_token=plain, id_token_sub="")
        commerce._store_apple_refresh_token(uid, "apple-sub", CODE_SENTINEL)

        with db_session() as db:
            after = db.get(User, uid).apple_refresh_token
        self.assertNotEqual(after, before)
        self.assertEqual(decrypt_token(after), plain)
        self.assertEqual(_pending_count(uid), 0)
        self.assertEqual(self.revoke_mock.call_count, 0)

    def test_two_tokens_of_one_account_are_revoked_separately(self):
        from server import commerce
        from server.apple_siwa import AppleTokenResult
        from server.meter import delete_user_data

        old_token = "RT-FIRST-" + secrets.token_hex(6)
        uid = self._new_user(plain_token=old_token)
        # The delete queues the token that was on the row ...
        pending_id = delete_user_data(uid)
        self.assertTrue(pending_id)
        # ... and a sign-in that loses the race with that delete queues its own token
        # instead of writing it onto the deleted row, so both get revoked one by one.
        self.exchange_mock.return_value = AppleTokenResult(refresh_token=RT_SENTINEL, id_token_sub="")
        commerce._store_apple_refresh_token(uid, "apple-sub", CODE_SENTINEL)
        self.assertEqual(_pending_count(uid), 2)

        commerce.retry_apple_revokes()
        self.assertEqual(self.revoke_mock.call_count, 2)
        revoked = [call.args[0] for call in self.revoke_mock.call_args_list]
        self.assertEqual(sorted(revoked), sorted([old_token, RT_SENTINEL]))
        self.assertEqual(_pending_count(uid), 0)

    def test_retry_respects_limit(self):
        from server import commerce
        from server.meter import delete_user_data

        for _ in range(3):
            uid = self._new_user(plain_token="RT-" + secrets.token_hex(8))
            delete_user_data(uid)
        self.revoke_mock.reset_mock()
        counts = commerce.retry_apple_revokes(limit=2)
        self.assertEqual(counts["claimed"], 2, counts)
        self.assertEqual(self.revoke_mock.call_count, 2)
        self.assertEqual(_pending_count(), 1)

    def test_retry_limit_is_capped_at_fifty(self):
        from server import commerce

        self.assertEqual(commerce.APPLE_REVOKE_MAX_BATCH, 50)
        for _ in range(51):
            blob = encrypt_token("RT-CAP-" + secrets.token_hex(8))
            with db_session() as db:
                db.add(
                    AppleRevokePending(
                        id=new_id(),
                        user_id="cap-user",
                        idem_key=hashlib.sha256(blob.encode("utf-8")).hexdigest(),
                        token_ct=blob,
                        attempts=0,
                        last_outcome="",
                        created_at=utcnow(),
                        next_retry_at=utcnow(),
                        lease_token="",
                    )
                )
        counts = commerce.retry_apple_revokes(limit=10**6)
        self.assertEqual(counts["claimed"], 50, counts)
        self.assertEqual(self.revoke_mock.call_count, 50)
        self.assertEqual(_pending_count(), 1)

    def test_backoff_is_clamped_before_the_exponent(self):
        from server import commerce

        self.assertEqual(commerce._apple_revoke_backoff_s(0), 60)
        self.assertEqual(commerce._apple_revoke_backoff_s(3), 480)
        self.assertEqual(commerce._apple_revoke_backoff_s(10**6), commerce.APPLE_REVOKE_MAX_BACKOFF_S)

        # A row already carrying an absurd attempt count must still schedule normally.
        uid = self._new_user()
        blob = encrypt_token("RT-BIG-" + secrets.token_hex(6))
        with db_session() as db:
            db.add(
                AppleRevokePending(
                    id=new_id(),
                    user_id=uid,
                    idem_key=hashlib.sha256(blob.encode("utf-8")).hexdigest(),
                    token_ct=blob,
                    attempts=10**9,
                    last_outcome="failed",
                    created_at=utcnow(),
                    next_retry_at=utcnow(),
                    lease_token="",
                )
            )
        self.revoke_mock.return_value = "failed"
        commerce.retry_apple_revokes()
        row = _pending_rows(uid)[0]
        ceiling = utcnow().replace(tzinfo=None) + timedelta(
            seconds=commerce.APPLE_REVOKE_MAX_BACKOFF_S + 5
        )
        self.assertEqual(row.attempts, 10**9 + 1)
        self.assertLessEqual(row.next_retry_at, ceiling)
        self.assertGreater(row.next_retry_at, utcnow().replace(tzinfo=None))

    def test_claim_failure_never_raises_and_keeps_the_row(self):
        from server import commerce
        from server.meter import delete_user_data

        uid = self._new_user(plain_token=RT_SENTINEL)
        pending_id = delete_user_data(uid)
        with mock.patch.object(commerce, "_claim_apple_revoke", side_effect=RuntimeError("db down")):
            self.assertEqual(commerce._revoke_pending_once(pending_id), "skipped")
        self.assertEqual(self.revoke_mock.call_count, 0)
        self.assertEqual(_pending_count(uid), 1)

    def test_delete_still_ok_when_the_retry_attempt_itself_raises(self):
        uid = self._new_user(plain_token=RT_SENTINEL)
        with mock.patch("server.commerce._revoke_pending_once", side_effect=RuntimeError("boom")):
            res = self._delete(uid)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json().get("ok"))
        self.assertEqual(self.revoke_mock.call_count, 0)
        self.assertEqual(_pending_count(uid), 1)  # durable row survives the failure
        with db_session() as db:
            self.assertIsNotNone(db.get(User, uid).deleted_at)

    def test_sweep_survives_a_failing_candidate(self):
        from server import commerce
        from server.meter import delete_user_data

        for _ in range(2):
            delete_user_data(self._new_user(plain_token="RT-" + secrets.token_hex(8)))
        real = commerce._revoke_pending_once
        seen: list[str] = []

        def flaky(pending_id, *, now=None):
            seen.append(pending_id)
            if len(seen) == 1:
                raise RuntimeError("boom")
            return real(pending_id, now=now)

        with mock.patch("server.commerce._revoke_pending_once", side_effect=flaky):
            counts = commerce.retry_apple_revokes()
        self.assertEqual(len(seen), 2)
        self.assertEqual(counts["revoked"], 1, counts)
        self.assertEqual(_pending_count(), 1)

    def test_sweep_returns_empty_counts_when_the_queue_is_unreadable(self):
        from server import commerce

        with mock.patch("server.commerce.db_session", side_effect=RuntimeError("db down")):
            counts = commerce.retry_apple_revokes()
        self.assertEqual(counts, {"claimed": 0, "revoked": 0, "retried": 0, "abandoned": 0})

    # --- log hygiene -------------------------------------------------------
    def test_logs_never_contain_code_token_or_key(self):
        from server import apple_siwa, commerce, settings

        stream = self._capture_logs()

        # 1. failing exchange
        self.exchange_mock.side_effect = RuntimeError(RT_SENTINEL)
        self._login(code=CODE_SENTINEL)
        self.exchange_mock.side_effect = None
        self.exchange_mock.return_value = None

        # 2. revoke failure during deletion, then a retry
        self.revoke_mock.return_value = "failed"
        uid = self._new_user(plain_token=RT_SENTINEL)
        self._delete(uid)
        with db_session() as db:
            db.query(AppleRevokePending).filter(AppleRevokePending.user_id == uid).update(
                {"next_retry_at": utcnow() - timedelta(seconds=1)}
            )
        commerce.retry_apple_revokes()

        # 3. real revoke path with an unusable key: build_client_secret fails
        self.http_patcher.stop()
        self._patchers.remove(self.http_patcher)
        with mock.patch.object(settings, "APPLE_SIWA_KEY_ID", "KEYID"), mock.patch.object(
            settings, "APPLE_SIWA_PRIVATE_KEY", KEY_SENTINEL
        ), mock.patch.object(settings, "APPLE_TEAM_ID", "TEAM"):
            self.revoke.stop()
            self._patchers.remove(self.revoke)
            self.assertEqual(apple_siwa.revoke_refresh_token(RT_SENTINEL, log_ctx="user=u1"), "failed")

        text = stream.getvalue()
        self.assertNotIn(RT_SENTINEL, text)
        self.assertNotIn(CODE_SENTINEL, text)
        self.assertNotIn(KEY_SENTINEL, text)
        self.assertIn("user=", text)

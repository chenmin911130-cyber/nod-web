"""Native return over HTTPS: the app callback is a 302, the token never enters a URL.

The flow under test (see ``web/src/nativeReturn.ts``):

1. ``POST /api/auth/native-return`` with the existing session (arm) sets a
   60-second, path-scoped, httpOnly cookie holding the NodPilot JWT.
2. ``GET /api/auth/native-return`` (no query string) reads that cookie and answers
   ``302 Location: nodpilot://auth?token=…``, then clears the cookie.

Neither request URL may contain the token: Cloud Run logs every request line.
"""

import logging
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from urllib.parse import quote

import jwt
from starlette.testclient import TestClient

from server.db import User, db_session
from server.security import (
    NATIVE_RETURN_COOKIE,
    NATIVE_RETURN_MAX_AGE,
    NATIVE_RETURN_PATH,
    issue_jwt,
    new_id,
)
from server.settings import AUTH_SECRET, COOKIE_NAME

CUSTOM_SCHEME_PREFIX = "nodpilot://auth?token="


def _set_cookie_lines(res) -> list[str]:
    return [value for key, value in res.headers.multi_items() if key.lower() == "set-cookie"]


def _cookie_line(lines: list[str], name: str) -> str:
    for line in lines:
        if line.startswith(f"{name}="):
            return line
    raise AssertionError(f"no Set-Cookie for {name} in {lines}")


def _cookie_value(line: str) -> str:
    return line.split(";", 1)[0].split("=", 1)[1]


def _cleared_cookie_value(line: str) -> str:
    """Value of a cleared cookie as empty.

    Starlette's ``delete_cookie`` emits ``nod_native_return=""``: the value is a quoted
    empty string, which is still a cleared cookie (same as ``Max-Age=0``). Strip the
    quotes so ``''`` and ``'""'`` both read as empty; a real JWT never quotes.
    """
    return _cookie_value(line).strip('"')


def _seed_user() -> tuple[str, str, str]:
    uid = new_id()
    email = f"{uid}@test.local"
    with db_session() as db:
        db.add(User(id=uid, email=email, password_hash=""))
    return uid, email, issue_jwt(uid, email)


class NativeReturnCookieTests(unittest.TestCase):
    """Acceptance 5, 6 and 7: cookie attributes, the 302 hop, and the 4xx paths."""

    def setUp(self):
        from server.app import app

        # https base URL: Secure cookies are only stored/sent by the client jar over https,
        # which is also the real deployment scheme (X-Forwarded-Proto: https on Cloud Run).
        self.client = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
        self._allow = mock.patch("server.ratelimit.allow", return_value=True)
        self._allow.start()
        self.uid, self.email, self.token = _seed_user()

    def tearDown(self):
        self._allow.stop()

    def _arm(self, *, forwarded_proto: str = "https", client=None):
        headers = {"X-Forwarded-Proto": forwarded_proto} if forwarded_proto else {}
        target = client or self.client
        return target.post(NATIVE_RETURN_PATH, cookies={COOKIE_NAME: self.token}, headers=headers)

    # --- Acceptance 5 ---------------------------------------------------------
    def test_arm_sets_short_lived_path_scoped_cookie(self):
        res = self._arm()
        self.assertEqual(res.status_code, 200, res.text)

        line = _cookie_line(_set_cookie_lines(res), NATIVE_RETURN_COOKIE)
        low = line.lower()
        self.assertIn("httponly", low)
        self.assertIn("secure", low)
        self.assertIn("samesite=lax", low)
        self.assertIn(f"path={NATIVE_RETURN_PATH}", low)
        self.assertIn(f"max-age={NATIVE_RETURN_MAX_AGE}", low)
        self.assertEqual(NATIVE_RETURN_MAX_AGE, 60)
        self.assertEqual(_cookie_value(line), self.token)

        # The arm request itself carries no token and no query string.
        self.assertEqual(res.request.url.query, b"")
        self.assertNotIn(self.token, str(res.request.url))
        self.assertNotIn("token=", str(res.request.url))

    def test_arm_cookie_is_secure_only_over_https(self):
        from server.app import app

        plain = TestClient(app, base_url="http://testserver", raise_server_exceptions=False)
        line = _cookie_line(_set_cookie_lines(self._arm(forwarded_proto="", client=plain)), NATIVE_RETURN_COOKIE)
        self.assertNotIn("secure", line.lower())
        self.assertIn("httponly", line.lower())
        self.assertIn("samesite=lax", line.lower())

    # --- Acceptance 6 ---------------------------------------------------------
    def test_hop_redirects_to_custom_scheme_and_clears_cookie(self):
        arm = self._arm()
        self.assertEqual(arm.status_code, 200, arm.text)
        armed = _cookie_value(_cookie_line(_set_cookie_lines(arm), NATIVE_RETURN_COOKIE))
        self.assertEqual(armed, self.token)

        # The GET carries the armed cookie, never a query parameter.
        hop = self.client.get(
            NATIVE_RETURN_PATH,
            cookies={NATIVE_RETURN_COOKIE: armed},
            headers={"X-Forwarded-Proto": "https"},
            follow_redirects=False,
        )
        self.assertEqual(hop.status_code, 302, hop.text)
        self.assertEqual(hop.headers["location"], f"{CUSTOM_SCHEME_PREFIX}{quote(self.token, safe='')}")
        self.assertIn("no-store", (hop.headers.get("cache-control") or "").lower())

        # The hop request URL is token-free and query-free.
        self.assertEqual(hop.request.url.query, b"")
        self.assertNotIn(self.token, str(hop.request.url))
        self.assertNotIn("token=", str(hop.request.url))

        cleared = _cookie_line(_set_cookie_lines(hop), NATIVE_RETURN_COOKIE)
        low = cleared.lower()
        self.assertEqual(_cleared_cookie_value(cleared), "")
        # Cleared, not merely overwritten: the JWT must not survive in the hop's cookie.
        self.assertNotEqual(_cleared_cookie_value(cleared), self.token)
        self.assertNotIn(self.token, cleared)
        self.assertIn(f"path={NATIVE_RETURN_PATH}", low)
        self.assertIn("max-age=0", low)

        # Single use: the cleared cookie is gone, so a replayed hop has no token.
        replay = self.client.get(NATIVE_RETURN_PATH, follow_redirects=False)
        self.assertEqual(replay.status_code, 401, replay.text)
        self.assertNotIn("location", {key.lower() for key in replay.headers})

    # --- Acceptance 7 ---------------------------------------------------------
    def test_hop_without_cookie_is_4xx_and_has_no_custom_scheme(self):
        hop = self.client.get(NATIVE_RETURN_PATH, follow_redirects=False)
        self.assertEqual(hop.status_code, 401, hop.text)
        self.assertNotIn("location", {key.lower() for key in hop.headers})

    def test_hop_with_expired_token_is_4xx_and_has_no_custom_scheme(self):
        now = datetime.now(timezone.utc)
        expired = jwt.encode(
            {
                "sub": self.uid,
                "email": self.email,
                "iat": int((now - timedelta(minutes=5)).timestamp()),
                "exp": int((now - timedelta(minutes=1)).timestamp()),
            },
            AUTH_SECRET,
            algorithm="HS256",
        )
        hop = self.client.get(NATIVE_RETURN_PATH, cookies={NATIVE_RETURN_COOKIE: expired}, follow_redirects=False)
        self.assertEqual(hop.status_code, 401, hop.text)
        self.assertNotIn("location", {key.lower() for key in hop.headers})

    def test_arm_requires_a_session(self):
        res = self.client.post(NATIVE_RETURN_PATH)
        self.assertEqual(res.status_code, 401, res.text)
        self.assertEqual(_set_cookie_lines(res), [])

    def test_arm_rejects_a_token_for_a_deleted_user(self):
        with db_session() as db:
            db.get(User, self.uid).deleted_at = datetime.now(timezone.utc)
        res = self._arm()
        self.assertEqual(res.status_code, 401, res.text)
        self.assertEqual(_set_cookie_lines(res), [])


class _RecordingApp:
    """ASGI double that records the request line of every hop, like an access log."""

    def __init__(self, app):
        self.app = app
        self.request_lines: list[str] = []

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            server = scope.get("server") or ("", 0)
            target = (scope.get("raw_path") or scope.get("path", "").encode()).decode("latin-1")
            query = (scope.get("query_string") or b"").decode("latin-1")
            self.request_lines.append(f"{scope.get('method')} {server[0]}{target}{'?' + query if query else ''}")
        await self.app(scope, receive, send)


class _CapturingHandler(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:  # pragma: no cover - never let logging break the suite
            self.lines.append("<unformattable>")


class NativeReturnLoggingTests(unittest.TestCase):
    """Acceptance 8: the JWT never reaches a request URL or an info-level log line."""

    def test_token_is_absent_from_recorded_request_lines_and_logs(self):
        from server.app import app

        recorder = _RecordingApp(app)
        handler = _CapturingHandler()
        root = logging.getLogger()
        previous_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self._allow = mock.patch("server.ratelimit.allow", return_value=True)
        self._allow.start()
        try:
            client = TestClient(recorder, base_url="https://testserver", raise_server_exceptions=False)
            token = _seed_user()[2]
            arm = client.post(
                NATIVE_RETURN_PATH,
                cookies={COOKIE_NAME: token},
                headers={"X-Forwarded-Proto": "https"},
            )
            armed = _cookie_value(_cookie_line(_set_cookie_lines(arm), NATIVE_RETURN_COOKIE))
            hop = client.get(
                NATIVE_RETURN_PATH,
                cookies={NATIVE_RETURN_COOKIE: armed},
                headers={"X-Forwarded-Proto": "https"},
                follow_redirects=False,
            )
        finally:
            self._allow.stop()
            root.removeHandler(handler)
            root.setLevel(previous_level)

        self.assertEqual(arm.status_code, 200, arm.text)
        self.assertEqual(hop.status_code, 302, hop.text)

        # The custom-scheme Location is the one place the token may live.
        self.assertIn(token, hop.headers["location"])

        # Both hops really were recorded, so the absence checks below are not vacuous.
        self.assertEqual(len(recorder.request_lines), 2, recorder.request_lines)
        self.assertTrue(
            all(NATIVE_RETURN_PATH in line for line in recorder.request_lines),
            recorder.request_lines,
        )

        recorded = "\n".join(recorder.request_lines + handler.lines)
        self.assertNotIn(token, recorded)
        self.assertNotIn("token=", recorded)
        # The token must not leak through the cookie name either (cookie is header-only).
        self.assertNotIn(NATIVE_RETURN_COOKIE + "=" + token, recorded)


if __name__ == "__main__":
    unittest.main()

"""Consent endpoints: POST /api/me/consent grants, DELETE revokes.

Apple Guidelines 5.1.1(i) / 5.1.2(i) require that a user who once allowed AI
processing can withdraw that permission; the in-app switch calls DELETE so the
server row stops carrying `recording_consent_at` as well.
"""

import unittest

from starlette.testclient import TestClient

from server.settings import COOKIE_NAME


class ConsentApiTests(unittest.TestCase):
    def test_post_then_delete_consent_clears_recording_consent_at(self):
        from server.app import app
        from server.db import User, db_session
        from server.security import issue_jwt, new_id

        uid = new_id()
        email = f"{uid}@test.local"
        with db_session() as db:
            db.add(User(id=uid, email=email, password_hash=""))
        token = issue_jwt(uid, email)
        client = TestClient(app)

        granted = client.post(
            "/api/me/consent", json={"consent": True}, cookies={COOKIE_NAME: token}
        )
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertEqual(granted.json(), {"ok": True, "consent": True})
        with db_session() as db:
            self.assertIsNotNone(db.get(User, uid).recording_consent_at)

        revoked = client.delete("/api/me/consent", cookies={COOKIE_NAME: token})
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual(revoked.json(), {"ok": True, "consent": False})
        with db_session() as db:
            self.assertIsNone(db.get(User, uid).recording_consent_at)

    def test_delete_consent_requires_authentication(self):
        from server.app import app

        client = TestClient(app)
        self.assertEqual(client.delete("/api/me/consent").status_code, 401)


if __name__ == "__main__":
    unittest.main()

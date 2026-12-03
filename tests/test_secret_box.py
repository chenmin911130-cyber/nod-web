from unittest import mock

from server import settings
from server.secret_box import decrypt_token, encrypt_token


def test_round_trip():
    blob = encrypt_token("r.abc")
    assert blob.startswith("v1:")
    assert decrypt_token(blob) == "r.abc"


def test_empty_values():
    assert encrypt_token("") == ""
    assert decrypt_token("") is None
    assert decrypt_token("v1:") is None


def test_ciphertext_hides_plaintext():
    plain = "r.abc-very-secret-refresh-token"
    blob = encrypt_token(plain)
    assert blob != plain
    assert plain not in blob
    assert "r.abc" not in blob


def test_tampered_ciphertext_returns_none():
    blob = encrypt_token("r.abc")
    body = blob[3:]
    flipped = "A" if body[20] != "A" else "B"
    tampered = "v1:" + body[:20] + flipped + body[21:]
    assert tampered != blob
    assert decrypt_token(tampered) is None
    assert decrypt_token("v1:garbage") is None


def test_different_auth_secret_returns_none():
    with mock.patch.object(settings, "AUTH_SECRET", "secret-one"):
        blob = encrypt_token("r.abc")
    with mock.patch.object(settings, "AUTH_SECRET", "secret-two"):
        assert decrypt_token(blob) is None


def test_missing_or_wrong_prefix_returns_none():
    blob = encrypt_token("r.abc")
    assert decrypt_token("plain") is None
    assert decrypt_token(blob[3:]) is None
    assert decrypt_token("v2:" + blob[3:]) is None

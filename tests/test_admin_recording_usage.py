"""Admin recording-usage report (P2-QUOTA-SERVER part 2).

The daily free minutes are charged per native recording, so the operator view has to
read those charges: how many recordings, how many minutes, how many accounts and how
many of them used the whole day. Content-free by construction — only (user_id, day,
seconds) is aggregated.
"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from server.db import GlobalDay, RecordingCharge, User, db_session

TOKEN = "test-admin-token"


@pytest.fixture
def client():
    from server import ratelimit
    from server.app import app

    ratelimit._hits.clear()
    with mock.patch("server.settings.ADMIN_TOKEN", TOKEN):
        yield TestClient(app)


def _uid() -> str:
    return f"u{uuid.uuid4().hex[:12]}"


def _add_user(user_id: str, email: str) -> None:
    with db_session() as db:
        db.add(User(id=user_id, email=email, plan="free", subscription_status="trialing"))


def _add_charge(user_id: str, record_id: str, seconds: float, day: str) -> None:
    with db_session() as db:
        db.add(RecordingCharge(user_id=user_id, record_id=record_id, day=day, seconds=seconds))


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def test_admin_limits_come_from_server_even_when_disabled(client, monkeypatch):
    from server import meter

    monkeypatch.setattr(meter, "DAILY_STT_SECONDS", 4500)
    monkeypatch.setattr(meter, "QUOTA_DISABLED", True)
    monkeypatch.setitem(meter.PLANS["pro"], "stt_seconds", 9000)
    overview = client.get("/api/admin/overview", headers={"X-Admin-Token": TOKEN}).json()
    assert overview["daily_stt_seconds"] == 4500
    assert overview["plan_stt_seconds"] == {k: p["stt_seconds"] for k, p in meter.PLANS.items()}


def test_admin_detail_and_quota_return_only_saved_session_metadata(client):
    from server import meter
    from server.db import UsageSession

    uid, sid, expired = _uid(), _uid(), _uid()
    _add_user(uid, f"{uid}@test.local")
    with db_session() as db:
        db.add(UsageSession(id=sid, user_id=uid, kept=True, stt_seconds=42))
        db.add(UsageSession(id=_uid(), user_id=uid, kept=False))
        db.add(UsageSession(id=_uid(), user_id=uid, kept=True, discarded_at=datetime.now(timezone.utc)))
        db.add(UsageSession(id=expired, user_id=uid, kept=True,
                            started_at=meter.history_retention_cutoff() - timedelta(days=1)))
    meter.save_history(uid, sid, "transcript", "private transcript")
    headers = {"X-Admin-Token": TOKEN}
    url = f"/api/admin/users/{uid}"
    assert client.get(url).status_code == 401
    with mock.patch("server.r2.delete_prefix") as delete:
        for response in (client.get(url, headers=headers),
                         client.patch(url + "/quota", headers=headers, json={"minutes": 0})):
            assert response.status_code == 200
            assert "private transcript" not in response.text
            row, = response.json()["user"]["history"]
            assert set(row) == {"id", "mode", "started_at", "stt_seconds", "cost_usd"}
            assert row["id"] == sid and row["stt_seconds"] == 42
        delete.assert_not_called()
        assert response.json()["user"]["stt_limit_seconds"] == 0
        app_row, = meter.list_history(uid)
        assert app_row["items"][0]["text"] == "private transcript"
        assert "private transcript" in app_row["copy_text"]


def test_requires_admin_token(client):
    day = _today()
    assert client.get("/api/admin/recording-usage").status_code == 401
    assert client.get(f"/api/admin/recording-usage?day={day}").status_code == 401
    ok = client.get("/api/admin/recording-usage", headers={"X-Admin-Token": TOKEN})
    assert ok.status_code == 200
    assert ok.json()["ok"] is True


def test_days_are_clamped_and_newest_first(client):
    one = client.get("/api/admin/recording-usage?days=1", headers={"X-Admin-Token": TOKEN}).json()
    assert len(one["days"]) == 1
    many = client.get("/api/admin/recording-usage?days=1000", headers={"X-Admin-Token": TOKEN}).json()
    assert len(many["days"]) == 90
    days = [row["day"] for row in many["days"]]
    assert days == sorted(days, reverse=True)


def test_day_view_lists_accounts_by_seconds(client, monkeypatch):
    monkeypatch.setattr("server.meter.DAILY_STT_SECONDS", 600)
    monkeypatch.setattr("server.meter.QUOTA_DISABLED", False)
    uid_a, uid_b = _uid(), _uid()
    email_a = f"{uid_a}@test.local"
    _add_user(uid_a, email_a)
    _add_user(uid_b, f"{uid_b}@test.local")
    _add_charge(uid_a, "ra-1", 300, "2026-01-02")
    _add_charge(uid_a, "ra-2", 300, "2026-01-02")
    _add_charge(uid_b, "rb-1", 60, "2026-01-02")

    body = client.get(
        "/api/admin/recording-usage?day=2026-01-02", headers={"X-Admin-Token": TOKEN}
    ).json()
    assert body["ok"] is True
    assert body["day"] == "2026-01-02"
    rows = body["users"]
    assert [row["user_id"] for row in rows] == [uid_a, uid_b], "sorted by seconds, descending"
    top = rows[0]
    assert top["email"] == email_a
    assert top["recordings"] == 2
    assert top["seconds"] == 600
    assert top["limit_seconds"] == 600.0
    assert top["at_limit"] is True
    assert rows[1]["recordings"] == 1
    assert rows[1]["seconds"] == 60
    assert rows[1]["at_limit"] is False


def test_day_aggregate_counts_users_and_those_at_the_limit(client, monkeypatch):
    monkeypatch.setattr("server.meter.DAILY_STT_SECONDS", 600)
    monkeypatch.setattr("server.meter.QUOTA_DISABLED", False)
    day = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d")
    uid_a, uid_b, uid_c = _uid(), _uid(), _uid()
    for uid in (uid_a, uid_b, uid_c):
        _add_user(uid, f"{uid}@test.local")
    _add_charge(uid_a, "a1", 600, day)  # at the limit
    _add_charge(uid_b, "b1", 120, day)
    _add_charge(uid_b, "b2", 60, day)
    _add_charge(uid_c, "c1", 30, day)

    body = client.get(
        "/api/admin/recording-usage?days=90", headers={"X-Admin-Token": TOKEN}
    ).json()
    row = next(d for d in body["days"] if d["day"] == day)
    assert row == {"day": day, "recordings": 4, "seconds": 810.0, "users": 3, "users_at_limit": 1}


def test_invalid_day_is_a_400(client):
    res = client.get("/api/admin/recording-usage?day=2026-13-40", headers={"X-Admin-Token": TOKEN})
    assert res.status_code == 400
    res = client.get("/api/admin/recording-usage?day=yesterday", headers={"X-Admin-Token": TOKEN})
    assert res.status_code == 400


def test_charge_recording_adds_to_the_global_day(meter_db, monkeypatch):
    from server.meter import admin_overview, charge_recording

    monkeypatch.setattr("server.meter.DAILY_STT_SECONDS", 5400)
    monkeypatch.setattr("server.meter.QUOTA_DISABLED", False)
    uid = _uid()
    with meter_db[1]() as db:
        db.add(User(id=uid, email=f"{uid}@test.local", plan="free", subscription_status="trialing"))
    with mock.patch("server.meter.db_session", meter_db[1]):
        ok, snap = charge_recording(uid, "rec-1", 600, "Etc/UTC")
        assert ok
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        overview = admin_overview()
    with meter_db[1]() as db:
        glob = db.get(GlobalDay, today)
    assert glob is not None
    assert glob.stt_seconds >= 600
    assert overview["stt_seconds_today"] >= 600
    assert snap["daily_stt_seconds"] == 600
    # The 14-day trend carries it too, not just the "today" figure.
    assert any(d["day"] == today and d["stt_seconds"] >= 600 for d in overview["days"])

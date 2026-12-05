"""Daily free minutes for native (on-device transcribed) recordings.

The iOS app transcribes on the device, so no server listen time is metered. The
recording is charged once, when its report is asked for (`charge_recording`).
"""

from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

import pytest

from server.db import RecordingCharge, UsageDay, User


@pytest.fixture
def meter_env(meter_db):
    engine, session = meter_db
    with mock.patch("server.meter.db_session", session):
        yield session


def _user(session, user_id="u1"):
    with session() as db:
        db.add(User(id=user_id, email=f"{user_id}@test.local", plan="free", subscription_status="trialing"))
    return user_id


def _limit(monkeypatch, seconds):
    monkeypatch.setattr("server.meter.DAILY_STT_SECONDS", seconds)
    monkeypatch.setattr("server.meter.QUOTA_DISABLED", False)


def test_default_daily_limit_is_ninety_minutes(monkeypatch):
    import importlib

    import server.settings as settings

    monkeypatch.delenv("DAILY_STT_SECONDS", raising=False)
    try:
        assert importlib.reload(settings).DAILY_STT_SECONDS == 90 * 60
    finally:
        importlib.reload(settings)


def test_charge_counts_recording_and_snapshot_shows_remaining(meter_env, monkeypatch):
    from server.meter import charge_recording, usage_snapshot

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    ok, snap = charge_recording(uid, "rec-1", 600, "UTC")
    assert ok
    assert snap["daily_stt_seconds"] == 600
    assert snap["daily_stt_limit"] == 5400
    assert usage_snapshot(uid, "UTC")["daily_stt_seconds"] == 600


def test_same_recording_is_charged_once(meter_env, monkeypatch):
    from server.meter import charge_recording

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    charge_recording(uid, "rec-1", 600, "UTC")
    ok, snap = charge_recording(uid, "rec-1", 600, "UTC")
    assert ok
    assert snap["daily_stt_seconds"] == 600
    with meter_env() as db:
        assert db.query(RecordingCharge).count() == 1


def test_recording_crossing_the_limit_is_capped_then_next_is_refused(meter_env, monkeypatch):
    from server.meter import charge_recording

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    assert charge_recording(uid, "rec-1", 5000, "UTC")[0]
    ok, snap = charge_recording(uid, "rec-2", 1000, "UTC")
    assert ok, "the report for the recording that crosses the limit is still written"
    assert snap["daily_stt_seconds"] == 5400
    ok, snap = charge_recording(uid, "rec-3", 60, "UTC")
    assert not ok
    assert snap["reason"] == "daily_stt"
    # A retry of an already-charged recording is still allowed after the limit.
    assert charge_recording(uid, "rec-2", 1000, "UTC")[0]


def test_ignore_daily_stt_keeps_other_limits(meter_env, monkeypatch):
    from server.meter import charge_recording, usage_snapshot

    _limit(monkeypatch, 60)
    uid = _user(meter_env)
    charge_recording(uid, "rec-1", 60, "UTC")
    assert usage_snapshot(uid, "UTC")["reason"] == "daily_stt"
    assert usage_snapshot(uid, "UTC", ignore_daily_stt=True)["ok"]


def test_bad_inputs_are_clamped(meter_env, monkeypatch):
    from server.meter import MAX_RECORDING_CHARGE_SECONDS, charge_recording

    _limit(monkeypatch, 10**9)
    uid = _user(meter_env)
    assert charge_recording(uid, "neg", -50, "UTC")[1]["daily_stt_seconds"] == 0
    assert charge_recording(uid, "nan", float("nan"), "UTC")[1]["daily_stt_seconds"] == 0
    assert charge_recording(uid, "str", "abc", "UTC")[1]["daily_stt_seconds"] == 0
    snap = charge_recording(uid, "huge", 10**9, "UTC")[1]
    assert snap["daily_stt_seconds"] == MAX_RECORDING_CHARGE_SECONDS
    # No record id: nothing to key idempotency on, so nothing is charged.
    assert charge_recording(uid, "", 600, "UTC")[1]["daily_stt_seconds"] == MAX_RECORDING_CHARGE_SECONDS


def test_day_follows_client_zone_and_falls_back_to_utc(meter_env, monkeypatch):
    from server.meter import _day, charge_recording

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    zone = "Pacific/Auckland"
    charge_recording(uid, "rec-1", 300, zone)
    with meter_env() as db:
        row = db.query(UsageDay).filter_by(user_id=uid).one()
        assert row.day == datetime.now(ZoneInfo(zone)).strftime("%Y-%m-%d")
    assert _day("Not/AZone") == _day(None) == _day("")


def test_account_deletion_removes_recording_charges(meter_env, monkeypatch):
    from server.meter import charge_recording, delete_user_data

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    charge_recording(uid, "rec-1", 300, "UTC")
    delete_user_data(uid)
    with meter_env() as db:
        assert db.query(RecordingCharge).filter_by(user_id=uid).count() == 0


def _ask_session(events):
    from server.app import Session

    sess = Session.__new__(Session)
    sess.emit = events.append
    sess.user_id = "u1"
    sess._closed = False
    sess._workspace = "meeting"
    sess._pending_asks = []
    sess._ensure_consent = lambda: True
    sess._claim_busy = lambda: None  # stop right after the gate: the ask is queued
    sess.pipeline = mock.Mock()
    return sess


def test_notes_ask_with_usage_charges_and_passes_gate(meter_env, monkeypatch):
    _limit(monkeypatch, 5400)
    _user(meter_env)
    events: list[dict] = []
    sess = _ask_session(events)
    gate = mock.Mock(return_value=True)
    sess._ensure_usage = gate
    usage = {"record_id": "rec-1", "duration_s": 600, "tz": "Pacific/Auckland"}
    sess.ask("[NOD_NOTES:meeting:zh]\nhi", None, "notes", think=False, usage=usage)
    gate.assert_called_once_with(True)
    assert sess._client_tz == "Pacific/Auckland"
    quota = [e for e in events if e["type"] == "quota"]
    assert quota and quota[-1]["daily_stt_seconds"] == 600
    assert len(sess._pending_asks) == 1


def test_notes_ask_refused_when_daily_minutes_used_up(meter_env, monkeypatch):
    from server.meter import charge_recording

    _limit(monkeypatch, 600)
    _user(meter_env)
    charge_recording("u1", "rec-0", 600, "UTC")
    events: list[dict] = []
    sess = _ask_session(events)
    gate = mock.Mock(return_value=True)
    sess._ensure_usage = gate
    sess.ask("[NOD_NOTES:meeting:zh]\nhi", None, "notes", think=False,
             usage={"record_id": "rec-1", "duration_s": 60, "tz": "UTC"})
    gate.assert_not_called()
    assert any(e["type"] == "quota_exceeded" and e["reason"] == "daily_stt" for e in events)
    assert sess._pending_asks == []


def test_ask_without_usage_keeps_old_gate(meter_env, monkeypatch):
    _limit(monkeypatch, 5400)
    _user(meter_env)
    events: list[dict] = []
    sess = _ask_session(events)
    gate = mock.Mock(return_value=True)
    sess._ensure_usage = gate
    sess.ask("[NOD_NOTES:meeting:zh]\nhi", None, "notes", think=False)
    gate.assert_called_once_with(False)


def _record(native: bool):
    from server.app import Pipeline

    pipe = Pipeline.__new__(Pipeline)
    pipe.emit = lambda e: None
    pipe.user_id = "u1"
    pipe.usage_session_id = "s1"
    pipe._strip_nod_tag = lambda t: t
    if native:
        pipe._no_server_history = True
    with (
        mock.patch("server.meter.consume_llm", return_value=(True, {"ok": True})) as llm,
        mock.patch("server.meter.save_history") as saved,
    ):
        pipe._record_usage("[NOD_NOTES:meeting:zh]\nT", '{"summary":"s"}', "notes", "q1", True)
    return llm, saved


def test_native_report_answer_is_not_saved_on_server_but_still_metered():
    llm, saved = _record(native=True)
    llm.assert_called_once()
    saved.assert_not_called()


def test_web_notes_answer_is_still_saved():
    _, saved = _record(native=False)
    saved.assert_called_once()
    assert saved.call_args.args[2] == "notes"


def test_native_ask_marks_the_socket(meter_env, monkeypatch):
    _limit(monkeypatch, 5400)
    _user(meter_env)
    events: list[dict] = []
    sess = _ask_session(events)
    sess._ensure_usage = mock.Mock(return_value=True)
    sess.ask("[NOD_NOTES:meeting:zh]\nhi", None, "notes", think=False,
             usage={"record_id": "rec-9", "duration_s": 30, "tz": "UTC"})
    assert sess.pipeline._no_server_history is True


def test_store_false_on_ask_frame_disables_server_history():
    from server.app import Session

    sess = Session.__new__(Session)
    sess.pipeline = mock.Mock()
    sess.pipeline._no_server_history = False
    sess.ask = mock.Mock()
    with mock.patch("server.app.take_attach_files", return_value=None):
        sess.dispatch({"type": "ask", "text": "q", "mode": "listen_ask", "store": False})
    assert sess.pipeline._no_server_history is True
    sess.ask.assert_called_once()

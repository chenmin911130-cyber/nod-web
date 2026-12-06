"""Daily free minutes for native (on-device transcribed) recordings.

The iOS app transcribes on the device, so no server listen time is metered. The
recording is charged once, when its report is asked for (`charge_recording`).
"""

from datetime import datetime, timezone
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


def test_default_daily_limit_is_one_hundred_twenty_minutes(monkeypatch):
    import importlib

    import server.settings as settings

    monkeypatch.delenv("DAILY_STT_SECONDS", raising=False)
    try:
        assert importlib.reload(settings).DAILY_STT_SECONDS == 120 * 60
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
    gate.assert_called_once_with(True, require_consent=False)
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
    gate.assert_called_once_with(False, require_consent=False)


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


# --- P2-QUOTA-SERVER: the QA findings F1–F6, one test each. ----------------

def _zone_on_another_day() -> str:
    """An IANA zone whose calendar date differs from UTC right now.

    Picking a fixed zone would make the test pass on the broken code whenever the
    wall clock happens to put both zones on the same date; +14 always differs once
    UTC is past 10:00, -12 always differs before 12:00.
    """
    utc_today = datetime.now(timezone.utc).date()
    for name in ("Pacific/Kiritimati", "Etc/GMT+12"):
        if datetime.now(ZoneInfo(name)).date() != utc_today:
            return name
    raise AssertionError("no IANA zone is on another date")


def test_other_zone_cannot_open_a_second_day_bucket(meter_env, monkeypatch):
    """F1: filling one zone's day must not hand the same account another day."""
    from server.meter import charge_recording

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    elsewhere = _zone_on_another_day()
    assert charge_recording(uid, "rec-utc", 5400, "Etc/UTC")[0]
    ok, snap = charge_recording(uid, "rec-east", 60, elsewhere)
    assert not ok
    assert snap["reason"] == "daily_stt"
    with meter_env() as db:
        assert db.query(UsageDay).filter_by(user_id=uid).count() == 1


def test_zone_change_is_adopted_after_a_charge_free_day(meter_env, monkeypatch):
    """F1: a real move (no charge for 24 h) does move the quota day."""
    from datetime import timedelta

    from server.db import QuotaZone, utcnow
    from server.meter import charge_recording

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    charge_recording(uid, "rec-utc", 60, "Etc/UTC")
    with meter_env() as db:
        db.query(RecordingCharge).filter_by(user_id=uid).one().created_at = utcnow() - timedelta(hours=25)
    charge_recording(uid, "rec-east", 60, "Pacific/Kiritimati")
    with meter_env() as db:
        assert db.get(QuotaZone, uid).tz == "Pacific/Kiritimati"


def test_ask_mode_native_notes_still_charges(meter_env, monkeypatch):
    """F2: mode="ask" + a [NOD_NOTES payload is a notes report and must be charged."""
    _limit(monkeypatch, 5400)
    _user(meter_env)
    events: list[dict] = []
    sess = _ask_session(events)
    gate = mock.Mock(return_value=True)
    sess._ensure_usage = gate
    sess.ask(
        "[NOD_NOTES:meeting:zh]\nhi",
        None,
        "ask",
        think=False,
        usage={"record_id": "rec-ask", "duration_s": 600, "tz": "UTC"},
    )
    gate.assert_called_once_with(True, require_consent=False)
    with meter_env() as db:
        assert db.query(RecordingCharge).count() == 1
    quota = [e for e in events if e["type"] == "quota"]
    assert quota and quota[-1]["daily_stt_seconds"] == 600


def test_queued_native_ask_keeps_usage_for_the_retry(meter_env, monkeypatch):
    """F3: the charge is already paid, so the requeued ask must carry its `usage`."""
    from server.meter import charge_recording

    _limit(monkeypatch, 5400)
    _user(meter_env)
    charge_recording("u1", "rec-0", 4800, "UTC")
    events: list[dict] = []
    sess = _ask_session(events)
    sess._ensure_usage = mock.Mock(return_value=True)
    usage = {"record_id": "rec-q", "duration_s": 600, "tz": "UTC"}
    sess.ask("[NOD_NOTES:meeting:zh]\nhi", None, "notes", think=False, usage=usage)
    assert not any(e["type"] == "quota_exceeded" for e in events)
    with meter_env() as db:
        assert db.query(RecordingCharge).filter_by(record_id="rec-q").count() == 1
    forward = mock.Mock()
    sess.ask = forward
    sess._drain_pending_ask()
    forward.assert_called_once()
    assert forward.call_args.kwargs["usage"] == usage


def test_concurrent_charges_never_exceed_the_daily_limit(meter_env, monkeypatch):
    """F4: two asks that both read a stale used=0 must still stay at the limit."""
    from server.meter import charge_recording

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    stale = {"ok": True, "reason": "", "daily_stt_seconds": 0, "daily_stt_limit": 5400}
    with mock.patch("server.meter.usage_snapshot", return_value=stale):
        assert charge_recording(uid, "rec-a", 5400, "UTC")[0]
        ok, snap = charge_recording(uid, "rec-b", 5400, "UTC")
    assert not ok
    assert snap["reason"] == "daily_stt"
    with meter_env() as db:
        total = sum(row.stt_seconds for row in db.query(UsageDay).filter_by(user_id=uid))
        assert total == 5400
        assert db.query(RecordingCharge).filter_by(record_id="rec-b").count() == 0


def test_report_refused_by_another_limit_is_not_charged(meter_env, monkeypatch):
    """F5: a limit other than daily_stt is checked before anything is written."""
    from server.db import UsageSession, utcnow
    from server.meter import charge_recording, usage_snapshot

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    with meter_env() as db:
        db.add(UsageSession(id="s-llm", user_id=uid, mode="meeting", started_at=utcnow(), llm_input_tokens=10**9))
    assert usage_snapshot(uid, "UTC")["reason"] == "llm"
    ok, snap = charge_recording(uid, "rec-1", 600, "UTC")
    assert not ok
    assert snap["reason"] == "llm"
    with meter_env() as db:
        assert db.query(RecordingCharge).count() == 0
        assert db.query(UsageDay).count() == 0


def test_daily_stt_copy_does_not_promise_utc_midnight():
    """F6: the day resets at the user's local midnight, so the copy must not say UTC."""
    from server.app import _quota_copy

    text = _quota_copy({"reason": "daily_stt", "daily_stt_limit": 5400})
    assert "UTC" not in text
    assert "local midnight" in text


def test_account_deletion_removes_the_quota_zone(meter_env, monkeypatch):
    from server.db import QuotaZone
    from server.meter import charge_recording, delete_user_data

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    charge_recording(uid, "rec-1", 300, "Pacific/Auckland")
    assert charge_recording(uid, "rec-2", 300, "Pacific/Auckland")[0]
    delete_user_data(uid)
    with meter_env() as db:
        assert db.query(QuotaZone).filter_by(user_id=uid).count() == 0


def test_missing_declaration_does_not_move_the_anchored_zone(meter_env, monkeypatch):
    """A caller without X-Nod-TZ (admin console, web login) has no opinion on the
    zone: it must not re-anchor an idle account to UTC."""
    from datetime import timedelta

    from server.db import QuotaZone, utcnow
    from server.meter import charge_recording, resolve_quota_zone

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    charge_recording(uid, "rec-nz", 60, "Pacific/Auckland")
    with meter_env() as db:
        db.query(RecordingCharge).filter_by(user_id=uid).one().created_at = utcnow() - timedelta(hours=25)
    assert resolve_quota_zone(uid) == "Pacific/Auckland"
    assert resolve_quota_zone(uid, "") == "Pacific/Auckland"
    with meter_env() as db:
        assert db.get(QuotaZone, uid).tz == "Pacific/Auckland"


def test_fractional_used_still_lets_the_crossing_recording_through(meter_env, monkeypatch):
    """R1-1: the cap is applied to the stored value, not the rounded snapshot.

    Server listen metering writes fractional seconds, so the day can hold 1000.004 s
    while the snapshot reports 1000.0. Charging the remainder from the rounded figure
    used to push the total past the limit and refuse a recording that belongs in the
    "crosses the limit, charged up to the cap" case.
    """
    from server.meter import _day, charge_recording

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)
    with meter_env() as db:
        db.add(UsageDay(user_id=uid, day=_day("UTC"), stt_seconds=1000.004))
    ok, snap = charge_recording(uid, "rec-cross", 5000, "UTC")
    assert ok, "the recording that crosses the limit still gets its report"
    with meter_env() as db:
        usage = db.query(UsageDay).filter_by(user_id=uid).one()
        charged = db.query(RecordingCharge).filter_by(record_id="rec-cross").one()
    assert usage.stt_seconds == pytest.approx(5400.0)
    assert charged.seconds == pytest.approx(4399.996)
    assert snap["daily_stt_seconds"] == pytest.approx(5400.0)
    # The day is full afterwards, and the refusal leaves no charge row behind.
    assert not charge_recording(uid, "rec-after", 60, "UTC")[0]
    with meter_env() as db:
        assert db.query(RecordingCharge).filter_by(record_id="rec-after").count() == 0


def test_text_only_notes_and_analyze_do_not_require_cloud_recording_consent(meter_env, monkeypatch):
    """iOS 26 local-only never uploads audio and never calls POST /api/me/consent.

    Text-only report generation (`notes`) and live Q&A (`listen_ask` / `ask`)
    must succeed for an authenticated user whose `recording_consent_at` is NULL,
    while audio listening (`_ensure_usage()` default `require_consent=True`)
    continues to enforce cloud-audio recording consent.
    """
    from server.app import Session

    _limit(monkeypatch, 5400)
    uid = _user(meter_env)  # recording_consent_at is None
    events: list[dict] = []
    sess = Session.__new__(Session)
    sess.emit = events.append
    sess.user_id = uid
    sess._closed = False
    sess._workspace = "meeting"
    sess._pending_asks = []
    sess._consent_ok = None
    sess.usage_session_id = None
    sess.cfg = {"stt": {"listen_scene": "meeting"}}
    sess._claim_busy = lambda: None
    sess.pipeline = mock.Mock()

    # Audio path still requires recording consent.
    assert sess._ensure_usage() is False
    assert any(e["type"] == "error" and "consent" in e.get("text", "").lower() for e in events)
    events.clear()

    # Text-only native report (notes + usage) passes without recording_consent_at.
    sess.ask(
        "[NOD_NOTES:meeting:zh]\nhi",
        None,
        "notes",
        think=False,
        usage={"record_id": "rec-no-consent", "duration_s": 120, "tz": "UTC"},
    )
    assert not any(e["type"] == "error" for e in events)
    assert len(sess._pending_asks) == 1

    # Text-only Analyze Q&A (listen_ask / ask) also passes without recording_consent_at.
    sess._pending_asks.clear()
    sess.ask("Explain what was just said", None, "listen_ask", think=False)
    assert not any(e["type"] == "error" for e in events)
    assert len(sess._pending_asks) == 1


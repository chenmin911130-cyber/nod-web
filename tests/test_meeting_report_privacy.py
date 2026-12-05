"""Offline checks for the post-transcription cleanup boundary and retention.

Vendor, R2 and Apple calls are all faked; nothing here touches the network or a
real device. Time is frozen with ``now=`` (sweeps) or a patched ``utcnow`` so the
24-hour audio and 7-day text caps can be checked one second either side.
"""

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from server import meeting_report as api
from server.secret_box import decrypt_token
from server.transcription.base import ProviderStatus, Utterance
from test_meeting_report import complete, create, env, fixture, put  # noqa: F401


def _queue(e, **where):
    """Read the durable cleanup queue as plain dicts (``target`` is decrypted)."""
    from server import meeting_report as api

    model = api.MeetingCleanupQueue
    with e.session() as db:
        query = select(model)
        for key, value in where.items():
            query = query.where(getattr(model, key) == value)
        rows = list(db.scalars(query.order_by(model.created_at, model.id)))
        return [
            {
                "id": row.id,
                "kind": row.kind,
                "provider": row.provider,
                "target": decrypt_token(row.target_enc),
                "target_enc": row.target_enc,
                "job_id": row.job_id,
                "token_hash": row.token_hash,
                "attempts": row.attempts,
                "retry_at": row.retry_at,
                "lease_until": row.lease_until,
                "created_at": row.created_at,
            }
            for row in rows
        ]


def _job(e, job_id):
    from server import meeting_report as api

    with e.session() as db:
        job = db.get(api.Job, job_id)
        db.expunge(job)
        return job


def _set_job(e, job_id, **values):
    from server import meeting_report as api

    with e.session() as db:
        job = db.get(api.Job, job_id)
        for key, value in values.items():
            setattr(job, key, value)


@pytest.fixture
def vendor_clock(monkeypatch):
    from server import meeting_report as api

    clock = datetime(2026, 12, 5, 7, tzinfo=timezone.utc)
    monkeypatch.setattr(api, "utcnow", lambda: clock)

    def advance(seconds=60):
        nonlocal clock
        clock += timedelta(seconds=seconds)
        return clock

    return advance


@pytest.fixture
def account_client(env):
    """The real account-deletion entry point, on the isolated test database."""
    from server import commerce

    app = FastAPI()
    app.include_router(commerce.router)
    with TestClient(app) as client:
        yield client


# --- AC1: post-transcription cleanup is exactly-once and isolated ----------


def test_provider_cleanup_precedes_report(env, monkeypatch):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"/api/meeting/reports/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200
    original_delete = e.fake.delete

    def delete_after_storage_cleanup(ref):
        assert not e.store
        assert not e.calls
        original_delete(ref)

    monkeypatch.setattr(e.fake, "delete", delete_after_storage_cleanup)
    assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "ready"
    assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "ready"
    assert e.fake.deleted == ["synthetic-ref"]
    assert len(e.calls) == 1
    assert _queue(e, kind="vendor_ref") == [] and _queue(e, kind="r2_prefix") == []


def test_duplicate_completion_and_webhook_delete_once_and_report_once(env):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    e.fake.result = ProviderStatus("pending")
    assert complete(e, path).status_code == 200
    assert complete(e, path).status_code == 200
    with e.session() as db:
        token = db.get(api.Job, job_id).webhook_token
    e.fake.result = ProviderStatus("completed", [Utterance(100, 500, "示例", "zh", "A")])
    webhook = {"X-Meeting-Token": token}
    for _ in range(2):
        assert e.client.post(path + "/webhook", headers=webhook,
                             json={"transcript_id": "synthetic-ref"}).json() == {"ok": True}
        assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "ready"
    assert e.fake.deleted == ["synthetic-ref"]
    assert len(e.calls) == 1
    assert not e.store
    assert _queue(e, kind="vendor_ref") == [] and _queue(e, kind="r2_prefix") == []


def test_vendor_failure_still_produces_report_and_keeps_the_queue_row(env, monkeypatch):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200

    def unavailable(_ref):
        raise TimeoutError("synthetic vendor outage")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", unavailable)
        result = e.client.get(path, headers=e.headers["owner"]).json()
    # The R2 gate held (no store, one report), the vendor delete is queued.
    assert result["state"] == "ready" and result["report"]
    assert not e.store and len(e.calls) == 1
    assert e.fake.deleted == []
    rows = _queue(e, kind="vendor_ref")
    assert len(rows) == 1
    assert rows[0]["target"] == "synthetic-ref" and rows[0]["attempts"] == 1
    assert rows[0]["retry_at"] is not None and rows[0]["lease_until"] is None
    assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "ready"


def test_another_accounts_jobs_and_queue_rows_are_untouched(env, monkeypatch):
    e = env
    other = create(e, fixture("create_device"), key="other", owner="other").json()["jobId"]
    other_path = f"{api.PREFIX}/{other}"
    other_report = e.client.get(other_path, headers=e.headers["other"]).json()["report"]
    assert other_report
    with e.session() as db:
        api._enqueue(db, "vendor_ref", "other-account-ref", provider="fake", job_id=other)
    own = create(e, key="owner").json()["jobId"]
    own_path = f"{api.PREFIX}/{own}"
    assert put(e, own_path).status_code == 200
    assert complete(e, own_path).status_code == 200

    def unavailable(_ref):
        raise TimeoutError("synthetic vendor outage")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", unavailable)
        assert e.client.get(own_path, headers=e.headers["owner"]).json()["state"] == "ready"
    assert sorted(row["job_id"] for row in _queue(e, kind="vendor_ref")) == sorted([other, own])
    # The other account's job, report and queue row were never touched.
    assert _job(e, other).state == "ready"
    assert _job(e, other).report_json == other_report
    other_rows = _queue(e, job_id=other)
    assert len(other_rows) == 1
    assert other_rows[0]["attempts"] == 0 and other_rows[0]["retry_at"] is None
    assert _job(e, own).vendor_deleted_at is None


# --- AC2: ack, cancel, expiry caps, retry budget, fencing ------------------


def test_ack_is_owner_scoped_and_repeatable(env):
    e = env
    job_id = create(e, body=fixture("create_device")).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    ack = path + "/ack"
    assert e.client.post(ack, headers=e.headers["owner"]).status_code == 409
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    assert e.client.post(ack, headers=e.headers["other"]).status_code == 404
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    for _ in range(2):
        assert e.client.post(ack, headers=e.headers["owner"]).json() == fixture("ack")
    response = e.client.get(path, headers=e.headers["owner"]).json()
    assert response["state"] == "ready" and "report" not in response
    job = _job(e, job_id)
    assert job.device_lines == []
    assert job.transcript_json is None and job.report_json is None
    assert len(e.calls) == 1


def test_ack_stays_final_after_late_provider_callback(env):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    assert e.client.post(path + "/ack", headers=e.headers["owner"]).status_code == 200
    with e.session() as db:
        token = db.get(api.Job, job_id).webhook_token
    assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                         json={"transcript_id": "synthetic-ref"}).status_code == 200
    assert "report" not in e.client.get(path, headers=e.headers["owner"]).json()
    assert len(e.calls) == 1


def test_cancel_is_owner_scoped_repeatable_and_removes_text(env):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200
    assert e.client.delete(path, headers=e.headers["other"]).status_code == 404
    assert e.store
    with e.session() as db:
        token = db.get(api.Job, job_id).webhook_token
    for _ in range(2):
        assert e.client.delete(path, headers=e.headers["owner"]).json() == fixture("cancel")
    assert not e.store and not e.calls
    assert e.fake.deleted == ["synthetic-ref"]
    assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                         json={"transcript_id": "synthetic-ref"}).status_code == 200
    assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "cancelled"
    assert not e.calls and not e.store


def test_cancel_commits_before_cleanup_and_returns_ok_while_the_vendor_is_down(
    env, monkeypatch, vendor_clock,
):
    from server import meeting_report as api

    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200

    def unavailable(_ref):
        raise TimeoutError("synthetic provider outage")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", unavailable)
        # The tombstone and the queue rows are committed; a vendor outage in the
        # inline drain must not turn the cancellation into an error.
        assert e.client.delete(path, headers=e.headers["owner"]).json() == fixture("cancel")
    job = _job(e, job_id)
    assert job.state == "cancelled"
    assert not job.device_lines and job.report_json is None and job.transcript_json is None
    assert job.provider_ref == "synthetic-ref" and job.audio_deleted_at
    assert job.vendor_deleted_at is None
    assert not e.store and not e.fake.deleted
    rows = _queue(e, kind="vendor_ref")
    assert len(rows) == 1 and rows[0]["attempts"] == 1 and rows[0]["retry_at"]
    vendor_clock(120)
    assert api.drain_cleanup_queue(limit=10) == 1
    assert e.fake.deleted == ["synthetic-ref"] and not e.calls
    assert _queue(e, kind="vendor_ref") == []


def test_cancel_removes_an_already_generated_device_report(env):
    e = env
    job_id = create(e, body=fixture("create_device")).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    assert e.client.delete(path, headers=e.headers["owner"]).status_code == 200
    job = _job(e, job_id)
    assert job.state == "cancelled"
    assert job.device_lines == []
    assert job.transcript_json is None and job.report_json is None
    assert len(e.calls) == 1 and not e.fake.deleted


def test_audio_expiry_caps_are_exact_and_idempotent(env, monkeypatch):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 5, tzinfo=timezone.utc)
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    _set_job(e, job_id, created_at=clock - timedelta(hours=24) + timedelta(seconds=1))
    assert api.sweep_expired(now=clock) == 0 and e.store
    clock += timedelta(seconds=1)
    assert api.sweep_expired(now=clock) >= 1 and not e.store
    assert api.sweep_expired(now=clock) == 0
    assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "cancelled"
    assert not e.calls


def test_audio_expiry_is_bounded_and_recovers_a_vendor_outage(env, monkeypatch):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 5, tzinfo=timezone.utc)
    jobs = [create(e, key=f"aged-{index}").json()["jobId"] for index in range(2)]
    path = f"{api.PREFIX}/{jobs[0]}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200
    for index, job_id in enumerate(jobs):
        _set_job(e, job_id, created_at=clock - timedelta(hours=28 - index))
    monkeypatch.setattr(api, "utcnow", lambda: clock)

    def unavailable(_ref):
        raise TimeoutError("synthetic provider outage")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", unavailable)
        assert api.sweep_expired_audio(limit=1, now=clock) == 1
        api.drain_cleanup_queue(limit=10, now=clock)
        assert _job(e, jobs[0]).state == "cancelled"
        assert _job(e, jobs[0]).audio_deleted_at is not None
        assert _job(e, jobs[0]).vendor_deleted_at is None
        assert _job(e, jobs[1]).state == "awaitingUpload"
        assert api.sweep_expired_audio(limit=1, now=clock) == 1
        assert _job(e, jobs[1]).state == "cancelled"
        assert e.fake.deleted == []
    clock += timedelta(minutes=2)
    assert api.drain_cleanup_queue(limit=10, now=clock) >= 1
    assert e.fake.deleted == ["synthetic-ref"] and not e.calls
    assert _queue(e, kind="vendor_ref") == [] and _queue(e, kind="r2_prefix") == []


def test_text_expiry_caps_are_exact_and_idempotent(env, monkeypatch):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 5, tzinfo=timezone.utc)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    with e.session() as db:
        token = db.get(api.Job, job_id).webhook_token
    _set_job(e, job_id, created_at=clock - timedelta(days=7) + timedelta(seconds=1))
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    assert api.sweep_expired_text(now=clock) == 0
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    clock += timedelta(seconds=1)
    assert api.sweep_expired_text(now=clock) == 1
    assert api.sweep_expired_text(now=clock) == 0
    assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                         json={"transcript_id": "synthetic-ref"}).status_code == 200
    response = e.client.get(path, headers=e.headers["owner"]).json()
    assert response["state"] == "ready" and "report" not in response
    assert len(e.calls) == 1


def test_text_expiry_keeps_metering_only_for_a_failed_job(env, monkeypatch):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 5, tzinfo=timezone.utc)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200
    with e.session() as db:
        job = db.get(api.Job, job_id)
        job.created_at = clock - timedelta(days=8)
        job.state = "failed"
        job.transcript_json = [{"text": "synthetic"}]
        job.error = {"reason": "server", "retryable": True}
        job.next_retry_at = clock - timedelta(seconds=1)
        charged_at, duration_s = job.charged_at, job.duration_s
        token = job.webhook_token
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    assert api.sweep_expired_text(now=clock) == 1
    api._resume()
    assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                         json={"transcript_id": "synthetic-ref"}).status_code == 200
    response = e.client.get(path, headers=e.headers["owner"]).json()
    assert response["state"] == "failed" and "report" not in response
    assert response["error"]["retryable"] is False
    job = _job(e, job_id)
    assert job.transcript_json is None and job.device_lines == [] and job.report_json is None
    assert job.next_retry_at is None and job.provider_ref == "synthetic-ref"
    assert (job.charged_at, job.duration_s) == (charged_at, duration_s)
    assert not e.calls


def test_text_expiry_skips_acked_rows_and_stops_unfinished_reports(env, monkeypatch):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 5, tzinfo=timezone.utc)
    first, second = [create(e, body=fixture("create_device"), key=f"text-{index}").json()["jobId"]
                     for index in range(2)]
    path = f"{api.PREFIX}/{first}"
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    assert e.client.post(path + "/ack", headers=e.headers["owner"]).status_code == 200
    for job_id, aged in ((first, timedelta(days=9)), (second, timedelta(days=8))):
        _set_job(e, job_id, created_at=clock - aged)
    assert _job(e, second).state == "writing" and _job(e, second).transcript_json
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    assert api.sweep_expired_text(limit=0, now=clock) == 0
    assert api.sweep_expired_text(limit=1, now=clock) == 1
    assert api.sweep_expired_text(limit=1, now=clock) == 0
    api._resume()
    response = e.client.get(f"{api.PREFIX}/{second}", headers=e.headers["owner"]).json()
    assert response["state"] == "cancelled" and "report" not in response
    assert len(e.calls) == 1


def test_restart_sweep_keeps_expired_text_gone(env, monkeypatch):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 5, tzinfo=timezone.utc)
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    job_id = create(e, body=fixture("create_device")).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    _set_job(e, job_id, created_at=clock - timedelta(days=8))
    assert api.sweep_expired(now=clock) >= 1

    # A restart resets the throttle and re-runs the sweep during lifespan.
    monkeypatch.setattr(api, "_retention_last_started", None)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        assert "report" not in client.get(path, headers=e.headers["owner"]).json()
    job = _job(e, job_id)
    assert job.report_json is None and job.transcript_json is None and job.device_lines == []
    assert api.sweep_expired(now=clock) == 0
    response = e.client.get(path, headers=e.headers["owner"]).json()
    assert response["state"] == "ready" and "report" not in response


def test_sweep_budget_is_fixed_and_one_stage_failure_does_not_stop_the_others(monkeypatch):
    from server import commerce
    from server import meeting_report as api

    calls = []

    def text(limit, now=None):
        calls.append(("text", limit, now))
        return 1

    def audio(limit, now=None):
        calls.append(("audio", limit, now))
        return 1

    def queue(limit, now=None):
        calls.append(("queue", limit, now))
        raise RuntimeError("synthetic queue outage")

    def apple(limit=50, now=None):
        calls.append(("apple", limit, now))
        return {"claimed": 1, "revoked": 1, "retried": 0, "abandoned": 0}

    monkeypatch.setattr(api, "sweep_expired_text", text)
    monkeypatch.setattr(api, "sweep_expired_audio", audio)
    monkeypatch.setattr(api, "drain_cleanup_queue", queue)
    monkeypatch.setattr(commerce, "retry_apple_revokes", apple)
    clock = datetime(2026, 12, 5, 5, tzinfo=timezone.utc)

    assert api.sweep_expired(now=clock) == 3
    assert [(name, limit) for name, limit, _ in calls] == [
        ("text", 15), ("audio", 15), ("queue", 10), ("apple", 10)]
    assert all(now == clock for _, _, now in calls)

    calls.clear()
    api.sweep_expired(limit=10, now=clock)
    assert [(name, limit) for name, limit, _ in calls] == [
        ("text", 3), ("audio", 3), ("queue", 2), ("apple", 2)]

    calls.clear()
    assert api.sweep_expired(limit=0, now=clock) == 0
    assert calls == []


def test_sweep_retries_the_vendor_and_apple_revokes_within_the_budget(env, monkeypatch):
    from server import commerce
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 7, tzinfo=timezone.utc)
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200

    def unavailable(_ref):
        raise TimeoutError("synthetic vendor outage")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", unavailable)
        assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "ready"
    assert _queue(e, kind="vendor_ref")[0]["attempts"] == 1

    apple = []
    monkeypatch.setattr(commerce, "retry_apple_revokes",
                        lambda limit=50, now=None: apple.append((limit, now)) or {
                            "claimed": 0, "revoked": 0, "retried": 0, "abandoned": 0})
    clock += timedelta(seconds=61)
    api.sweep_expired(now=clock)
    assert e.fake.deleted == ["synthetic-ref"]
    assert apple == [(10, clock)]
    assert _queue(e, kind="vendor_ref") == []


def test_backoff_is_exponential_and_capped_at_one_hour(monkeypatch):
    from server import meeting_report as api

    assert [api._cleanup_backoff_s(n) for n in (1, 2, 3, 4)] == [60, 120, 240, 480]
    assert api._cleanup_backoff_s(20) == 3600
    assert api._cleanup_backoff_s(10 ** 6) == 3600
    assert api._cleanup_backoff_s(-5) == 60


def test_two_concurrent_drains_make_one_vendor_call(env, monkeypatch):
    from server import meeting_report as api

    e = env
    calls = []

    def slow_delete(ref):
        calls.append(ref)
        time.sleep(0.2)

    with e.session() as db:
        api._enqueue(db, "vendor_ref", "synthetic-ref", provider="fake")
    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", slow_delete)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: api.drain_cleanup_queue(limit=10), range(2)))
    assert calls == ["synthetic-ref"]
    assert sorted(results) == [0, 1]
    assert _queue(e) == []


def test_late_reference_is_queued_and_cleaned_without_reviving_the_job(env, monkeypatch, vendor_clock):
    from server import meeting_report as api

    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200

    def lost_response(*args, **kwargs):
        raise TimeoutError("synthetic submit response lost")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "submit", lost_response)
        assert complete(e, path).status_code == 200
    assert e.client.delete(path, headers=e.headers["owner"]).json() == fixture("cancel")
    assert not e.store and not e.fake.deleted
    job = _job(e, job_id)
    assert job.attempts == 1 and job.provider_ref is None and job.audio_deleted_at
    token = job.webhook_token

    payload = {"transcript_id": "late-synthetic-ref"}
    assert e.client.post(path + "/webhook", json=payload).status_code == 403

    def unavailable(_ref):
        raise TimeoutError("synthetic vendor outage")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", unavailable)
        assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                             json=payload).json() == {"ok": True}
    job = _job(e, job_id)
    assert job.state == "cancelled"
    assert job.provider_ref == "late-synthetic-ref" and job.vendor_deleted_at is None
    assert not job.device_lines and job.report_json is None and job.transcript_json is None
    rows = _queue(e, kind="vendor_ref")
    assert len(rows) == 1 and rows[0]["target"] == "late-synthetic-ref" and rows[0]["retry_at"]

    assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                         json={"transcript_id": "different-synthetic-ref"}).status_code == 409
    vendor_clock(120)
    assert api.drain_cleanup_queue(limit=10) == 1
    for _ in range(2):
        assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                             json=payload).json() == {"ok": True}
    assert api.drain_cleanup_queue(limit=10) == 0
    assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "cancelled"
    assert e.fake.deleted == ["late-synthetic-ref"] and not e.calls


def test_cancelled_job_without_submission_cannot_adopt_callback_reference(env):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert e.client.delete(path, headers=e.headers["owner"]).status_code == 200
    with e.session() as db:
        token = db.get(api.Job, job_id).webhook_token
    response = e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                             json={"transcript_id": "unexpected-synthetic-ref"})
    assert response.status_code == 409
    assert _job(e, job_id).provider_ref is None
    assert not e.fake.deleted and not e.calls


def test_retention_startup_runs_before_resume_and_report_requests_are_throttled(monkeypatch):
    from types import SimpleNamespace

    from server import meeting_report as api

    clock = 100.0
    events = []

    def sweep(limit=50, now=None):
        events.append(("sweep", limit))
        if len(events) == 3:
            raise RuntimeError("synthetic cleanup outage")

    def resume():
        events.append("resume")

    monkeypatch.setattr(api, "monotonic", lambda: clock)
    monkeypatch.setattr(api, "sweep_expired", sweep)
    monkeypatch.setattr(api, "_resume", resume)
    monkeypatch.setattr(api, "_retention_last_started", None)
    monkeypatch.setattr(api, "_retention_running", False)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.current_user] = lambda: SimpleNamespace(id="test-user")
    monkeypatch.setattr(api, "_advance", lambda *_: {"ok": True})
    path = f"{api.PREFIX}/synthetic"

    @app.get("/ping")
    def ping():
        return {"ok": True}

    with TestClient(app) as client:
        assert events == [("sweep", 50), "resume"]
        clock += 59.9
        assert client.get(path).json() == {"ok": True}
        assert len(events) == 2
        clock += 0.1
        assert client.get("/ping").json() == {"ok": True}
        assert len(events) == 2
        assert client.get(path).json() == {"ok": True}
        assert client.get(path).json() == {"ok": True}
        assert events[-1] == ("sweep", 50) and len(events) == 3
        clock += 60
        assert client.get(path).json() == {"ok": True}
        assert len(events) == 4


# --- AC3: account deletion survives a vendor outage ----------------------


def test_account_delete_survives_a_vendor_outage_and_retries_every_reference(
    env, monkeypatch, account_client, caplog,
):
    from server import meeting_report as api

    e = env
    caplog.set_level(logging.DEBUG)
    clock = datetime(2026, 12, 5, 7, tzinfo=timezone.utc)
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    refs = []

    def submit(url, *, lang_hint, diarize):
        ref = f"synthetic-ref-{len(refs)}"
        refs.append(ref)
        e.fake.calls.append((url, lang_hint, diarize))
        return ref

    monkeypatch.setattr(e.fake, "submit", submit)
    jobs = [create(e, key=f"account-{index}").json()["jobId"] for index in range(2)]
    for job_id in jobs:
        path = f"{api.PREFIX}/{job_id}"
        assert put(e, path).status_code == 200
        assert complete(e, path).status_code == 200
    assert [row["target"] for row in _queue(e, kind="vendor_ref")] == []
    assert refs == ["synthetic-ref-0", "synthetic-ref-1"]

    def unavailable(_ref):
        raise TimeoutError("synthetic vendor outage")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", unavailable)
        assert account_client.delete("/api/account", headers=e.headers["owner"]).status_code == 200

    with e.session() as db:
        assert db.scalars(select(api.Job).where(api.Job.user_id == "owner")).all() == []
    assert not [key for key in e.store
                if key.startswith("users/owner/") or key.startswith("tmp/meeting-audio/owner/")]
    rows = _queue(e)
    vendor = [row for row in rows if row["kind"] == "vendor_ref"]
    assert sorted(row["target"] for row in vendor) == sorted(refs)
    for row in vendor:
        assert row["target"] in refs
        assert row["target_enc"].startswith("v1:")
        assert row["target"] not in row["target_enc"]
        assert row["attempts"] == 1 and row["retry_at"] is not None
    for row in rows:
        assert row["target_enc"]
        assert not any(ref in row["target_enc"] for ref in refs)

    clock += timedelta(minutes=5)
    api.sweep_expired(now=clock)
    assert sorted(e.fake.deleted) == sorted(refs)
    assert _queue(e, kind="vendor_ref") == []
    for token in refs + [f"tmp/meeting-audio/owner/", "users/owner/"]:
        assert token not in caplog.text


def test_late_reference_after_account_delete_is_deleted_through_the_tombstone(
    env, monkeypatch, account_client, caplog,
):
    from server import meeting_report as api

    e = env
    caplog.set_level(logging.DEBUG)
    clock = datetime(2026, 12, 5, 7, tzinfo=timezone.utc)
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200

    def lost_response(*args, **kwargs):
        raise TimeoutError("synthetic submit response lost")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "submit", lost_response)
        assert complete(e, path).status_code == 200
    job = _job(e, job_id)
    assert job.attempts == 1 and job.provider_ref is None
    token = job.webhook_token
    assert account_client.delete("/api/account", headers=e.headers["owner"]).status_code == 200
    assert len(_queue(e, kind="ref_tombstone")) == 1
    assert not [key for key in e.store
                if key.startswith("users/owner/") or key.startswith("tmp/meeting-audio/owner/")]

    payload = {"transcript_id": "late-orphan-ref"}
    assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": "wrong"},
                         json=payload).status_code == 403
    assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                         json=payload).json() == {"ok": True}
    assert e.fake.deleted == ["late-orphan-ref"]
    assert _queue(e, kind="ref_tombstone") == [] and _queue(e, kind="vendor_ref") == []
    assert "late-orphan-ref" not in caplog.text
    assert token not in caplog.text


def test_expired_tombstone_is_dropped_after_48_hours(env, monkeypatch):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 7, tzinfo=timezone.utc)
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    with e.session() as db:
        api._enqueue(db, "ref_tombstone", "synthetic-job", provider="fake",
                     job_id="synthetic-job", token_hash="0" * 64, now=clock)
    assert len(_queue(e, kind="ref_tombstone")) == 1
    assert api.drain_cleanup_queue(limit=10, now=clock + timedelta(hours=47)) == 0
    assert len(_queue(e, kind="ref_tombstone")) == 1
    api.drain_cleanup_queue(limit=10, now=clock + timedelta(hours=49))
    assert _queue(e, kind="ref_tombstone") == []
    assert e.client.post(f"{api.PREFIX}/synthetic-job/webhook",
                         json={"transcript_id": "late"}).status_code == 404


def test_submit_returning_after_account_deletion_queues_the_reference(
    env, monkeypatch, account_client,
):
    """The real complete/_advance path, with the account deleted inside submit()."""
    from server import meeting_report as api

    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200

    def submit_then_delete(url, *, lang_hint, diarize):
        e.fake.calls.append((url, lang_hint, diarize))
        # The account removal commits while the provider call is in flight, so the
        # reference can no longer be stored on the job row.
        assert account_client.delete("/api/account",
                                     headers=e.headers["owner"]).status_code == 200
        return "orphan-ref"

    monkeypatch.setattr(e.fake, "submit", submit_then_delete)
    assert complete(e, path).status_code == 404
    # The returned reference was still deleted, and no row is left waiting on it.
    assert e.fake.deleted == ["orphan-ref"]
    assert _queue(e, kind="vendor_ref") == []
    assert _queue(e, kind="ref_tombstone") == []
    assert not [key for key in e.store if key.startswith("tmp/meeting-audio/owner/")]


def test_cancel_during_report_generation_is_not_overwritten(env, monkeypatch):
    """The LLM runs outside the row lock, so the owner can cancel while it works."""
    from server import meeting_report as api
    from server import ollama_llm

    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200

    def notes_then_cancel(lines, lang):
        assert e.client.delete(path, headers=e.headers["owner"]).json() == fixture("cancel")
        e.calls.append((lines, lang))
        return {"title": "Synthetic", "notes": {"summary": "Synthetic"}}

    monkeypatch.setattr(ollama_llm, "meeting_notes", notes_then_cancel)
    response = e.client.get(path, headers=e.headers["owner"])
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "cancelled" and "report" not in body
    job = _job(e, job_id)
    assert job.state == "cancelled"
    assert job.report_json is None and job.transcript_json is None
    assert len(e.calls) == 1 and not e.store


def test_account_delete_with_r2_down_still_succeeds_and_retries_the_prefixes(
    env, monkeypatch, account_client,
):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 7, tzinfo=timezone.utc)
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert e.store

    def unavailable(_prefix):
        raise OSError("synthetic r2 outage")

    with monkeypatch.context() as patch:
        patch.setattr(api.r2, "delete_prefix", unavailable)
        assert account_client.delete("/api/account",
                                     headers=e.headers["owner"]).status_code == 200
    # The deletion and the S-02 revoke handoff still commit; nothing 500s.
    with e.session() as db:
        user = db.get(api.User, "owner")
        assert user is not None and user.deleted_at is not None
    with e.session() as db:
        assert db.scalars(select(api.Job).where(api.Job.user_id == "owner")).all() == []
    assert e.store
    queued = {row["target"] for row in _queue(e, kind="r2_prefix")}
    assert "users/owner/" in queued
    assert "tmp/meeting-audio/owner/" in queued
    assert f"tmp/meeting-audio/owner/{job_id}/" in queued

    clock += timedelta(seconds=61)
    api.sweep_expired(now=clock)
    assert not e.store
    # Only the deliberate second scan of the audio prefix stays, still ahead of its
    # one-presign-TTL retry time; everything due was drained by this single sweep.
    remaining = _queue(e, kind="r2_prefix")
    assert [row["target"] for row in remaining] == ["tmp/meeting-audio/owner/"]
    assert remaining[0]["attempts"] == 0 and remaining[0]["retry_at"] is not None


def test_account_delete_does_not_drain_another_accounts_queue(env, monkeypatch, account_client):
    from server import meeting_report as api

    e = env
    with e.session() as db:
        api._enqueue(db, "vendor_ref", "other-account-pending", provider="fake",
                     job_id="other-account-job")
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200
    assert account_client.delete("/api/account", headers=e.headers["owner"]).status_code == 200
    # Only the deleted account's own reference was deleted.
    assert e.fake.deleted == ["synthetic-ref"]
    rows = _queue(e, kind="vendor_ref")
    assert [row["target"] for row in rows] == ["other-account-pending"]
    assert rows[0]["attempts"] == 0 and rows[0]["retry_at"] is None


def test_audio_sweep_ignores_cancelled_device_jobs(env, monkeypatch):
    from server import meeting_report as api

    e = env
    clock = datetime(2026, 12, 5, 7, tzinfo=timezone.utc)
    job_id = create(e, body=fixture("create_device")).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert e.client.get(path, headers=e.headers["owner"]).json()["report"]
    # A device job has no audio; even cancelled with no audio_deleted_at it must
    # not be selected by the audio-expiry stage.
    _set_job(e, job_id, state="cancelled", audio_deleted_at=None)
    monkeypatch.setattr(api, "utcnow", lambda: clock)
    assert api.sweep_expired_audio(now=clock) == 0
    job = _job(e, job_id)
    assert job.state == "cancelled" and job.audio_deleted_at is None
    assert _queue(e, job_id=job_id) == []
    assert not e.fake.deleted


def test_cleanup_logs_never_contain_references_prefixes_or_transcripts(env, monkeypatch, caplog):
    from server import meeting_report as api

    e = env
    caplog.set_level(logging.DEBUG)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path).status_code == 200
    assert complete(e, path).status_code == 200

    def unavailable(_ref):
        raise TimeoutError("synthetic vendor outage")

    with monkeypatch.context() as patch:
        patch.setattr(e.fake, "delete", unavailable)
        assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "ready"
    with e.session() as db:
        api._enqueue(db, "r2_prefix", f"tmp/meeting-audio/owner/{job_id}/", job_id=job_id)
    with monkeypatch.context() as patch:
        patch.setattr(api.r2, "list_keys", lambda prefix: ["still-there"])
        assert api.drain_cleanup_queue(limit=10) == 0
    messages = [record.getMessage() for record in caplog.records if record.name == api.log.name]
    assert any("kind=vendor_ref" in message for message in messages)
    assert any("kind=r2_prefix" in message for message in messages)
    for message in messages:
        assert "synthetic-ref" not in message
        assert f"tmp/meeting-audio/owner/{job_id}" not in message
        assert "https://mock.invalid/object" not in message
        assert "示例" not in message
    assert "synthetic-ref" not in caplog.text
    assert f"tmp/meeting-audio/owner/{job_id}" not in caplog.text

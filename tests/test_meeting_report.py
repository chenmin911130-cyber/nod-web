import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from server import meeting_report as api
from server import ollama_llm, security
from server.db import UsageDay, User, utcnow
from server.transcription.base import ProviderStatus, Utterance
from test_transcription_providers import FakeProvider


def fixture(name):
    return json.loads((Path(__file__).parent / "fixtures/meeting_report" / (name + ".json")).read_text())


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Storage(dict):
    def create_multipart_upload(self, *, Key, ContentType, **kwargs):
        assert ContentType == "audio/mp4"
        self.pending = []
        return {"UploadId": "synthetic"}

    def upload_part(self, *, Body, **kwargs):
        self.pending.append(Body)
        return {"ETag": digest(Body)}

    def complete_multipart_upload(self, *, Key, **kwargs):
        self[Key] = b"".join(self.pending)

    def abort_multipart_upload(self, **kwargs):
        self.pending = []


@pytest.fixture
def env(meter_db, monkeypatch):
    _, session = meter_db
    store = Storage()
    fake = FakeProvider()
    calls = []
    monkeypatch.setattr(api, "db_session", session)
    monkeypatch.setattr(api.meter, "db_session", session)
    monkeypatch.setattr(security, "db_session", session)
    monkeypatch.setattr(api.registry, "provider", lambda *args: fake)
    monkeypatch.setattr(api.r2, "cloud_enabled", lambda: True)
    monkeypatch.setattr(api.r2, "_client", lambda: store)

    def put(key, data, content_type):
        store[key] = data
        return True

    def sign(key, expires):
        assert key in store and 0 < expires <= 3600
        return "https://mock.invalid/object"

    def remove(prefix):
        for key in list(store):
            if key.startswith(prefix):
                del store[key]

    monkeypatch.setattr(api.r2, "put_bytes", put)
    monkeypatch.setattr(api.r2, "get_bytes", store.get)
    monkeypatch.setattr(api.r2, "presign", sign)
    monkeypatch.setattr(api.r2, "delete_prefix", remove)
    monkeypatch.setattr(api.r2, "list_keys", lambda prefix: [k for k in store if k.startswith(prefix)])

    def notes(lines, lang):
        assert not store
        calls.append((lines, lang))
        ready = fixture("ready_device")["report"]
        return {"title": ready["title"], "notes": ready["notes"]}

    monkeypatch.setattr(ollama_llm, "meeting_notes", notes)
    with session() as db:
        db.add_all([User(id=i, email=i + "@example.invalid") for i in ("owner", "other")])
    headers = {uid: {"Authorization": "Bearer " + security.issue_jwt(uid, uid + "@example.invalid")}
               for uid in ("owner", "other")}
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, session=session, store=store, fake=fake,
                              calls=calls, headers=headers, app=app)


def create(e, body=None, key="synthetic", owner="owner"):
    return e.client.post(api.PREFIX, headers={**e.headers[owner], "Idempotency-Key": key},
                         json=body or fixture("create_audio"))


def put(e, path, data=b"synthetic", index=0, media="audio/mp4", sha=None, owner="owner"):
    return e.client.put(f"{path}/audio/{index}", content=data, headers={
        **e.headers[owner], "X-Part-Sha256": sha or digest(data), "Content-Type": media})


def complete(e, path, body=None):
    return e.client.post(path + "/audio/complete", headers=e.headers["owner"],
                         json=body or fixture("complete"))


def test_concurrent_create_and_owner_isolation(env):
    e = env
    assert e.client.post(api.PREFIX, json=fixture("create_audio"),
                         headers={"Idempotency-Key": "demo"}).status_code == 401
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: create(e), range(5)))
    assert sorted(r.status_code for r in results) == [200] * 4 + [202]
    ids = {r.json()["jobId"] for r in results}
    assert len(ids) == 1
    job_id = ids.pop()
    assert results[0].json() == dict(fixture("created"), jobId=job_id)
    path = api.PREFIX + "/" + job_id
    assert put(e, path, owner="other").status_code == 404
    assert e.client.get(path, headers=e.headers["other"]).status_code == 404
    assert e.client.post(path + "/audio/complete", headers=e.headers["other"], json=fixture("complete")).status_code == 404
    assert create(e, owner="other").json()["jobId"] != job_id


def test_part_replay_and_integrity(env):
    e = env
    path = api.PREFIX + "/" + create(e).json()["jobId"]
    assert put(e, path, media="audio/wav").status_code == 415
    assert put(e, path, sha="0" * 64).status_code == 422
    for media in ["audio/mp4", "audio/m4a", "application/octet-stream"]:
        assert put(e, path, media=media).json() == fixture("part_ack")
    assert put(e, path, b"different").status_code == 409
    assert put(e, path, b"different", sha=digest(b"synthetic")).status_code == 409
    assert complete(e, path, {"parts": 2, "sha256": "0" * 64}).status_code == 409
    assert put(e, path, b" two", 1).json()["ackedParts"] == [0, 1]
    assert complete(e, path, {"parts": 2, "sha256": "0" * 64}).status_code == 422
    assert complete(e, path, {"parts": 2, "sha256": digest(b"synthetic two")}).status_code == 200
    assert e.store[f"tmp/meeting-audio/owner/{path.split('/')[-1]}/meeting.m4a"] == b"synthetic two"


def test_callback_poll_restart_one_charge(env, caplog):
    e = env
    caplog.set_level(logging.INFO, logger=api.log.name)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    put(e, path)
    e.fake.result = ProviderStatus("pending")
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert all(r.json()["state"] == "transcribing" for r in pool.map(lambda _: complete(e, path), range(3)))
    assert len(e.fake.calls) == 1
    assert set(e.store) == {f"tmp/meeting-audio/owner/{job_id}/{name}" for name in ["part-0", "meeting.m4a"]}
    with e.session() as db:
        job = db.get(api.Job, job_id)
        token, ref = job.webhook_token, job.provider_ref
        row = db.scalars(select(UsageDay)).one()
        assert (row.stt_seconds, row.request_count) == (60, 1)
    payload = {"transcript_id": ref}
    assert e.client.post(path + "/webhook", json=payload).status_code == 403
    auth = {"X-Meeting-Token": token}
    assert e.client.post(path + "/webhook", headers=auth, json={"transcript_id": "other"}).status_code == 409
    e.fake.result = ProviderStatus("completed", [Utterance(100, 500, "示例", "zh", "A")])
    with TestClient(e.app) as fresh:
        ready = fresh.get(path, headers=e.headers["owner"]).json()
        assert ready == dict(fixture("ready_speakers"), jobId=job_id)
        assert fresh.post(path + "/webhook", headers=auth, json=payload).json() == {"ok": True}
        assert fresh.get(path, headers=e.headers["owner"]).json() == ready
    assert len(e.calls) == 1 and len(e.fake.calls) == 1
    messages = [r.message for r in caplog.records if r.name == api.log.name]
    assert messages == [f"job={job_id} state=ready duration=60.0"]
    assert all(s not in caplog.text for s in [token, "示例", "https://mock.invalid/object"])


def test_quota_replay(env, monkeypatch):
    e = env
    monkeypatch.setattr(api.meter, "DAILY_STT_SECONDS", 59)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    put(e, path)
    for _ in range(2):
        response = complete(e, path)
        assert response.status_code == 402
        assert response.json() == dict(fixture("failed_quota"), jobId=job_id)
    with e.session() as db:
        assert db.get(api.Job, job_id).charged_at is None
        assert db.scalars(select(UsageDay)).one().stt_seconds == 0
    assert not e.fake.calls


def test_device_only_and_account_deletion(env, monkeypatch):
    e = env
    monkeypatch.setattr(api.r2, "cloud_enabled", lambda: pytest.fail("device touched storage"))
    job_id = create(e, fixture("create_device")).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert e.client.get(path, headers=e.headers["owner"]).json() == dict(fixture("ready_device"), jobId=job_id)
    assert not e.fake.calls
    other = create(e, fixture("create_device"), owner="other").json()["jobId"]
    api.meter.delete_user_data("owner")
    with e.session() as db:
        assert db.get(api.Job, job_id) is None and db.get(api.Job, other) is not None


@pytest.mark.parametrize("timeout,device", [(False, True), (True, True), (False, False)])
def test_failure_fallback(env, timeout, device):
    e = env
    body = fixture("create_audio")
    if device:
        body["deviceTranscript"] = fixture("create_device")["deviceTranscript"]
    job_id = create(e, body).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    put(e, path)
    complete(e, path)
    e.fake.result = ProviderStatus("pending" if timeout else "failed")
    with e.session() as db:
        db.get(api.Job, job_id).charged_at = utcnow() - timedelta(hours=2)
    result = e.client.get(path, headers=e.headers["owner"]).json()
    if device:
        assert result["state"] == "ready" and result["transcriptSource"] == "device"
        assert "speaker" not in result["report"]["transcript"][0]
    else:
        assert result["error"] == {"reason": "no_transcript", "retryable": False}


def test_direct_upload_replay(env, monkeypatch):
    e = env
    monkeypatch.setattr(api.r2, "cloud_enabled", lambda: False)
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    assert put(e, path, sha="0" * 64).status_code == 422
    assert put(e, path).json() == fixture("part_ack")
    assert e.fake.audio == b"synthetic" and not e.store
    assert put(e, path).status_code == 200
    assert complete(e, path).json()["state"] == "transcribing"
    assert e.fake.calls == [("https://audio.invalid/synthetic", "zh", True)]


def test_llm_failure(env, monkeypatch):
    def fail(*args):
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr(ollama_llm, "meeting_notes", fail)
    job_id = create(env, fixture("create_device")).json()["jobId"]
    result = env.client.get(f"{api.PREFIX}/{job_id}", headers=env.headers["owner"]).json()
    assert result["state"] == "failed" and result["error"] == {"reason": "server", "retryable": True}


@pytest.mark.parametrize("minutes,expected", [(1, 1), (60, 7)])
def test_report_context_and_ten_minute_chunks(monkeypatch, minutes, expected):
    calls = []

    def reply(*, kwargs, **options):
        calls.append(json.loads(kwargs["messages"][-1]["content"]))
        raw = {"title": "Synthetic", "notes": {"summary": "Synthetic", "actionItems": [
            {"text": "Review", "due": "Friday"}]}}
        return ollama_llm._parse_completion_body({"choices": [{"message": {"content": json.dumps(raw)}}]})

    monkeypatch.setattr(ollama_llm, "chat_completions_with_ollama_fallback", reply)
    lines = [{"t": i * 60, "text": "sample " * 80, "lang": "en"} for i in range(minutes)]
    result = ollama_llm.meeting_notes(lines, "en")
    assert result["notes"]["actionItems"] == [{"text": "Review", "due": "Friday"}]
    assert len(calls) == expected
    if minutes == 60:
        assert [len(chunk) for chunk in calls] == [10] * 6 + [6]


def test_callback_recovers_interrupted_submission(env):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    put(e, path)
    complete(e, path)
    with e.session() as db:
        job = db.get(api.Job, job_id)
        job.provider_ref = None  # Vendor accepted before the reference committed.
        token = job.webhook_token
    api._resume()
    assert len(e.fake.calls) == 1
    assert e.client.post(path + "/webhook", headers={"X-Meeting-Token": token},
                         json={"transcript_id": "synthetic-ref"}).status_code == 200
    assert e.client.get(path, headers=e.headers["owner"]).json()["state"] == "ready"
    assert len(e.fake.calls) == 1


def test_missing_speaker_fixture(env):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    put(e, path)
    complete(e, path)
    e.fake.result = ProviderStatus("completed", [Utterance(100, 200, "示例", "zh")])
    assert e.client.get(path, headers=e.headers["owner"]).json() == dict(
        fixture("ready_no_speakers"), jobId=job_id)


def test_ollama_failure_uses_pooled_deepseek(monkeypatch):
    import httpx

    from server import app as server_app

    calls = []

    def respond(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(
            {"title": "Demo", "notes": {"summary": "Summary"}})}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as pool:
        monkeypatch.setattr(ollama_llm, "_shared_ollama_client", lambda: pool)
        monkeypatch.setattr(ollama_llm, "ollama_configured", lambda: True)
        monkeypatch.setattr(ollama_llm, "ollama_chat_url", lambda: "https://primary.invalid/chat")
        monkeypatch.setattr(server_app, "KEYS", {})
        report = ollama_llm.meeting_notes([{"t": 0, "text": "Sample", "lang": "en"}], "en")
    assert report["title"] == "Demo" and calls == ["primary.invalid", "api.deepseek.com"]


def test_cleanup_retries_with_durable_transcript(env, monkeypatch):
    e = env
    job_id = create(e).json()["jobId"]
    path = f"{api.PREFIX}/{job_id}"
    put(e, path)
    complete(e, path)
    with monkeypatch.context() as patch:
        patch.setattr(api.r2, "delete_prefix", lambda prefix: None)
        assert e.client.get(path, headers=e.headers["owner"]).status_code == 503
    with e.session() as db:
        job = db.get(api.Job, job_id)
        assert job.transcript_json and job.audio_deleted_at is None and not e.calls
    api._resume()
    assert not e.store and len(e.calls) == 1

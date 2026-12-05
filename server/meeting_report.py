import hashlib
import hmac
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from server import meter, ollama_llm, r2
from server.db import User, db_session, utcnow
from server.models import MeetingReportJob as Job
from server.security import current_user
from server.settings import PUBLIC_URL
from server.transcription import registry

log = logging.getLogger("nod.meeting_report")
PREFIX = "/api/meeting/reports"
R2_PART = 5 * 1024 * 1024
# With storage disabled the provider accepts one streamed object. Advertise the
# ingress limit so the client sends a complete .m4a in its first PUT.
DIRECT_PART = 32 * 1024 * 1024
Hash = Annotated[str, StringConstraints(pattern=r"^[a-fA-F0-9]{64}$")]


class DeviceLine(BaseModel):
    t: float = Field(ge=0, allow_inf_nan=False)
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    lang: Literal["zh", "en"]


class Create(BaseModel):
    sessionId: str = Field(min_length=1, max_length=256)
    startedAt: datetime
    durationS: float = Field(ge=0, allow_inf_nan=False)
    source: Literal["audio", "device"]
    langHint: Literal["zh", "en"] | None = None
    deviceTranscript: list[DeviceLine] = Field(default_factory=list)


class Complete(BaseModel):
    parts: int = Field(ge=1, le=10000)
    sha256: Hash


def _prefix(job):
    return f"tmp/meeting-audio/{job.user_id}/{job.id}/"


def _acked(job):
    return sorted(int(i) for i in job.parts_json)


def _status(job):
    result = {"jobId": job.id, "state": job.state, "partSize": job.part_size,
              "ackedParts": _acked(job)}
    if job.transcript_source:
        result["transcriptSource"] = job.transcript_source
    if job.provider_ref:
        result["transcriptProvider"] = job.provider
    if job.report_json:
        result["report"] = job.report_json
    if job.error:
        result["error"] = job.error
    return result


def _locked(db, job_id, uid=None):
    # Take a write lock before reading, including on SQLite where FOR UPDATE
    # is ignored. Other instances serialize on this job in PostgreSQL.
    where = [Job.id == job_id]
    if uid is not None:
        where.append(Job.user_id == uid)
    if not db.execute(update(Job).where(*where).values(updated_at=Job.updated_at)).rowcount:
        raise HTTPException(404)
    return db.get(Job, job_id)


def _provider(job):
    return registry.provider(job.provider, f"{PUBLIC_URL.rstrip('/')}{PREFIX}/{job.id}/webhook",
                             job.webhook_token)


def _fail(job, reason, retryable=False):
    job.state = "failed"
    job.error = {"reason": reason, "retryable": retryable}


def _save_lines(job, lines, source):
    if not lines:
        _fail(job, "no_transcript")
        return
    job.transcript_json = lines
    job.transcript_source = source
    job.state = "writing"


def _advance(job_id, uid=None):
    # Commit the transcript before cleanup. Each phase can resume from its
    # committed boundary when the next poll or callback arrives.
    with db_session() as db:
        job = _locked(db, job_id, uid)
        if job.state == "failed" and job.next_retry_at:
            if utcnow() >= job.next_retry_at.replace(tzinfo=timezone.utc):
                job.state, job.error, job.next_retry_at = "writing", None, None
        submit = job.state == "transcribing" and not job.provider_ref and not job.attempts
        if submit:
            # The vendor has no idempotency key. Persist the claim first so a
            # crash after acceptance cannot submit the same recording twice.
            job.attempts += 1
        elif job.state not in ("transcribing", "writing"):
            return _status(job)
    with db_session() as db:
        job = _locked(db, job_id, uid)
        if job.state == "transcribing":
            expired = utcnow() - job.charged_at.replace(tzinfo=timezone.utc) >= timedelta(hours=1)
            try:
                provider = _provider(job)
                if not job.provider_ref:
                    if not submit:
                        if not expired:
                            return _status(job)
                        raise TimeoutError
                    url = (r2.presign(_prefix(job) + "meeting.m4a", expires=3600)
                           if job.storage == "r2" and r2.cloud_enabled() else job.direct_url)
                    if not url:
                        raise RuntimeError("Missing audio URL")
                    job.provider_ref = provider.submit(url, lang_hint=job.lang_hint, diarize=True)
                    return _status(job)
                status = provider.fetch(job.provider_ref)
                if status.state == "pending":
                    if not expired:
                        return _status(job)
                elif status.state == "completed" and status.transcript:
                    lines = [{"t": u.start_ms / 1000, "text": u.text, "lang": u.lang,
                              **({"speaker": u.speaker} if u.speaker else {})} for u in status.transcript]
                    _save_lines(job, lines, "cloud")
            except Exception:
                log.info("job=%s state=transcribing duration=%s", job.id, job.duration_s)
            if job.state == "transcribing":
                _save_lines(job, job.device_lines, "device")
        if job.state != "writing":
            return _status(job)
    with db_session() as db:
        job = _locked(db, job_id, uid)
        if job.state == "writing" and job.source == "audio" and not job.audio_deleted_at:
            if job.storage == "r2":
                if not r2.cloud_enabled():
                    raise HTTPException(503)
                prefix = _prefix(job)
                try:
                    r2.delete_prefix(prefix)
                    remaining = r2.list_keys(prefix)
                except Exception:
                    raise HTTPException(503, "Audio cleanup unavailable") from None
                if remaining:
                    raise HTTPException(503)
            job.direct_url = None
            job.audio_deleted_at = utcnow()
    with db_session() as db:
        job = _locked(db, job_id, uid)
        if job.state == "writing":
            job.report_attempts += 1
            try:
                lines = job.transcript_json
                report = ollama_llm.meeting_notes(lines, job.lang_hint or lines[0]["lang"])
                job.report_json = dict(report, transcript=lines)
                job.state = "ready"
            except Exception:
                retry = job.report_attempts < 3
                _fail(job, "server", retryable=retry)
                if retry:
                    job.next_retry_at = utcnow() + timedelta(minutes=job.report_attempts)
            log.info("job=%s state=%s duration=%s", job.id, job.state, job.duration_s)
        return _status(job)


def _resume():
    with db_session() as db:
        ids = list(db.scalars(select(Job.id).where(Job.state.in_(["transcribing", "writing"]) | (Job.next_retry_at <= utcnow()))))
    for job_id in ids:
        try:
            _advance(job_id)
        except Exception:
            log.info("job=%s state=recovering", job_id)


@asynccontextmanager
async def lifespan(_app):
    await anyio.to_thread.run_sync(_resume)
    yield


router = APIRouter(prefix=PREFIX, lifespan=lifespan)


@router.post("")
def create(body: Create, response: Response, user: User = Depends(current_user),
           idem_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=256)):
    existing = select(Job).where(Job.user_id == user.id, Job.idem_key == idem_key)
    try:
        with db_session() as db:
            job = db.scalar(existing)
            if job is not None:
                return _status(job)
            storage = "none"
            if body.source == "audio":
                storage = "r2" if r2.cloud_enabled() else "direct"
            job = Job(id=uuid4().hex, user_id=user.id, session_id=body.sessionId, idem_key=idem_key,
                      started_at=body.startedAt, duration_s=body.durationS, source=body.source,
                      lang_hint=body.langHint, state="awaitingUpload", provider=registry.configured_name(),
                      webhook_token=secrets.token_urlsafe(32), device_lines=[line.model_dump() for line in body.deviceTranscript],
                      storage=storage, part_size=DIRECT_PART if storage == "direct" else R2_PART)
            if job.source == "device":
                _save_lines(job, job.device_lines, "device")
            db.add(job)
            db.flush()
            result = _status(job)
    except IntegrityError:
        with db_session() as db:
            job = db.scalar(existing)
            if job is None:
                raise
            return _status(job)
    response.status_code = 202
    return result


@router.put("/{job_id}/audio/{index}")
def put_part(job_id: str, index: int, request: Request, sha: Hash = Header(alias="X-Part-Sha256"),
             user: User = Depends(current_user)):
    with db_session() as db:
        job = _locked(db, job_id, user.id)
        if request.headers.get("content-type", "").split(";")[0].strip().lower() not in {
                "audio/mp4", "audio/m4a", "application/octet-stream"}:
            raise HTTPException(415)
        if not 0 <= index < 10000 or (job.storage == "direct" and index != 0):
            raise HTTPException(413)
        if job.source != "audio":
            raise HTTPException(409)
        key = str(index)
        previous = job.parts_json.get(key)
        if previous is None and job.state not in ("awaitingUpload", "uploading"):
            raise HTTPException(409)
        if previous and previous != sha.lower():
            raise HTTPException(409)
        if request.headers.get("content-length", "").isdigit() and int(request.headers["content-length"]) > job.part_size:
            raise HTTPException(413)
        stream = request.stream()

        async def read_chunk():
            return await anext(stream, None)

        def checked_chunks():
            digest = hashlib.sha256()
            total = 0
            while (chunk := anyio.from_thread.run(read_chunk)) is not None:
                total += len(chunk)
                if total > job.part_size:
                    raise HTTPException(413)
                digest.update(chunk)
                if chunk:
                    yield chunk
            if not total or digest.hexdigest() != sha.lower():
                raise HTTPException(409 if previous else 422, "Part checksum mismatch")

        if previous:
            for _ in checked_chunks():
                pass
        elif job.storage == "r2":
            if not r2.cloud_enabled() or not r2.put_bytes(_prefix(job) + f"part-{index}",
                                                          b"".join(checked_chunks()), "application/octet-stream"):
                raise HTTPException(503)
        else:
            try:
                job.direct_url = _provider(job).upload(checked_chunks())
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(503, "Audio upload unavailable") from None
        if not previous:
            job.parts_json = {**job.parts_json, key: sha.lower()}
            job.state = "uploading"
        return {"index": index, "sha256": sha.lower(), "ackedParts": _acked(job)}


def _join(job, expected):
    if job.storage == "direct":
        if job.parts_json["0"] != expected:
            raise HTTPException(422, "Whole checksum mismatch")
        return
    if not r2.cloud_enabled():
        raise HTTPException(503)
    # Bound memory while joining arbitrarily cut client parts. S3 multipart
    # requires every non-final piece to be at least five MiB.
    client = r2._client()
    target = {"Bucket": r2.R2_BUCKET, "Key": _prefix(job) + "meeting.m4a"}
    upload = client.create_multipart_upload(**target, ContentType="audio/mp4")
    target["UploadId"] = upload["UploadId"]
    parts = []
    digest = hashlib.sha256()
    buffer = bytearray()
    try:
        for index in _acked(job):
            data = r2.get_bytes(_prefix(job) + f"part-{index}")
            if not data or hashlib.sha256(data).hexdigest() != job.parts_json[str(index)]:
                raise HTTPException(503)
            digest.update(data)
            buffer.extend(data)
            if len(buffer) >= R2_PART or index == len(job.parts_json) - 1:
                number = len(parts) + 1
                result = client.upload_part(**target, PartNumber=number, Body=bytes(buffer))
                parts.append({"PartNumber": number, "ETag": result["ETag"]})
                buffer.clear()
        if digest.hexdigest() != expected:
            raise HTTPException(422, "Whole checksum mismatch")
        client.complete_multipart_upload(**target, MultipartUpload={"Parts": parts})
    except BaseException:
        client.abort_multipart_upload(**target)
        raise


@router.post("/{job_id}/audio/complete")
def complete(job_id: str, body: Complete, response: Response, user: User = Depends(current_user)):
    with db_session() as db:
        job = _locked(db, job_id, user.id)
        if job.source != "audio" or _acked(job) != list(range(body.parts)):
            raise HTTPException(409)
        if job.whole_hash and job.whole_hash != body.sha256.lower():
            raise HTTPException(409)
        if job.state == "uploading":
            try:
                _join(job, body.sha256.lower())
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(503, "Audio storage unavailable") from None
            job.whole_hash = body.sha256.lower()
            if meter.charge_meeting_duration(db, user.id, job.duration_s):
                job.charged_at = utcnow()
                job.state = "transcribing"
            else:
                _fail(job, "quota")
        if job.error and job.error["reason"] == "quota":
            response.status_code = 402
            return _status(job)
    return _advance(job_id, user.id)


@router.get("/{job_id}")
def status(job_id: str, user: User = Depends(current_user)):
    return _advance(job_id, user.id)


@router.post("/{job_id}/webhook")
def webhook(job_id: str, payload: dict, token: str = Header(default="", alias="X-Meeting-Token")):
    with db_session() as db:
        job = db.get(Job, job_id)
        if not job or not hmac.compare_digest(token.encode(), job.webhook_token.encode()):
            raise HTTPException(403)
        try:
            ref = _provider(job).handle_webhook(payload)
        except (KeyError, ValueError, TypeError):
            raise HTTPException(422) from None
        if not isinstance(ref, str) or not ref:
            raise HTTPException(422)
        job = _locked(db, job_id)
        db.refresh(job)
        if job.state == "transcribing" and job.attempts and not job.provider_ref:
            # A callback can recover the reference after an interrupted submit.
            job.provider_ref = ref
        if ref != job.provider_ref:
            raise HTTPException(409)
    _advance(job_id)
    return {"ok": True}

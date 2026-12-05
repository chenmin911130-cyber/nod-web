import hashlib
import hmac
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import (DateTime, String, Text, UniqueConstraint, case, cast, delete, or_, select,
                        update)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column
from starlette.types import Receive, Scope, Send

from server import meter, ollama_llm, r2
from server.db import Base, User, db_session, engine, utcnow
from server.models import MeetingReportJob as Job
from server.secret_box import decrypt_token, encrypt_token
from server.security import current_user
from server.settings import PUBLIC_URL
from server.transcription import registry

log = logging.getLogger("nod.meeting_report")
PREFIX = "/api/meeting/reports"
R2_PART = 5 * 1024 * 1024
# With storage disabled the provider accepts one streamed object. Advertise the
# ingress limit so the client sends a complete .m4a in its first PUT.
DIRECT_PART = 32 * 1024 * 1024
STARTUP_SWEEP_TIMEOUT_S = 5
CLEANUP_LEASE_S = 120
CLEANUP_MAX_BACKOFF_S = 60 * 60
CLEANUP_MAX_BATCH = 50
CLEANUP_INLINE_BATCH = 10
CLEANUP_PURGE_BATCH = CLEANUP_MAX_BATCH
TOMBSTONE_TTL_S = 48 * 60 * 60
# A presigned upload issued just before an account delete can still land after
# it, so the meeting-audio prefix is scanned again once the presigns have expired.
PRESIGN_RESCAN_S = 3600
# Sweep budget for the default ``limit=50``: text, audio expiry, queue drain,
# Apple revokes. Smaller limits scale these shares.
SWEEP_SHARES = (15, 15, 10, 10)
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


class MeetingCleanupQueue(Base):
    """External cleanup that must outlive both the job row and the account.

    Deliberately has no foreign keys: ``delete_user_data`` removes ``users`` and
    ``meeting_report_jobs`` rows, and a pending vendor delete or R2 prefix has to
    survive that. ``target_enc`` holds the reference or prefix encrypted with
    S-02's cipher, so the queue itself is not a second copy of the data.
    """

    __tablename__ = "meeting_cleanup_queue"
    __table_args__ = (UniqueConstraint("kind", "target_hash"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    provider: Mapped[str] = mapped_column(String(32), default="")
    target_enc: Mapped[str] = mapped_column(Text)
    target_hash: Mapped[str] = mapped_column(String(64))
    job_id: Mapped[str | None] = mapped_column(String(32))
    token_hash: Mapped[str | None] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(default=0)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _ensure_cleanup_table() -> None:
    """Register the queue table regardless of which module imported ``db`` first.

    ``server/models.py`` creates its own tables for the same reason: ``init_db()``
    runs before this module has registered ``MeetingCleanupQueue``.
    """
    Base.metadata.create_all(bind=engine, tables=[MeetingCleanupQueue.__table__], checkfirst=True)


_ensure_cleanup_table()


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


def _token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _cleanup_backoff_s(attempts: int) -> int:
    """min(60 * 2**(attempts-1), 1h), clamped before the shift.

    ``attempts`` comes from the database, so a corrupt value must not build a
    giant integer here. A failing item is never dropped, only delayed.
    """
    exponent = min(max(int(attempts or 0) - 1, 0), 20)
    return min(60 * (2**exponent), CLEANUP_MAX_BACKOFF_S)


def _item_hash(kind: str, target: str, salt: str = "") -> str:
    return hashlib.sha256(f"{kind}\0{target}\0{salt}".encode("utf-8")).hexdigest()


def _enqueue(db, kind, target, *, provider="", job_id=None, token_hash=None, now=None,
             salt="", delay_s=0):
    """Queue one external cleanup and return its row id.

    Enqueueing the same item twice is a no-op and returns the row that already
    exists, so a caller can drain exactly what it queued.
    """
    if not target:
        return None
    at = now or utcnow()
    row = MeetingCleanupQueue(
        id=uuid4().hex,
        kind=kind,
        provider=provider or "",
        target_enc=encrypt_token(target),
        target_hash=_item_hash(kind, target, salt),
        job_id=job_id,
        token_hash=token_hash,
        attempts=0,
        retry_at=at + timedelta(seconds=delay_s) if delay_s else None,
        lease_until=None,
        created_at=at,
    )
    item_id = row.id
    target_hash = row.target_hash
    try:
        # A savepoint keeps the caller's transaction alive if a concurrent writer
        # queued the same item between the read and the insert.
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        return db.scalar(select(MeetingCleanupQueue.id).where(
            MeetingCleanupQueue.kind == kind,
            MeetingCleanupQueue.target_hash == target_hash,
        ))
    return item_id


def _queue_job_cleanup(db, job, now=None, *, tombstone=False):
    """Queue this job's external cleanup while its row is still locked.

    Returns the ids of the queue rows that are now this job's responsibility.
    """
    at = now or utcnow()
    item_ids = []
    if job.storage == "r2" and job.audio_deleted_at is None:
        item_ids.append(_enqueue(db, "r2_prefix", _prefix(job), job_id=job.id, now=at))
    if job.provider_ref and not job.vendor_deleted_at:
        item_ids.append(_enqueue(db, "vendor_ref", job.provider_ref, provider=job.provider,
                                 job_id=job.id, now=at))
    elif tombstone and job.source == "audio" and job.attempts and not job.provider_ref:
        # A claimed submit may still name a reference in a callback after the job
        # row is gone; the tombstone is the only durable way to delete it.
        item_ids.append(_enqueue(db, "ref_tombstone", job.id, provider=job.provider,
                                 job_id=job.id, token_hash=_token_hash(job.webhook_token), now=at))
    item_ids = [item_id for item_id in item_ids if item_id]
    if not item_ids and job.audio_deleted_at is None:
        # Nothing external to delete (a device job, or audio never submitted):
        # record it so the bounded audio sweep stops re-selecting this row.
        job.audio_deleted_at = at
    return item_ids


def _due_clause(at, immediate=()):
    """Due now, or an idempotent local retry an inline caller asked to force."""
    due = [or_(MeetingCleanupQueue.retry_at.is_(None), MeetingCleanupQueue.retry_at <= at)]
    if immediate:
        due.append(MeetingCleanupQueue.kind.in_(tuple(immediate))
                   & (MeetingCleanupQueue.attempts > 0))
    return or_(*due)


def _claim_item(item_id, at, immediate=()):
    """Claim one due item with a single guarded UPDATE; the new attempts is the token."""
    with db_session() as db:
        claimed = db.execute(
            update(MeetingCleanupQueue)
            .where(
                MeetingCleanupQueue.id == item_id,
                _due_clause(at, immediate),
                or_(MeetingCleanupQueue.lease_until.is_(None),
                    MeetingCleanupQueue.lease_until <= at),
            )
            .values(lease_until=at + timedelta(seconds=CLEANUP_LEASE_S),
                    attempts=MeetingCleanupQueue.attempts + 1)
        )
        if claimed.rowcount != 1:
            return None
        row = db.scalar(select(MeetingCleanupQueue).where(MeetingCleanupQueue.id == item_id))
        if row is None:
            return None
        return {
            "id": row.id,
            "kind": row.kind,
            "provider": row.provider,
            "target": decrypt_token(row.target_enc),
            "job_id": row.job_id,
            "attempts": int(row.attempts or 0),
        }


def _finish_item(item_id, token, ok, at):
    """Delete on success or re-schedule on failure, only while still fenced."""
    with db_session() as db:
        if ok:
            result = db.execute(delete(MeetingCleanupQueue).where(
                MeetingCleanupQueue.id == item_id,
                MeetingCleanupQueue.attempts == token,
            ))
        else:
            result = db.execute(update(MeetingCleanupQueue).where(
                MeetingCleanupQueue.id == item_id,
                MeetingCleanupQueue.attempts == token,
            ).values(retry_at=at + timedelta(seconds=_cleanup_backoff_s(token)),
                     lease_until=None))
        return result.rowcount == 1


def _audit_vendor_attempt(job_id, at):
    with db_session() as db:
        db.execute(update(Job).where(Job.id == job_id).values(
            vendor_delete_attempts=Job.vendor_delete_attempts + 1))


def _mark_job_cleaned(job_id, kind, target, at):
    """Sparse conditional update: 0 rows is fine once the account is gone."""
    with db_session() as db:
        if kind == "r2_prefix":
            db.execute(update(Job).where(
                Job.id == job_id,
                Job.audio_deleted_at.is_(None),
            ).values(audio_deleted_at=at, direct_url=None))
            return
        db.execute(update(Job).where(
            Job.id == job_id,
            Job.provider_ref == target,
            Job.vendor_deleted_at.is_(None),
        ).values(vendor_deleted_at=at, vendor_delete_retry_at=None))
        # Direct storage keeps the only copy at the provider, so its audio is
        # gone with the transcript. R2 jobs record this on the prefix item.
        db.execute(update(Job).where(
            Job.id == job_id,
            Job.storage != "r2",
            Job.audio_deleted_at.is_(None),
        ).values(audio_deleted_at=at, direct_url=None))


def _item_provider(name):
    return registry.provider(name or registry.configured_name(), "", "")


def _run_item(item, at):
    kind = item["kind"]
    target = item["target"]
    if not target:
        # Unreadable ciphertext: keep the row and retry, never drop it silently.
        return False
    try:
        if kind == "r2_prefix":
            r2.delete_prefix(target)
            if r2.list_keys(target):
                raise RuntimeError("prefix not empty")
        elif kind == "vendor_ref":
            _item_provider(item["provider"]).delete(target)
        else:
            return False
    except Exception as exc:
        log.warning("cleanup item=%s kind=%s attempts=%d err=%s",
                    item["id"], kind, item["attempts"], type(exc).__name__)
        return False
    if item["job_id"]:
        try:
            _mark_job_cleaned(item["job_id"], kind, target, at)
        except Exception as exc:
            log.warning("cleanup audit item=%s kind=%s err=%s",
                        item["id"], kind, type(exc).__name__)
    return True


def _drain_item(item_id, at, immediate=()):
    try:
        item = _claim_item(item_id, at, immediate)
    except Exception as exc:
        log.warning("cleanup claim item=%s err=%s", item_id, type(exc).__name__)
        return False
    if item is None:
        return False
    if item["kind"] == "vendor_ref" and item["job_id"]:
        try:
            _audit_vendor_attempt(item["job_id"], at)
        except Exception as exc:
            log.warning("cleanup audit item=%s kind=%s err=%s",
                        item_id, item["kind"], type(exc).__name__)
    ok = _run_item(item, at)
    try:
        finalized = _finish_item(item_id, item["attempts"], ok, at)
    except Exception as exc:
        log.warning("cleanup finalize item=%s kind=%s attempts=%d err=%s",
                    item_id, item["kind"], item["attempts"], type(exc).__name__)
        return ok
    if not finalized:
        log.warning("cleanup lease lost item=%s kind=%s attempts=%d",
                    item_id, item["kind"], item["attempts"])
    return ok


def _expire_tombstones(at, limit):
    cutoff = at - timedelta(seconds=TOMBSTONE_TTL_S)
    with db_session() as db:
        ids = list(db.scalars(select(MeetingCleanupQueue.id).where(
            MeetingCleanupQueue.kind == "ref_tombstone",
            MeetingCleanupQueue.created_at <= cutoff,
        ).limit(limit)))
    for item_id in ids:
        with db_session() as db:
            db.execute(delete(MeetingCleanupQueue).where(MeetingCleanupQueue.id == item_id))
    return len(ids)


def drain_cleanup_queue(limit=CLEANUP_INLINE_BATCH, now=None, *, job_id=None, immediate=(),
                        item_ids=None):
    """Drain due r2/vendor items. ``immediate`` retries those kinds despite backoff.

    Inline callers (poll, cancel, webhook) pass ``immediate=("r2_prefix",)``: a
    local prefix delete is idempotent and cheap, and the report cannot be written
    until R2 is confirmed empty. Vendor deletes keep their backoff everywhere, so
    an outage is never hammered.

    ``item_ids`` restricts the pass to exactly the rows a caller has just queued
    (account removal, tombstone adoption), so one account's inline drain can never
    touch another account's pending cleanup. It also skips the global tombstone
    expiry, which belongs to maintenance passes only.
    """
    at = now or utcnow()
    try:
        limit = max(0, min(int(limit), CLEANUP_MAX_BATCH))
    except (TypeError, ValueError):
        return 0
    if not limit:
        return 0
    wanted = None
    if item_ids is not None:
        wanted = [item_id for item_id in item_ids if item_id]
        if not wanted:
            return 0
    else:
        try:
            # Tombstones age out of maintenance passes, not out of a user's poll.
            _expire_tombstones(at, limit)
        except Exception as exc:
            log.warning("cleanup tombstone sweep failed err=%s", type(exc).__name__)
    due = _due_clause(at, immediate)
    where = [
        MeetingCleanupQueue.kind.in_(("r2_prefix", "vendor_ref")),
        or_(MeetingCleanupQueue.lease_until.is_(None), MeetingCleanupQueue.lease_until <= at),
        due,
    ]
    if job_id is not None:
        where.append(MeetingCleanupQueue.job_id == job_id)
    if wanted is not None:
        where.append(MeetingCleanupQueue.id.in_(tuple(wanted)))
    try:
        with db_session() as db:
            ids = list(db.scalars(
                select(MeetingCleanupQueue.id)
                .where(*where)
                .order_by(case((MeetingCleanupQueue.kind == "r2_prefix", 0),
                               (MeetingCleanupQueue.kind == "vendor_ref", 1), else_=2),
                          MeetingCleanupQueue.created_at, MeetingCleanupQueue.id)
                .limit(limit)
            ))
    except Exception as exc:
        log.warning("cleanup select failed err=%s", type(exc).__name__)
        return 0
    return sum(1 for item_id in ids if _drain_item(item_id, at, immediate))


def _plan(job):
    """Everything a provider call needs, copied out of the ORM row."""
    return {
        "state": job.state,
        "provider_ref": job.provider_ref,
        "provider": job.provider,
        "webhook_token": job.webhook_token,
        "lang_hint": job.lang_hint,
        "storage": job.storage,
        "duration_s": job.duration_s,
        "direct_url": job.direct_url,
        "prefix": _prefix(job),
        "device_lines": list(job.device_lines or []),
        "charge_expired": (
            job.charged_at is not None
            and utcnow() - job.charged_at.replace(tzinfo=timezone.utc) >= timedelta(hours=1)
        ),
    }


def _status_by_id(job_id, uid=None):
    """Read-only status snapshot; 404 when the row is gone or not owned."""
    with db_session() as db:
        job = db.get(Job, job_id)
        if job is None or (uid is not None and job.user_id != uid):
            raise HTTPException(404)
        return _status(job)


def _provider_for(plan, job_id):
    return registry.provider(plan["provider"],
                             f"{PUBLIC_URL.rstrip('/')}{PREFIX}/{job_id}/webhook",
                             plan["webhook_token"])


def _commit_lines(job_id, lines, source):
    """Commit what the provider returned, under a short lock.

    Returns a status when the job must stop here (it left ``transcribing`` while
    the provider call ran) and ``None`` when the job is now ``writing``.
    """
    with db_session() as db:
        job = _locked(db, job_id)
        if job.state != "transcribing":
            # Cancelled, expired or deleted while the vendor call ran: never overwrite.
            return _status(job)
        _save_lines(job, lines, source)
        if job.state != "writing":
            return _status(job)
    return None


def _fall_back_to_device(job_id, plan):
    return _commit_lines(job_id, plan["device_lines"], "device")


def _store_provider_ref(job_id, plan, ref):
    """Conditionally store a submitted reference; queue it when the row is gone.

    A job deleted by an account removal or cancelled while the vendor call ran
    still owns that transcript, so the reference becomes a durable queue item
    instead of being orphaned. Returns True when it was written to the job row.
    """
    item_id = None
    with db_session() as db:
        saved = db.execute(update(Job).where(
            Job.id == job_id,
            Job.state == "transcribing",
            Job.provider_ref.is_(None),
        ).values(provider_ref=ref)).rowcount
        if saved == 1:
            return True
        item_id = _enqueue(db, "vendor_ref", ref, provider=plan["provider"], job_id=job_id)
        # A tombstone exists only to wait for this reference; it is no longer needed.
        db.execute(delete(MeetingCleanupQueue).where(
            MeetingCleanupQueue.kind == "ref_tombstone",
            MeetingCleanupQueue.job_id == job_id,
        ))
    if item_id:
        # Only this reference: another account's queue rows are not ours to drain.
        drain_cleanup_queue(limit=1, item_ids=[item_id])
    return False


def _transcribe(job_id, uid, plan, submit):
    """The vendor call, outside every transaction.

    Returns a status when the caller must return here, ``None`` to continue to the
    cleanup/report phases (the job is then ``writing`` or ``failed``).
    """
    provider = _provider_for(plan, job_id)
    if not plan["provider_ref"]:
        if not submit:
            if not plan["charge_expired"]:
                return _status_by_id(job_id, uid)
            # The one-hour window elapsed without a reference: fall back to device lines.
            log.info("job=%s state=transcribing duration=%s", job_id, plan["duration_s"])
        else:
            url = (r2.presign(plan["prefix"] + "meeting.m4a", expires=3600)
                   if plan["storage"] == "r2" and r2.cloud_enabled() else plan["direct_url"])
            ref = None
            try:
                if not url:
                    raise RuntimeError("Missing audio URL")
                ref = provider.submit(url, lang_hint=plan["lang_hint"], diarize=True)
            except Exception:
                ref = None
            if ref:
                _store_provider_ref(job_id, plan, ref)
                return _status_by_id(job_id, uid)
            log.info("job=%s state=transcribing duration=%s", job_id, plan["duration_s"])
        return _fall_back_to_device(job_id, plan)
    status = None
    try:
        status = provider.fetch(plan["provider_ref"])
    except Exception:
        log.info("job=%s state=transcribing duration=%s", job_id, plan["duration_s"])
    if status is not None:
        if status.state == "completed" and status.transcript:
            lines = [{"t": u.start_ms / 1000, "text": u.text, "lang": u.lang,
                      **({"speaker": u.speaker} if u.speaker else {})} for u in status.transcript]
            return _commit_lines(job_id, lines, "cloud")
        if status.state == "pending" and not plan["charge_expired"]:
            return _status_by_id(job_id, uid)
    return _fall_back_to_device(job_id, plan)


def _advance(job_id, uid=None):
    """Drive one job forward without ever holding a row lock across external I/O.

    Every decision and every write takes the job lock for its own short
    transaction; the vendor call, the cleanup drain and the report LLM run outside
    it. A slow provider or model therefore cannot block a cancel, an ack or an
    account deletion on this job, and each write is re-validated against the
    current state so a cancelled, expired or deleted job is never overwritten.
    """
    with db_session() as db:
        job = _locked(db, job_id, uid)
        if job.state == "failed" and job.next_retry_at:
            if utcnow() >= job.next_retry_at.replace(tzinfo=timezone.utc):
                job.state, job.error, job.next_retry_at = "writing", None, None
        submit = job.state == "transcribing" and not job.provider_ref and not job.attempts
        if submit:
            # The vendor has no idempotency key. Persist the claim before the call
            # so a crash after acceptance cannot submit the same recording twice.
            job.attempts += 1
        elif job.state not in ("transcribing", "writing"):
            return _status(job)
        plan = _plan(job)
    if plan["state"] == "transcribing":
        result = _transcribe(job_id, uid, plan, submit)
        if result is not None:
            return result
    with db_session() as db:
        job = _locked(db, job_id, uid)
        if job.state != "writing":
            return _status(job)
        # Decide the cleanup and commit the queue rows before any external call.
        need_gate = job.source == "audio" and job.storage == "r2" and job.audio_deleted_at is None
        _queue_job_cleanup(db, job)
        prefix = _prefix(job) if need_gate else None
    drain_cleanup_queue(limit=CLEANUP_INLINE_BATCH, job_id=job_id, immediate=("r2_prefix",))
    if prefix is not None:
        # R2 must be confirmed empty before the report is generated.
        if not r2.cloud_enabled():
            raise HTTPException(503)
        try:
            remaining = r2.list_keys(prefix)
        except Exception:
            raise HTTPException(503, "Audio cleanup unavailable") from None
        if remaining:
            raise HTTPException(503)
    with db_session() as db:
        job = _locked(db, job_id, uid)
        if job.state != "writing":
            return _status(job)
        job.report_attempts += 1
        attempt = job.report_attempts
        lines = job.transcript_json
        lang_hint = job.lang_hint
        duration_s = job.duration_s
    report = None
    failed = False
    try:
        report = ollama_llm.meeting_notes(lines, lang_hint or lines[0]["lang"])
    except Exception:
        failed = True
    with db_session() as db:
        job = _locked(db, job_id, uid)
        if job.state != "writing":
            # Cancelled, expired or deleted while the model ran: never overwrite.
            return _status(job)
        if failed:
            retry = attempt < 3
            db.execute(update(Job).where(
                Job.id == job_id, Job.state == "writing",
            ).values(state="failed", error={"reason": "server", "retryable": retry},
                     next_retry_at=utcnow() + timedelta(minutes=attempt) if retry else None))
        else:
            db.execute(update(Job).where(
                Job.id == job_id, Job.state == "writing",
            ).values(report_json=dict(report, transcript=lines), state="ready"))
        db.expire(job)
        log.info("job=%s state=%s duration=%s", job.id, job.state, duration_s)
        return _status(job)


def sweep_expired_audio(limit=50, now=None):
    """Queue audio cleanup due at 24 hours, in every state; performs no external call."""
    at = now or utcnow()
    cutoff = at - timedelta(hours=24)
    try:
        limit = max(0, min(int(limit), CLEANUP_MAX_BATCH))
    except (TypeError, ValueError):
        return 0
    if not limit:
        return 0
    with db_session() as db:
        # A job whose cleanup is already queued is the queue's problem now; skipping
        # it here keeps a stuck item from starving every other row in the batch.
        queued = select(MeetingCleanupQueue.id).where(
            MeetingCleanupQueue.job_id == Job.id,
            MeetingCleanupQueue.kind.in_(("r2_prefix", "vendor_ref")),
        ).exists()
        ids = list(db.scalars(
            select(Job.id).where(
                # Top-level: a cancelled device job has no audio to expire, even when
                # another stage cancelled it and audio_deleted_at is still unset.
                Job.source == "audio",
                Job.audio_deleted_at.is_(None),
                ~queued,
                or_(Job.state == "cancelled", Job.created_at <= cutoff),
            ).order_by(Job.created_at, Job.id).limit(limit)
        ))
    queued = 0
    for job_id in ids:
        with db_session() as db:
            try:
                job = _locked(db, job_id)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                continue
            if job.audio_deleted_at is not None:
                continue
            if job.state in ("awaitingUpload", "uploading", "transcribing"):
                # Expired audio stops processing; the text (if any) keeps its own cap.
                job.state = "cancelled"
                job.next_retry_at = None
            _queue_job_cleanup(db, job, now=at)
            queued += 1
    return queued


def sweep_expired_text(limit=50, now=None):
    """Expire server text seven days after creation, independent of audio cleanup."""
    at = now or utcnow()
    cutoff = at - timedelta(days=7)
    try:
        limit = max(0, min(int(limit), CLEANUP_MAX_BATCH))
    except (TypeError, ValueError):
        return 0
    if not limit:
        return 0
    # The generic JSON columns can hold either SQL NULL or JSON null.
    # Comparing the text form also works with PostgreSQL's JSON type.
    with db_session() as db:
        ids = list(db.scalars(
            select(Job.id).where(Job.created_at <= cutoff, or_(
                cast(Job.device_lines, String).not_in(("null", "[]")),
                cast(Job.transcript_json, String).not_in(("null", "[]")),
                cast(Job.report_json, String).not_in(("null", "{}")),
                Job.next_retry_at.is_not(None),
            )).order_by(Job.created_at, Job.id).limit(limit)
        ))
    cleaned = 0
    for job_id in ids:
        with db_session() as db:
            try:
                job = _locked(db, job_id)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                continue
            if job.created_at.replace(tzinfo=timezone.utc) > cutoff or not (
                job.device_lines or job.transcript_json or job.report_json or job.next_retry_at
            ):
                continue
            job.device_lines = []
            job.transcript_json = None
            job.report_json = None
            job.next_retry_at = None
            if job.state == "failed":
                _fail(job, "server")  # retain a terminal response without stale error details
            elif job.state not in ("ready", "cancelled"):
                job.state = "cancelled"  # prevent late processing from restoring expired text
            cleaned += 1
    return cleaned


def _sweep_budget(limit):
    try:
        limit = max(0, min(int(limit), CLEANUP_MAX_BATCH))
    except (TypeError, ValueError):
        limit = 0
    budget = [share * limit // CLEANUP_MAX_BATCH for share in SWEEP_SHARES]
    for index in range(limit - sum(budget)):
        budget[index % len(budget)] += 1
    return tuple(budget)


def sweep_expired(limit=CLEANUP_MAX_BATCH, now=None):
    """One bounded pass over expiry and retries; a failing stage never stops the rest."""
    at = now or utcnow()
    text_n, audio_n, queue_n, apple_n = _sweep_budget(limit)
    total = 0
    stages = (
        ("text", sweep_expired_text, text_n),
        ("audio", sweep_expired_audio, audio_n),
        ("queue", drain_cleanup_queue, queue_n),
    )
    for name, stage, budget in stages:
        if not budget:
            continue
        try:
            total += stage(budget, now=at)
        except Exception as exc:
            log.warning("meeting retention stage=%s failed err=%s", name, type(exc).__name__)
    if apple_n:
        try:
            # Imported lazily: commerce imports meter, which imports this module.
            from server import commerce

            counts = commerce.retry_apple_revokes(limit=apple_n, now=at)
            total += int(counts.get("revoked", 0)) + int(counts.get("retried", 0))
        except Exception as exc:
            log.warning("meeting retention stage=apple failed err=%s", type(exc).__name__)
    return total


def purge_user_meeting_data(user_id: str, now=None) -> int:
    """Queue and drop every meeting-report row this account owns.

    Runs in its own transaction before ``delete_user_data`` removes the user row,
    so pending R2/vendor cleanup outlives the account. An inline drain is best
    effort only: this never raises, because the deletion has been decided.
    """
    at = now or utcnow()
    item_ids = []
    try:
        with db_session() as db:
            jobs = list(db.scalars(
                select(Job).where(Job.user_id == user_id).with_for_update()))
            for job in jobs:
                item_ids.extend(_queue_job_cleanup(db, job, now=at, tombstone=True))
                db.delete(job)
            item_ids.append(_enqueue(db, "r2_prefix", f"users/{user_id}/", now=at))
            audio_prefix = f"tmp/meeting-audio/{user_id}/"
            item_ids.append(_enqueue(db, "r2_prefix", audio_prefix, now=at))
            # A presigned upload issued before the delete can still land; scan the
            # audio prefix again once those presigns have expired. The salt keeps
            # this second pass from colliding with the immediate row.
            item_ids.append(_enqueue(db, "r2_prefix", audio_prefix, now=at, salt="rescan",
                                     delay_s=PRESIGN_RESCAN_S))
            db.flush()
    except Exception as exc:
        log.warning("meeting purge failed err=%s", type(exc).__name__)
        return 0
    try:
        # Exactly the rows this purge queued: another account's pending cleanup is
        # not ours to drain.
        drain_cleanup_queue(limit=CLEANUP_PURGE_BATCH, now=at, immediate=("r2_prefix",),
                            item_ids=item_ids)
    except Exception as exc:
        log.warning("meeting purge drain failed err=%s", type(exc).__name__)
    return len([item_id for item_id in item_ids if item_id])


_retention_lock = Lock()
_retention_last_started = None
_retention_running = False


async def _maybe_sweep_expired():
    global _retention_last_started, _retention_running
    with _retention_lock:
        now = monotonic()
        if _retention_running or (
            _retention_last_started is not None and now - _retention_last_started < 60
        ):
            return
        _retention_last_started = now
        _retention_running = True
    try:
        await anyio.to_thread.run_sync(sweep_expired, abandon_on_cancel=True)
    except Exception:
        log.warning("meeting report retention sweep failed")
    finally:
        with _retention_lock:
            _retention_running = False


async def _startup_sweep():
    """Run the boot sweep without letting a slow vendor delay startup."""
    with anyio.move_on_after(STARTUP_SWEEP_TIMEOUT_S):
        await _maybe_sweep_expired()


class MeetingRetentionRoute(APIRoute):
    """Report-only request hook; maintenance starts after sending the response."""

    async def handle(self, scope: Scope, receive: Receive, send: Send):
        await super().handle(scope, receive, send)
        await _maybe_sweep_expired()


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
    await _startup_sweep()
    await anyio.to_thread.run_sync(_resume)
    yield


router = APIRouter(prefix=PREFIX, lifespan=lifespan, route_class=MeetingRetentionRoute)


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


@router.post("/{job_id}/ack")
def acknowledge(job_id: str, user: User = Depends(current_user)):
    with db_session() as db:
        job = _locked(db, job_id, user.id)
        if job.state != "ready":
            raise HTTPException(409, "Report is not ready")
        # Keep the terminal state and the metering row, but no content.
        # A repeated ACK stays successful and polling cannot rewrite the report.
        job.device_lines = []
        job.transcript_json = None
        job.report_json = None
    return {"ok": True}


@router.delete("/{job_id}")
def cancel(job_id: str, user: User = Depends(current_user)):
    # Commit the cancellation, the cleared text and the cleanup queue before
    # attempting any external call; a timeout must not let polling or a late
    # callback revive the job.
    with db_session() as db:
        job = _locked(db, job_id, user.id)
        job.state = "cancelled"
        job.device_lines = []
        job.transcript_json = None
        job.report_json = None
        job.transcript_source = None
        job.error = None
        job.next_retry_at = None
        job.parts_json = {}
        job.whole_hash = None
        _queue_job_cleanup(db, job)
    # Best effort: the queue rows are already durable, so a failing drain is not
    # an error for the caller. Repeating the DELETE drains again.
    drain_cleanup_queue(limit=CLEANUP_INLINE_BATCH, job_id=job_id, immediate=("r2_prefix",))
    return {"ok": True}


def _find_tombstone(db, job_id):
    return db.scalar(select(MeetingCleanupQueue).where(
        MeetingCleanupQueue.kind == "ref_tombstone",
        MeetingCleanupQueue.job_id == job_id,
    ).order_by(MeetingCleanupQueue.created_at.desc()).limit(1))


def _handle_webhook(provider_name, payload):
    try:
        ref = _item_provider(provider_name).handle_webhook(payload)
    except (KeyError, ValueError, TypeError):
        raise HTTPException(422) from None
    if not isinstance(ref, str) or not ref:
        raise HTTPException(422)
    return ref


def _tombstone_webhook(job_id, payload, token):
    with db_session() as db:
        tombstone = _find_tombstone(db, job_id)
        if tombstone is None:
            raise HTTPException(404)
        if not hmac.compare_digest(_token_hash(token), tombstone.token_hash or ""):
            raise HTTPException(403)
        provider_name = tombstone.provider
    ref = _handle_webhook(provider_name, payload)
    with db_session() as db:
        current = _find_tombstone(db, job_id)
        if current is None:
            raise HTTPException(404)
        item_id = _enqueue(db, "vendor_ref", ref, provider=current.provider)
        db.delete(current)
    if item_id:
        # Only the item adopted from this tombstone.
        drain_cleanup_queue(limit=1, item_ids=[item_id])
    return {"ok": True}


@router.post("/{job_id}/webhook")
def webhook(job_id: str, payload: dict, token: str = Header(default="", alias="X-Meeting-Token")):
    with db_session() as db:
        job = db.get(Job, job_id)
        provider_name = ""
        if job is not None:
            job = _locked(db, job_id)
            if not hmac.compare_digest(token.encode(), job.webhook_token.encode()):
                raise HTTPException(403)
            provider_name = job.provider
    if job is None:
        # The row is gone (account removal): the tombstone is the only link
        # between a late reference and a queue item that can delete it.
        return _tombstone_webhook(job_id, payload, token)
    ref = _handle_webhook(provider_name, payload)
    cancelled = False
    with db_session() as db:
        try:
            job = _locked(db, job_id)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            job = None
        else:
            db.refresh(job)
            cancelled = job.state == "cancelled"
            if job.source == "audio" and job.attempts and not job.provider_ref:
                # An interrupted submit may only reveal its reference via callback.
                if job.state == "transcribing" or cancelled:
                    job.provider_ref = ref
            if ref != job.provider_ref:
                raise HTTPException(409)
            if cancelled:
                _queue_job_cleanup(db, job)
    if job is None:
        # The account removal committed between the two transactions above.
        return _tombstone_webhook(job_id, payload, token)
    if cancelled:
        # The reference is committed; the queue owns retrying its deletion.
        drain_cleanup_queue(limit=CLEANUP_INLINE_BATCH, job_id=job_id, immediate=("r2_prefix",))
        return {"ok": True}
    _advance(job_id)
    return {"ok": True}

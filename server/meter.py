from __future__ import annotations

import json

from datetime import datetime, timedelta, timezone

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError

from server.db import Feedback, GlobalDay, HistoryItem, QuotaZone, RecordingCharge, UsageDay, UsageSession, User, db_session, utcnow
from server.security import new_id
from server.settings import (
    DAILY_STT_SECONDS,
    GLOBAL_DAILY_BUDGET_USD,
    HISTORY_RETENTION_DAYS,
    LLM_USD_PER_1K_IN,
    LLM_USD_PER_1K_OUT,
    PLANS,
    QUOTA_DISABLED,
    STT_USD_PER_MINUTE,
)


def _zone(tz: str | None):
    """The client's IANA zone (``Pacific/Auckland``), or UTC when absent/invalid."""
    name = (tz or "").strip()
    if not name or len(name) > 64:
        return timezone.utc
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:
        return timezone.utc


def _day(tz: str | None = None) -> str:
    """Quota day key. Native clients send their zone so the free daily minutes
    reset at the user's local midnight; everything else stays on UTC."""
    return datetime.now(_zone(tz)).strftime("%Y-%m-%d")


def _valid_zone_name(tz: str | None) -> str:
    """A client-declared zone as a storable IANA name, or "" when unusable."""
    name = (tz or "").strip()[:64]
    if not name:
        return ""
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(name)
    except Exception:
        return ""
    return name


def _charge_within_a_day(user_id: str) -> bool:
    """True when this account was charged in the last 24 h. A zone change is only
    a real move (not a second allowance) when nothing was charged that recently."""
    with db_session() as db:
        last = db.execute(
            select(func.max(RecordingCharge.created_at)).where(RecordingCharge.user_id == user_id)
        ).scalar()
    if last is None:
        return False
    if last.tzinfo is None:  # SQLite hands back a naive UTC datetime
        last = last.replace(tzinfo=timezone.utc)
    return last > utcnow() - timedelta(hours=24)


def resolve_quota_zone(user_id: str, tz: str | None = None) -> str:
    """The IANA zone that owns this account's quota day ("" means UTC).

    F1: the zone is anchored to the account, so charging and the `/api/me`
    snapshot always agree on one day. The first declared zone wins; a later,
    different zone is adopted only when the account has not been charged for
    24 h — a real move, not a client shopping for a fresh daily allowance.
    """
    declared = _valid_zone_name(tz)
    if not user_id:
        return declared
    with db_session() as db:
        row = db.get(QuotaZone, user_id)
        if row is None:
            sp = db.begin_nested()
            try:
                db.add(QuotaZone(user_id=user_id, tz=declared))
                sp.commit()
                return declared
            except IntegrityError:
                # A concurrent ask anchored first; agree with it rather than both.
                sp.rollback()
                row = db.get(QuotaZone, user_id)
                return (row.tz or "").strip() if row else declared
        stored = (row.tz or "").strip()
        if stored == declared:
            return stored
        if not declared:
            # No declaration is not a move: a caller without X-Nod-TZ (the admin
            # console, a web login, server-side metering) must not re-anchor the
            # account to UTC and shorten or extend its current day.
            return stored
        if _charge_within_a_day(user_id):
            return stored
        row.tz = declared
        row.updated_at = utcnow()
        return declared


def _dump_sources(sources: dict | None) -> str:
    """#182: store the sources payload bounded; anything unusable becomes "".

    The bound lives in `think.bounded_sources_json`, which bounds the fields and
    then whole entries — cutting the serialized string (as this did at 8000 chars)
    left invalid JSON behind, and the reader then saw no sources at all: a legitimate
    five-source payload with long URLs was long enough to lose every one of them.
    """
    from server import think

    return think.bounded_sources_json(sources)


def _parse_sources(raw: str | None) -> dict | None:
    """The stored sources payload, or None for a row that has none (old records)."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _iso_utc(dt: datetime | None) -> str | None:
    """Serialize a stored UTC datetime as a tz-aware ISO string ending in Z.

    SQLite can hand back a naive datetime (no tzinfo). We always write UTC via
    utcnow(), so a naive value is assumed UTC and stamped with Z. That keeps the
    client from mis-reading an offset-less string as a local time.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _month_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def plan_of(user: User) -> dict:
    pid = user.plan if user.plan in PLANS else "free"
    if user.subscription_status in ("canceled", "unpaid", "incomplete_expired"):
        pid = "free"
    return PLANS[pid]


def stt_limit_seconds(user: User) -> int | None:
    """Monthly transcription cap in seconds. None means unlimited."""
    if QUOTA_DISABLED:
        return None
    raw = getattr(user, "stt_limit_seconds", None)
    if raw is not None:
        return max(0, int(raw))
    return int(plan_of(user)["stt_seconds"])


def _cost_stt(seconds: float) -> float:
    return (seconds / 60.0) * STT_USD_PER_MINUTE


def _cost_llm(inp: int, out: int) -> float:
    return (inp / 1000.0) * LLM_USD_PER_1K_IN + (out / 1000.0) * LLM_USD_PER_1K_OUT


def usage_snapshot(user_id: str, tz: str | None = None, ignore_daily_stt: bool = False) -> dict:
    """`ignore_daily_stt` lets an already-charged recording's report through when the
    daily minutes are used up; every other limit still applies."""
    with db_session() as db:
        user = db.get(User, user_id)
        if user is None:
            return {"ok": False, "reason": "no_user"}
        # The anchored zone, not the one this request happens to declare (F1).
        day = _day(resolve_quota_zone(user_id, tz))
        plan = plan_of(user)
        start = _month_start()
        stt = (
            db.execute(
                select(func.coalesce(func.sum(UsageSession.stt_seconds), 0)).where(
                    UsageSession.user_id == user_id,
                    UsageSession.started_at >= start,
                )
            ).scalar()
            or 0
        )
        inp = (
            db.execute(
                select(func.coalesce(func.sum(UsageSession.llm_input_tokens), 0)).where(
                    UsageSession.user_id == user_id,
                    UsageSession.started_at >= start,
                )
            ).scalar()
            or 0
        )
        out = (
            db.execute(
                select(func.coalesce(func.sum(UsageSession.llm_output_tokens), 0)).where(
                    UsageSession.user_id == user_id,
                    UsageSession.started_at >= start,
                )
            ).scalar()
            or 0
        )
        # Monthly session cap counts only sessions the user pressed Save on
        # (kept=True). Every Listen inserts a kept=False row, so counting all
        # rows locked testers out at 60 while History showed a handful — and
        # gave them nothing to delete. A saved session later removed from
        # History (kept=True + discarded_at) still counts, so "Save then
        # delete" can't erode the cap. stt_seconds above sums every row.
        sessions = (
            db.execute(
                select(func.count()).select_from(UsageSession).where(
                    UsageSession.user_id == user_id,
                    UsageSession.started_at >= start,
                    UsageSession.kept.is_(True),
                )
            ).scalar()
            or 0
        )
        day_row = db.execute(select(UsageDay).where(UsageDay.user_id == user_id, UsageDay.day == day)).scalar_one_or_none()
        glob = db.get(GlobalDay, _day())
        tokens = int(inp) + int(out)
        daily_cost = float(day_row.cost_usd) if day_row else 0.0
        daily_stt = float(day_row.stt_seconds) if day_row else 0.0
        global_cost = float(glob.cost_usd) if glob else 0.0
        reason = ""
        ok = True
        cap = stt_limit_seconds(user)
        daily_stt_limit = None if QUOTA_DISABLED else DAILY_STT_SECONDS
        if cap is not None and float(stt) >= cap:
            ok, reason = False, "stt"
        if not QUOTA_DISABLED:
            if ok and daily_stt_limit is not None and not ignore_daily_stt and daily_stt >= daily_stt_limit:
                ok, reason = False, "daily_stt"
            if ok and tokens >= plan["llm_tokens"]:
                ok, reason = False, "llm"
            if ok and sessions >= plan["sessions"]:
                ok, reason = False, "sessions"
            if daily_cost >= plan["daily_cost_usd"]:
                ok, reason = False, "daily"
            if global_cost >= GLOBAL_DAILY_BUDGET_USD:
                ok, reason = False, "global"
        return {
            "ok": ok,
            "reason": reason,
            "quota_disabled": QUOTA_DISABLED,
            "plan": plan["id"],
            "plan_name": plan["name"],
            "stt_seconds": round(float(stt), 2),
            "stt_limit": cap if cap is not None else plan["stt_seconds"],
            "stt_limit_seconds": cap,
            "daily_stt_seconds": round(daily_stt, 2),
            "daily_stt_limit": daily_stt_limit or 0,
            "llm_tokens": tokens,
            "llm_limit": plan["llm_tokens"],
            "sessions": int(sessions),
            "session_limit": plan["sessions"],
            "daily_cost_usd": round(daily_cost, 4),
            "daily_cost_limit": plan["daily_cost_usd"],
            "global_cost_usd": round(global_cost, 4),
            "global_cost_limit": GLOBAL_DAILY_BUDGET_USD,
            "consent": bool(user.recording_consent_at),
        }


def has_recording_consent(user_id: str) -> bool:
    with db_session() as db:
        user = db.get(User, user_id)
        return bool(user and user.recording_consent_at and user.deleted_at is None)


def can_start_session(user_id: str, tz: str | None = None, ignore_daily_stt: bool = False) -> tuple[bool, dict]:
    snap = usage_snapshot(user_id, tz, ignore_daily_stt)
    return bool(snap.get("ok")), snap


def open_usage_session(
    user_id: str, mode: str, scene: str = "", tz: str | None = None, ignore_daily_stt: bool = False
) -> tuple[str | None, dict]:
    from server.history_fmt import normalize_scene, scene_label

    ok, snap = can_start_session(user_id, tz, ignore_daily_stt)
    if not ok:
        return None, snap
    sid = new_id()
    scene = normalize_scene(mode, scene)
    with db_session() as db:
        db.add(
            UsageSession(
                id=sid,
                user_id=user_id,
                mode=mode or "interview",
                scene=scene,
                title=f"{scene_label(scene)}",
                kept=False,
            )
        )
    snap = usage_snapshot(user_id, tz, ignore_daily_stt)
    snap["session_id"] = sid
    return sid, snap


def close_usage_session(session_id: str | None) -> None:
    if not session_id:
        return
    with db_session() as db:
        row = db.get(UsageSession, session_id)
        if row and row.ended_at is None:
            row.ended_at = utcnow()


def is_session_kept(session_id: str | None) -> bool:
    if not session_id:
        return False
    with db_session() as db:
        row = db.get(UsageSession, session_id)
        return bool(row and row.kept)


def session_has_history(session_id: str | None) -> bool:
    """True when the session already captured at least one HistoryItem.

    A meeting session that produced content and was never saved should be
    recoverable on reconnect, not discarded at close.
    """
    if not session_id:
        return False
    with db_session() as db:
        return (
            db.execute(
                select(HistoryItem.id).where(HistoryItem.session_id == session_id).limit(1)
            ).scalar_one_or_none()
            is not None
        )


def keep_usage_session(
    user_id: str,
    session_id: str,
    keep_content: bool = True,
    keep_audio: bool = True,
) -> None:
    if not user_id or not session_id:
        return
    if not keep_content and not keep_audio:
        discard_usage_session(user_id, session_id)
        return
    from server.r2 import delete_prefix

    with db_session() as db:
        row = db.get(UsageSession, session_id)
        if not row or row.user_id != user_id:
            return
        row.kept = True
        mode = row.mode or ""
        if not keep_audio:
            delete_prefix(f"users/{user_id}/sessions/{session_id}/audio/")
            row.audio_key = ""
        if not keep_content:
            db.execute(delete(HistoryItem).where(HistoryItem.session_id == session_id))
            if row.notes_key:
                delete_prefix(f"users/{user_id}/sessions/{session_id}/")
            row.notes_key = ""
    if keep_content and mode != "translate":
        from server.history_title import schedule_history_title

        schedule_history_title(user_id, session_id)


def discard_usage_session(user_id: str | None, session_id: str | None) -> None:
    if not user_id or not session_id:
        return
    from server.r2 import delete_prefix

    delete_prefix(f"users/{user_id}/sessions/{session_id}/")
    with db_session() as db:
        row = db.get(UsageSession, session_id)
        if not row or row.user_id != user_id:
            return
        db.execute(delete(HistoryItem).where(HistoryItem.session_id == session_id))
        # Keep the UsageSession row so the monthly quota (stt_seconds + sessions,
        # summed in usage_snapshot) still counts it; mark discarded instead of
        # deleting it, so a "Don't save" can't erode the user's cap.
        row.discarded_at = utcnow()


def delete_history_session(user_id: str, session_id: str) -> bool:
    if not user_id or not session_id:
        return False
    with db_session() as db:
        row = db.get(UsageSession, session_id)
        if not row or row.user_id != user_id:
            return False
    discard_usage_session(user_id, session_id)
    return True


def history_retention_cutoff(now: datetime | None = None) -> datetime:
    return (now or utcnow()) - timedelta(days=HISTORY_RETENTION_DAYS)


def purge_expired_history(user_id: str) -> None:
    if not user_id:
        return
    cutoff = history_retention_cutoff()
    # Pending (recoverable) sessions are only offered for a short window:
    # a session closed >24h ago that was never saved is stale — discard it
    # so a dangling "Save this session?" can't resurface much later.
    cutoff_pending = utcnow() - timedelta(hours=24)
    with db_session() as db:
        expired = db.execute(
            select(UsageSession.id).where(
                UsageSession.user_id == user_id,
                UsageSession.started_at < cutoff,
            )
        ).scalars().all()
        stale_pending = db.execute(
            select(UsageSession.id).where(
                UsageSession.user_id == user_id,
                UsageSession.kept.is_(False),
                UsageSession.ended_at.isnot(None),
                UsageSession.discarded_at.is_(None),
                UsageSession.ended_at < cutoff_pending,
            )
        ).scalars().all()
    for session_id in set(expired) | set(stale_pending):
        discard_usage_session(user_id, session_id)


def _ensure_row(db, build, exists) -> None:
    """Insert a counter row, tolerating a concurrent insert of the same key.

    A SAVEPOINT keeps the losing race from poisoning the caller's transaction.
    """
    if exists():
        return
    sp = db.begin_nested()
    try:
        db.add(build())
        sp.commit()
    except IntegrityError:
        sp.rollback()


def _bump(db, user_id: str, stt: float, inp: int, out: int, cost: float) -> None:
    day = _day()
    _ensure_row(
        db,
        lambda: UsageDay(user_id=user_id, day=day),
        lambda: db.execute(
            select(UsageDay.id).where(UsageDay.user_id == user_id, UsageDay.day == day)
        ).scalar_one_or_none()
        is not None,
    )
    # Arithmetic stays in SQL: read-modify-write in Python loses increments
    # when two sessions meter the same day at once.
    db.execute(
        update(UsageDay)
        .where(UsageDay.user_id == user_id, UsageDay.day == day)
        .values(
            stt_seconds=UsageDay.stt_seconds + stt,
            llm_tokens=UsageDay.llm_tokens + inp + out,
            cost_usd=UsageDay.cost_usd + cost,
            request_count=UsageDay.request_count + 1,
        )
    )
    _ensure_row(db, lambda: GlobalDay(day=day), lambda: db.get(GlobalDay, day) is not None)
    db.execute(
        update(GlobalDay)
        .where(GlobalDay.day == day)
        .values(
            stt_seconds=GlobalDay.stt_seconds + stt,
            llm_tokens=GlobalDay.llm_tokens + inp + out,
            cost_usd=GlobalDay.cost_usd + cost,
        )
    )


# A single recording can never be charged more than this (matches the 8 h audio cap).
MAX_RECORDING_CHARGE_SECONDS = 8 * 3600


class _ChargeRefused(Exception):
    """The conditional UsageDay update found the day full: roll the charge row back."""


def charge_recording(user_id: str, record_id: str, seconds: float, tz: str | None = None) -> tuple[bool, dict]:
    """Charge one native (on-device transcribed) recording against today's free minutes.

    Called when the app asks for that recording's report, which is the server-side
    cost. Idempotent per (user_id, record_id): a retry of an already-charged report is
    allowed and never charges again. A new recording is refused only when today's
    minutes are already used up; otherwise it is charged up to the remaining minutes
    (the report for a recording that crosses the limit still gets written).
    """
    record_id = (record_id or "").strip()[:64]
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds != seconds or seconds < 0:  # NaN / negative
        seconds = 0.0
    seconds = min(seconds, float(MAX_RECORDING_CHARGE_SECONDS))
    zone = resolve_quota_zone(user_id, tz)
    day = _day(zone)
    if not record_id:
        return True, usage_snapshot(user_id, zone)
    with db_session() as db:
        already = db.execute(
            select(RecordingCharge.id).where(
                RecordingCharge.user_id == user_id, RecordingCharge.record_id == record_id
            )
        ).scalar_one_or_none()
    if already is not None:
        return True, usage_snapshot(user_id, zone)
    snap = usage_snapshot(user_id, zone)
    if QUOTA_DISABLED:
        return True, snap
    # F5: every other limit is checked BEFORE anything is written, so a report that
    # is about to be refused for a monthly / global limit never leaves a charge.
    other = usage_snapshot(user_id, zone, ignore_daily_stt=True)
    if not other.get("ok"):
        return False, other
    # R1-1: the cap is applied by the UPDATE below against the stored value, not
    # against the rounded figure the snapshot reports — 1000.004 s used must still
    # let the recording that crosses the limit through, charged to exactly 5400.
    limit = float(DAILY_STT_SECONDS)
    utc_day = _day()
    try:
        with db_session() as db:
            row = select(UsageDay.id).where(UsageDay.user_id == user_id, UsageDay.day == day)
            _ensure_row(db, lambda: UsageDay(user_id=user_id, day=day), lambda: db.scalar(row) is not None)
            # The row is inserted (seconds so far 0) before the decrement so the unique
            # constraint still arbitrates a concurrent ask for the same recording; the
            # seconds it carries are corrected below to what was actually charged.
            charge = RecordingCharge(user_id=user_id, record_id=record_id, day=day, seconds=0.0)
            db.add(charge)
            db.flush()
            before = float(
                db.scalar(select(UsageDay.stt_seconds).where(UsageDay.user_id == user_id, UsageDay.day == day))
                or 0.0
            )
            # F4 + R1-1: one statement enforces the cap (`stt_seconds < limit`) and
            # computes the capped total in SQL, so neither a stale read nor a
            # fractional remainder can overshoot or spuriously refuse.
            taken = db.execute(
                update(UsageDay)
                .where(
                    UsageDay.user_id == user_id,
                    UsageDay.day == day,
                    UsageDay.stt_seconds < limit,
                )
                .values(
                    stt_seconds=case(
                        (
                            UsageDay.stt_seconds + seconds <= limit,
                            UsageDay.stt_seconds + seconds,
                        ),
                        else_=limit,
                    )
                )
                .returning(UsageDay.stt_seconds)
            )
            total = taken.scalar_one_or_none()
            if total is None:
                raise _ChargeRefused
            charged = min(seconds, max(0.0, float(total) - before))
            charge.seconds = charged
            # The operator view counts App recordings too (UTC day, like every other
            # GlobalDay counter).
            _ensure_row(db, lambda: GlobalDay(day=utc_day), lambda: db.get(GlobalDay, utc_day) is not None)
            db.execute(
                update(GlobalDay)
                .where(GlobalDay.day == utc_day)
                .values(stt_seconds=GlobalDay.stt_seconds + charged)
            )
    except IntegrityError:
        # A concurrent ask for the same recording won the insert: already charged.
        pass
    except _ChargeRefused:
        # The rollback removed this ask's RecordingCharge: nothing was charged, so
        # the recording is refused exactly like a day that was already full.
        snap = usage_snapshot(user_id, zone)
        return False, {**snap, "ok": False, "reason": "daily_stt"}
    return True, usage_snapshot(user_id, zone)


def consume_stt(user_id: str, seconds: float, session_id: str | None) -> tuple[bool, dict]:
    snap = usage_snapshot(user_id)
    if not snap.get("ok"):
        return False, snap
    cost = _cost_stt(seconds)
    with db_session() as db:
        if session_id:
            db.execute(
                update(UsageSession)
                .where(UsageSession.id == session_id)
                .values(
                    stt_seconds=UsageSession.stt_seconds + seconds,
                    estimated_cost_usd=UsageSession.estimated_cost_usd + cost,
                )
            )
        _bump(db, user_id, seconds, 0, 0, cost)
    snap = usage_snapshot(user_id)
    return bool(snap.get("ok")), snap


def check_can_generate(user_id: str) -> tuple[bool, dict]:
    snap = usage_snapshot(user_id)
    return bool(snap.get("ok")), snap


def consume_llm(
    user_id: str,
    session_id: str | None,
    inp: int,
    out: int,
) -> tuple[bool, dict]:
    cost = _cost_llm(inp, out)
    with db_session() as db:
        if session_id:
            db.execute(
                update(UsageSession)
                .where(UsageSession.id == session_id)
                .values(
                    llm_input_tokens=UsageSession.llm_input_tokens + inp,
                    llm_output_tokens=UsageSession.llm_output_tokens + out,
                    estimated_cost_usd=UsageSession.estimated_cost_usd + cost,
                )
            )
        _bump(db, user_id, 0, inp, out, cost)
    snap = usage_snapshot(user_id)
    return bool(snap.get("ok")), snap


def save_history(
    user_id: str,
    session_id: str | None,
    kind: str,
    text: str,
    qid: str = "",
    speaker: str = "",
    sources: dict | None = None,
) -> None:
    if not session_id or not (text or "").strip():
        return
    with db_session() as db:
        db.add(
            HistoryItem(
                id=new_id(),
                user_id=user_id,
                session_id=session_id,
                kind=kind,
                qid=qid,
                text=text[:20000],
                speaker=(speaker or "")[:64],
                # #182: only a Think answer carries sources; every other row keeps "".
                sources=_dump_sources(sources),
            )
        )
        row = db.get(UsageSession, session_id)
        if row and kind in ("question", "transcript") and not row.title.startswith("Q ·"):
            from server.history_title import should_overwrite_title, title_source_of

            if should_overwrite_title(title_source_of(row)):
                preview = text.strip().split("\n")[0][:80]
                if preview:
                    row.title = preview
                    row.title_source = "preview"


def update_history_text(user_id: str, session_id: str | None, qid: str, text: str, kind: str = "transcript", speaker: str = "") -> None:
    """Update an existing history row (same user/session/kind/qid), or insert one.

    Used by the meeting continuation path so an extended line's transcript text is
    replaced in place (not doubled), and so a re-translated line overwrites its
    stale translation instead of stacking a second row (issue #29).
    """
    if not session_id or not qid or not (text or "").strip():
        return
    with db_session() as db:
        row = db.execute(
            select(HistoryItem).where(
                HistoryItem.user_id == user_id,
                HistoryItem.session_id == session_id,
                HistoryItem.kind == kind,
                HistoryItem.qid == qid,
            )
        ).scalars().first()
        if row:
            row.text = text[:20000]
            if speaker:
                row.speaker = (speaker or "")[:64]
            return
        db.add(
            HistoryItem(
                id=new_id(),
                user_id=user_id,
                session_id=session_id,
                kind=kind,
                qid=qid,
                text=text[:20000],
                speaker=(speaker or "")[:64],
            )
        )


def _session_entry(db, s) -> dict:
    items = db.execute(
        select(HistoryItem)
        .where(HistoryItem.session_id == s.id)
        .order_by(HistoryItem.created_at.asc())
        .limit(2001)
    ).scalars().all()
    # The 80-item ceiling masked long meetings; raise to 2000 and surface the
    # tail-drop so the client can signal "some lines were omitted".
    truncated = len(items) > 2000
    items = items[:2000]
    from server.history_fmt import normalize_scene, session_copy_text

    scene = normalize_scene(s.mode, getattr(s, "scene", "") or "")
    item_rows = [
        {
            "kind": i.kind,
            "text": i.text,
            "at": _iso_utc(i.created_at),
            "qid": i.qid,
            "speaker": i.speaker or "",
            # #182: None for every record written before sources existed.
            "sources": _parse_sources(getattr(i, "sources", "")),
        }
        for i in items
    ]
    return {
        "id": s.id,
        "mode": s.mode,
        "scene": scene,
        "title": s.title,
        "started_at": _iso_utc(s.started_at),
        "ended_at": _iso_utc(s.ended_at),
        "stt_seconds": round(s.stt_seconds, 2),
        "llm_tokens": s.llm_input_tokens + s.llm_output_tokens,
        "cost_usd": round(s.estimated_cost_usd, 4),
        "items": item_rows,
        "items_truncated": truncated,
        "copy_text": session_copy_text(s.title, s.mode, scene, item_rows),
        "files": [],
    }


def list_history(user_id: str, limit: int = 40) -> list[dict]:
    purge_expired_history(user_id)
    with db_session() as db:
        sessions = db.execute(
            select(UsageSession)
            .where(UsageSession.user_id == user_id, UsageSession.kept.is_(True), UsageSession.discarded_at.is_(None))
            .order_by(UsageSession.started_at.desc())
            .limit(limit)
        ).scalars().all()
        out: list[dict] = []
        file_refs: list[tuple] = []
        for s in sessions:
            from server.history_fmt import normalize_scene

            scene = normalize_scene(s.mode, getattr(s, "scene", "") or "")
            out.append(_session_entry(db, s))
            file_refs.append((s.id, s.mode, scene, s.started_at, s.audio_key or "", s.notes_key or ""))
    for entry, (sid, mode, scene, started, audio_key, notes_key) in zip(out, file_refs):
        entry["files"] = _session_files(sid, audio_key, notes_key, mode, scene, started)
    return out


# #196: modes whose sessions have no Save concept must never become a pending
# "unsaved" restore target. Translate records audio + translation but never keeps
# a History session, so returning one here made the client show it as Unsaved in
# History and offer Save for it once the user switched back to Meeting. Every
# other mode (meeting / lecture / interview, plus legacy NULL) stays eligible, so
# a newer Translate session can no longer mask an older recoverable Meeting.
NOT_PENDING_MODES = ("translate",)


def saveable_mode(mode: str | None) -> bool:
    """True when a session opened in this mode can be saved to History (#196).

    One definition of "this mode has no Save concept", shared by the pending
    query's filter (NOT_PENDING_MODES) and the server-side `save_prompt`.
    """
    return (mode or "").strip().lower() not in NOT_PENDING_MODES


def list_pending_history(user_id: str) -> list[dict]:
    """Recoverable, never-saved sessions with content: kept=False + ended + not discarded.

    A meeting session that produced HistoryItems and closed without a Save is
    offered once on the next connect. Only the newest such session is returned
    (max 1 per user). Same shape as list_history so the client reuses its row.

    The mode filter runs BEFORE the limit: a session in a mode that cannot be
    saved is skipped, not returned (see NOT_PENDING_MODES).
    """
    if not user_id:
        return []
    with db_session() as db:
        sid = db.execute(
            select(UsageSession.id)
            .where(
                UsageSession.user_id == user_id,
                UsageSession.kept.is_(False),
                UsageSession.ended_at.isnot(None),
                UsageSession.discarded_at.is_(None),
                func.coalesce(UsageSession.mode, "").notin_(NOT_PENDING_MODES),
            )
            .order_by(UsageSession.started_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if not sid:
            return []
        s = db.get(UsageSession, sid)
        if not s:
            return []
        entry = _session_entry(db, s)
    entry["files"] = _session_files(s.id, s.audio_key or "", s.notes_key or "", s.mode, getattr(s, "scene", "") or "", s.started_at)
    return [entry]


def _session_files(
    session_id: str,
    audio_key: str,
    notes_key: str,
    mode: str = "",
    scene: str = "",
    started_at=None,
) -> list[dict]:
    from urllib.parse import quote

    from server.history_fmt import session_download_name
    from server.r2 import list_keys

    files = []
    key = audio_key or ""
    if key.endswith("/"):
        for item in list_keys(key):
            part = item.rsplit("/", 1)[-1]
            if not part:
                continue
            name = session_download_name(mode, scene, started_at, part_name=part)
            files.append({"kind": "audio", "name": name, "href": f"/api/account/files/{session_id}/audio?part={quote(part)}&filename={quote(name)}"})
    elif key:
        name = session_download_name(mode, scene, started_at)
        files.append({"kind": "audio", "name": name, "href": f"/api/account/files/{session_id}/audio?filename={quote(name)}"})
    pdf_name = session_download_name(mode, scene, started_at, kind="pdf")
    files.insert(0, {"kind": "pdf", "name": pdf_name, "href": ""})
    return files


def set_session_file(session_id: str, *, audio_key: str | None = None, notes_key: str | None = None) -> None:
    with db_session() as db:
        row = db.get(UsageSession, session_id)
        if not row:
            return
        if audio_key:
            row.audio_key = audio_key
        if notes_key:
            row.notes_key = notes_key


def session_file_key(user_id: str, session_id: str, kind: str, part: str | None = None) -> str:
    from server.r2 import list_keys

    with db_session() as db:
        row = db.get(UsageSession, session_id)
        if not row or row.user_id != user_id:
            return ""
        key = row.audio_key if kind == "audio" else row.notes_key if kind == "notes" else ""
    if not key:
        return ""
    if kind == "audio" and key.endswith("/"):
        keys = list_keys(key)
        if part:
            safe = part.replace("\\", "/").split("/")[-1]
            return next((item for item in keys if item.rsplit("/", 1)[-1] == safe), "")
        return keys[0] if keys else ""
    return key


def session_file_url(user_id: str, session_id: str, kind: str, part: str | None = None, filename: str = "") -> str:
    from server.history_fmt import session_download_name
    from server.r2 import presign

    with db_session() as db:
        row = db.get(UsageSession, session_id)
        if not row or row.user_id != user_id:
            return ""
        mode = row.mode
        scene = getattr(row, "scene", "") or ""
        started = row.started_at
    key = session_file_key(user_id, session_id, kind, part)
    if not key:
        return ""
    if not filename:
        part_name = part or (key.rsplit("/", 1)[-1] if kind == "audio" else None)
        filename = session_download_name(mode, scene, started, kind=kind, part_name=part_name)
    return presign(key, filename=filename)


def write_session_notes(user_id: str, session_id: str) -> None:
    from server.r2 import enabled, put_bytes

    if not enabled() or not session_id:
        return
    with db_session() as db:
        session = db.get(UsageSession, session_id)
        if not session or session.user_id != user_id:
            return
        items = db.execute(
            select(HistoryItem)
            .where(HistoryItem.session_id == session_id)
            .order_by(HistoryItem.created_at.asc())
            .limit(400)
        ).scalars().all()
        title = session.title or "Nodpilot session"
        mode = session.mode
        started = session.started_at.isoformat() if session.started_at else ""
    lines = [f"# {title}", "", f"Mode: {mode}", f"Started: {started}", ""]
    for item in items:
        label = (item.kind or "note").upper()
        lines.append(f"## {label}")
        lines.append(item.text.strip())
        lines.append("")
    body = "\n".join(lines).strip() + "\n"
    key = f"users/{user_id}/sessions/{session_id}/notes.txt"
    if put_bytes(key, body.encode("utf-8"), "text/plain; charset=utf-8"):
        set_session_file(session_id, notes_key=key)


def delete_user_data(user_id: str) -> None:
    from server.r2 import delete_prefix

    delete_prefix(f"users/{user_id}/")
    with db_session() as db:
        db.execute(delete(HistoryItem).where(HistoryItem.user_id == user_id))
        db.execute(delete(UsageSession).where(UsageSession.user_id == user_id))
        db.execute(delete(UsageDay).where(UsageDay.user_id == user_id))
        db.execute(delete(RecordingCharge).where(RecordingCharge.user_id == user_id))
        db.execute(delete(QuotaZone).where(QuotaZone.user_id == user_id))
        # Explicit SQL instead of assigning attributes on a loaded row: SQLAlchemy only flushes
        # attributes whose value differs from the one this transaction read, so a profile written
        # by a concurrent request between our read and this flush would survive an ORM-style
        # anonymisation. These literal values are written unconditionally, and the WHERE carries no
        # deleted_at filter, so an account already marked deleted is scrubbed again rather than
        # skipped.
        db.execute(
            update(User)
            .where(User.id == user_id)
            .values(
                deleted_at=utcnow(),
                email=f"deleted-{user_id[:10]}@invalid.local",
                password_hash=hash_placeholder(),
                name="",
                phone=None,
                age=None,
                gender=None,
                onboarding_completed=False,
                stripe_customer_id="",
                stripe_subscription_id="",
                recording_consent_at=None,
                apple_refresh_token="",
            )
            .execution_options(synchronize_session=False)
        )


def hash_placeholder() -> str:
    from server.security import hash_password

    return hash_password(new_id())


def admin_overview() -> dict:
    today = _day()
    start = datetime.strptime(today, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    with db_session() as db:
        days = db.execute(select(GlobalDay).order_by(GlobalDay.day.desc()).limit(14)).scalars().all()
        users = db.execute(select(func.count()).select_from(User).where(User.deleted_at.is_(None))).scalar() or 0
        signups_today = db.execute(
            select(func.count()).select_from(User).where(User.deleted_at.is_(None), User.created_at >= start)
        ).scalar() or 0
        no_consent = db.execute(
            select(func.count()).select_from(User).where(User.deleted_at.is_(None), User.recording_consent_at.is_(None))
        ).scalar() or 0
        open_sessions = db.execute(select(func.count()).select_from(UsageSession).where(UsageSession.ended_at.is_(None))).scalar() or 0
        feedback_n = db.execute(select(func.count()).select_from(Feedback)).scalar() or 0
        glob = db.get(GlobalDay, today)
        top = db.execute(
            select(UsageDay.user_id, func.sum(UsageDay.cost_usd))
            .group_by(UsageDay.user_id)
            .order_by(func.sum(UsageDay.cost_usd).desc())
            .limit(10)
        ).all()
        return {
            "users": int(users),
            "signups_today": int(signups_today),
            "no_consent": int(no_consent),
            "open_sessions": int(open_sessions),
            "feedback": int(feedback_n),
            "stt_seconds_today": round(float(glob.stt_seconds), 1) if glob else 0,
            "cost_usd_today": round(float(glob.cost_usd), 4) if glob else 0,
            "days": [{"day": d.day, "cost_usd": round(d.cost_usd, 4), "stt_seconds": round(d.stt_seconds, 1), "llm_tokens": d.llm_tokens} for d in days],
            "top_users": [{"user_id": uid, "cost_usd": round(float(cost or 0), 4)} for uid, cost in top],
            "global_daily_budget_usd": GLOBAL_DAILY_BUDGET_USD,
            "daily_stt_seconds": DAILY_STT_SECONDS,
            "plan_stt_seconds": {pid: plan["stt_seconds"] for pid, plan in PLANS.items()},
            "quota_disabled": QUOTA_DISABLED,
            **_live_counts(),
        }


def _recording_daily_limit() -> float | None:
    """The per-account daily cap `charge_recording` enforces (None when disabled)."""
    return None if QUOTA_DISABLED else float(DAILY_STT_SECONDS)


def _recording_emails(db, user_ids: list[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    rows = db.execute(select(User.id, User.email).where(User.id.in_(user_ids))).all()
    return {uid: email or "" for uid, email in rows}


def admin_recording_usage(days: int = 14, day: str | None = None) -> dict:
    """Operator view of the daily free minutes, from the charges themselves.

    Days are the users' own quota days — the key `charge_recording` writes — so the
    report shows the same day the account was charged for. No transcript, report or
    other content is read here: only (user_id, day, seconds).
    """
    limit = _recording_daily_limit()
    today = datetime.now(timezone.utc).date()
    with db_session() as db:
        if day:
            rows = db.execute(
                select(
                    RecordingCharge.user_id,
                    func.count(),
                    func.coalesce(func.sum(RecordingCharge.seconds), 0),
                )
                .where(RecordingCharge.day == day)
                .group_by(RecordingCharge.user_id)
                .order_by(func.coalesce(func.sum(RecordingCharge.seconds), 0).desc())
                .limit(200)
            ).all()
            emails = _recording_emails(db, [uid for uid, _, _ in rows])
            return {
                "day": day,
                "users": [
                    {
                        "user_id": uid,
                        "email": emails.get(uid, ""),
                        "recordings": int(n or 0),
                        "seconds": round(float(secs or 0), 1),
                        "limit_seconds": limit,
                        "at_limit": limit is not None and float(secs or 0) >= limit,
                    }
                    for uid, n, secs in rows
                ],
            }
        span = max(1, min(90, int(days)))
        first = (today - timedelta(days=span - 1)).strftime("%Y-%m-%d")
        rows = db.execute(
            select(
                RecordingCharge.day,
                RecordingCharge.user_id,
                func.count(),
                func.coalesce(func.sum(RecordingCharge.seconds), 0),
            )
            .where(RecordingCharge.day >= first)
            .group_by(RecordingCharge.day, RecordingCharge.user_id)
        ).all()
    buckets: dict[str, dict] = {
        (today - timedelta(days=offset)).strftime("%Y-%m-%d"): {
            "recordings": 0,
            "seconds": 0.0,
            "users": set(),
            "at_limit": 0,
        }
        for offset in range(span)
    }
    for rday, uid, n, secs in rows:
        bucket = buckets.get(rday)
        if bucket is None:  # a quota day ahead of UTC (UTC+12 … +14)
            bucket = buckets[rday] = {"recordings": 0, "seconds": 0.0, "users": set(), "at_limit": 0}
        bucket["recordings"] += int(n or 0)
        bucket["seconds"] += float(secs or 0)
        bucket["users"].add(uid)
        if limit is not None and float(secs or 0) >= limit:
            bucket["at_limit"] += 1
    return {
        "days": [
            {
                "day": rday,
                "recordings": buckets[rday]["recordings"],
                "seconds": round(buckets[rday]["seconds"], 1),
                "users": len(buckets[rday]["users"]),
                "users_at_limit": buckets[rday]["at_limit"],
            }
            for rday in sorted(buckets, reverse=True)
        ]
    }


def _live_counts() -> dict[str, int]:
    from server.live import snapshot

    return snapshot()


def _user_usage_maps(db, user_ids: list[str]) -> dict[str, dict]:
    if not user_ids:
        return {}
    rows = db.execute(
        select(
            UsageSession.user_id,
            func.coalesce(func.sum(UsageSession.stt_seconds), 0),
            func.coalesce(func.sum(UsageSession.llm_input_tokens + UsageSession.llm_output_tokens), 0),
            func.coalesce(func.sum(UsageSession.estimated_cost_usd), 0),
            func.count(),
            func.max(UsageSession.started_at),
        )
        .where(UsageSession.user_id.in_(user_ids))
        .group_by(UsageSession.user_id)
    ).all()
    out = {}
    for uid, stt, tokens, cost, n, last in rows:
        out[uid] = {
            "stt_seconds": round(float(stt or 0), 1),
            "llm_tokens": int(tokens or 0),
            "cost_usd": round(float(cost or 0), 4),
            "sessions": int(n or 0),
            "last_seen": last.isoformat() if last else None,
        }
    return out


def _public_admin_user(user: User, usage: dict | None = None) -> dict:
    u = usage or {}
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "plan": user.plan,
        "subscription_status": user.subscription_status,
        "consent": bool(user.recording_consent_at),
        "google": bool(user.clerk_id),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "stt_seconds": u.get("stt_seconds", 0),
        "llm_tokens": u.get("llm_tokens", 0),
        "cost_usd": u.get("cost_usd", 0),
        "sessions": u.get("sessions", 0),
        "last_seen": u.get("last_seen"),
        "stt_limit_seconds": user.stt_limit_seconds,
    }


def admin_users(q: str = "", limit: int = 80) -> list[dict]:
    from sqlalchemy import or_

    with db_session() as db:
        stmt = select(User).where(User.deleted_at.is_(None)).order_by(User.created_at.desc())
        needle = (q or "").strip()
        if needle:
            like = f"%{needle}%"
            stmt = stmt.where(or_(User.email.ilike(like), User.name.ilike(like)))
        users = db.execute(stmt.limit(max(1, min(limit, 200)))).scalars().all()
        usage = _user_usage_maps(db, [u.id for u in users])
        return [_public_admin_user(u, usage.get(u.id)) for u in users]


def admin_user_detail(user_id: str) -> dict | None:
    with db_session() as db:
        user = db.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return None
        usage = _user_usage_maps(db, [user.id]).get(user.id) or {}
        # list_history purges old sessions and loads transcripts. Even title
        # can be a transcript preview, so select only the display metadata.
        s = UsageSession
        saved = db.execute(
            select(s.id, s.mode, s.started_at, s.stt_seconds, s.estimated_cost_usd)
            .where(s.user_id == user.id, s.kept.is_(True), s.discarded_at.is_(None),
                   s.started_at >= history_retention_cutoff())
            .order_by(s.started_at.desc())
            .limit(30)
        ).all()
    return {
        **_public_admin_user(user, usage),
        "usage": usage_snapshot(user.id),
        "history": [
            {"id": row.id, "mode": row.mode, "started_at": _iso_utc(row.started_at),
             "stt_seconds": round(row.stt_seconds, 2), "cost_usd": round(row.estimated_cost_usd, 4)}
            for row in saved
        ],
    }


def admin_set_stt_limit(user_id: str, minutes: float | None) -> dict | None:
    with db_session() as db:
        user = db.get(User, user_id)
        if user is None or user.deleted_at is not None:
            return None
        if minutes is None:
            user.stt_limit_seconds = None
        else:
            user.stt_limit_seconds = max(0, int(round(float(minutes) * 60)))
    return admin_user_detail(user_id)


def admin_sessions(limit: int = 60) -> list[dict]:
    with db_session() as db:
        rows = db.execute(select(UsageSession).order_by(UsageSession.started_at.desc()).limit(max(1, min(limit, 200)))).scalars().all()
        emails = {}
        ids = {r.user_id for r in rows}
        if ids:
            for u in db.execute(select(User).where(User.id.in_(ids))).scalars().all():
                emails[u.id] = u.email
        return [
            {
                "id": s.id,
                "user_id": s.user_id,
                "email": emails.get(s.user_id, ""),
                "mode": s.mode,
                "title": s.title,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "ended_at": s.ended_at.isoformat() if s.ended_at else None,
                "stt_seconds": round(s.stt_seconds, 2),
                "llm_tokens": s.llm_input_tokens + s.llm_output_tokens,
                "cost_usd": round(s.estimated_cost_usd, 4),
                "discarded": s.discarded_at is not None,
            }
            for s in rows
        ]


def admin_feedback(limit: int = 80) -> list[dict]:
    with db_session() as db:
        rows = db.execute(select(Feedback).order_by(Feedback.created_at.desc()).limit(max(1, min(limit, 200)))).scalars().all()
        return [
            {
                "id": r.id,
                "user_id": r.user_id,
                "email": r.email,
                "message": r.message,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]

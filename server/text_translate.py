"""Dedicated control-socket text translator (no UsageSession, no History).

Handles ``translate_text`` and ``cancel_translate_text`` frames independently of
the live Listen/Ask ``Pipeline``: its own cancel state, coalesce window,
per-connection LRU dedupe cache, per-user rate limit, and
``consume_llm(user_id, None, ...)`` billing.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Any

from server.lang import _LANG_NAMES
from server.ollama_llm import OLLAMA_STREAM_TRANSLATE_READ_S
from server.plain_text import PlainTextSanitizer
from server.ratelimit import allow as ratelimit_allow

TEXT_TRANSLATE_MAX_CHARS = 4000
TEXT_TRANSLATE_COALESCE_S = 0.2
TEXT_TRANSLATE_CACHE_MAX = 32
TEXT_TRANSLATE_CACHE_TTL_S = 600
TEXT_TRANSLATE_MAX_PER_MIN = 30

_ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_SESSION_INIT_LOCK = threading.Lock()
_log = logging.getLogger("nod")


def _build_translate_prompt(req_id: str, text: str, from_lang: str, to_lang: str) -> str:
    target_name = _LANG_NAMES[to_lang]
    source_line = f"Source language: {_LANG_NAMES[from_lang]}.\n" if from_lang != "auto" else ""
    return f"[NOD_TRANSLATE:{req_id}]\nTranslate to {target_name}. {source_line}Translate only this line:\n{text}"


def _safe_lang_tag(val: Any, *, allow_auto: bool) -> str:
    if isinstance(val, str) and (val in _LANG_NAMES or (allow_auto and val == "auto")):
        return val
    return "?"


@dataclass
class _Job:
    req_id: str
    text: str
    from_lang: str
    to_lang: str
    key: tuple[str, str, str]
    t0: float = field(default_factory=time.monotonic)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    stream: Any = None
    accumulated: str = ""
    cancelled: bool = False
    finished: bool = False
    done_sent: bool = False


class TextTranslator:
    """Per-connection text-only translation worker with cancel, coalesce, dedupe, and billing."""

    def __init__(self, session: Any) -> None:
        self._session = session
        self._lock = threading.Lock()
        self._current: _Job | None = None
        self._cache: OrderedDict[tuple[str, str, str], tuple[str, float]] = OrderedDict()
        self._rate_hits: deque[float] = deque()
        self._outbox: deque[dict[str, Any]] = deque()
        self._draining = False

    @classmethod
    def for_session(cls, session: Any) -> TextTranslator:
        with _SESSION_INIT_LOCK:
            tr = getattr(session, "_text_translator_obj", None)
            if tr is None:
                tr = cls(session)
                session._text_translator_obj = tr
            return tr

    def _drain_outbox(self) -> None:
        with self._lock:
            if self._draining:
                return
            self._draining = True
        try:
            while True:
                with self._lock:
                    if not self._outbox:
                        self._draining = False
                        return
                    ev = self._outbox.popleft()
                try:
                    self._session.emit(ev)
                except Exception:
                    _log.exception("text_translate emit failed")
        except BaseException:
            with self._lock:
                self._draining = False
            raise

    def _emit(self, *events: dict[str, Any]) -> None:
        if not events:
            return
        with self._lock:
            self._outbox.extend(events)
        self._drain_outbox()

    @staticmethod
    def _close_stream(stream: Any) -> None:
        if stream is None:
            return
        import server.app as app_mod

        app_mod._close_llm_stream(stream)

    def _cache_get_locked(self, key: tuple[str, str, str]) -> str | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        text, expires_at = entry
        if time.monotonic() >= expires_at:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return text

    def _cache_put_locked(self, key: tuple[str, str, str], answer: str) -> None:
        max_items = int(TEXT_TRANSLATE_CACHE_MAX)
        ttl = float(TEXT_TRANSLATE_CACHE_TTL_S)
        if max_items <= 0 or ttl <= 0:
            return
        self._cache[key] = (answer, time.monotonic() + ttl)
        self._cache.move_to_end(key)
        while len(self._cache) > max_items:
            self._cache.popitem(last=False)

    def _reject(
        self,
        req_id: str,
        from_lang: str,
        to_lang: str,
        chars: int,
        reason: str,
        t0: float,
    ) -> None:
        ms = int((time.monotonic() - t0) * 1000)
        _log.info(
            "text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d",
            req_id,
            from_lang,
            to_lang,
            chars,
            reason,
            ms,
        )
        self._emit({
            "type": "translate_text_done",
            "id": req_id,
            "ok": False,
            "reason": reason,
        })

    def _cancel_job_locked(
        self, job: _Job, reason: str
    ) -> tuple[Any, dict[str, Any] | None, tuple[str, str, str, int, str, int] | None]:
        if job.done_sent or job.finished:
            return None, None, None
        job.cancelled = True
        job.finished = True
        job.done_sent = True
        job.cancel_event.set()
        stream = job.stream
        job.stream = None
        if self._current is job:
            self._current = None
        req_id = job.req_id
        done_ev = {
            "type": "translate_text_done",
            "id": req_id,
            "ok": False,
            "reason": reason,
        }
        ms = int((time.monotonic() - job.t0) * 1000)
        return stream, done_ev, (req_id, job.from_lang, job.to_lang, len(job.text), reason, ms)

    def _fail_job(
        self,
        job: _Job,
        reason: str,
        *,
        pre_events: list[dict[str, Any]] | None = None,
    ) -> None:
        with self._lock:
            if job.cancel_event.is_set() or job.done_sent or job.finished:
                return
            job.finished = True
            job.done_sent = True
            req_id = job.req_id
            if self._current is job:
                self._current = None
            ms = int((time.monotonic() - job.t0) * 1000)
            log_info = (req_id, job.from_lang, job.to_lang, len(job.text), reason, ms)
        _log.info("text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d", *log_info)
        events: list[dict[str, Any]] = list(pre_events) if pre_events else []
        events.append({
            "type": "translate_text_done",
            "id": req_id,
            "ok": False,
            "reason": reason,
        })
        self._emit(*events)

    def _emit_chunk(self, job: _Job, visible: str) -> bool:
        with self._lock:
            if job.cancel_event.is_set() or job.done_sent or job.finished:
                return False
            job.accumulated += visible
            self._outbox.append({
                "type": "translate_text_chunk",
                "id": job.req_id,
                "text": visible,
            })
        self._drain_outbox()
        return True

    def _allow_start(self, job: _Job, user_id: str | None) -> bool:
        limit = int(TEXT_TRANSLATE_MAX_PER_MIN)
        if limit <= 0:
            return False
        with self._lock:
            if job.cancel_event.is_set() or job.done_sent:
                return False
            if not user_id:
                now = time.monotonic()
                cutoff = now - 60.0
                while self._rate_hits and self._rate_hits[0] <= cutoff:
                    self._rate_hits.popleft()
                if len(self._rate_hits) >= limit:
                    return False
                self._rate_hits.append(now)
                return True
        return ratelimit_allow(f"tt:{user_id}", limit, 60.0)

    def cancel(self, req_id: Any = None) -> None:
        if req_id is None:
            self.cancel_all("cancelled")
            return
        if not isinstance(req_id, str) or not req_id:
            return
        stream = None
        done_ev = None
        log_info = None
        with self._lock:
            job = self._current
            if job is not None and not job.done_sent and job.req_id == req_id:
                stream, done_ev, log_info = self._cancel_job_locked(job, "cancelled")
        if stream is not None:
            self._close_stream(stream)
        if log_info is not None:
            _log.info("text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d", *log_info)
        if done_ev is not None:
            self._emit(done_ev)

    def cancel_all(self, reason: str = "cancelled") -> None:
        stream = None
        done_ev = None
        log_info = None
        with self._lock:
            job = self._current
            if job is not None and not job.done_sent:
                stream, done_ev, log_info = self._cancel_job_locked(job, reason)
        if stream is not None:
            self._close_stream(stream)
        if log_info is not None:
            _log.info("text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d", *log_info)
        if done_ev is not None:
            self._emit(done_ev)

    def translate(self, msg: Any) -> None:
        t0 = time.monotonic()
        if not isinstance(msg, dict):
            self._reject("", "?", "?", 0, "bad_request", t0)
            return

        req_id = msg.get("id")
        if not isinstance(req_id, str) or not _ID_RE.fullmatch(req_id):
            raw_t = msg.get("text")
            self._reject(
                "",
                "?",
                "?",
                len(raw_t) if isinstance(raw_t, str) else 0,
                "bad_request",
                t0,
            )
            return

        raw_text = msg.get("text")
        from_lang = msg.get("from")
        to_lang = msg.get("to")
        if not isinstance(raw_text, str) or not isinstance(from_lang, str) or not isinstance(to_lang, str):
            self._reject(
                req_id,
                _safe_lang_tag(from_lang, allow_auto=True),
                _safe_lang_tag(to_lang, allow_auto=False),
                len(raw_text) if isinstance(raw_text, str) else 0,
                "bad_request",
                t0,
            )
            return

        text = raw_text.strip()
        if not text:
            self._reject(
                req_id,
                _safe_lang_tag(from_lang, allow_auto=True),
                _safe_lang_tag(to_lang, allow_auto=False),
                0,
                "empty",
                t0,
            )
            return

        if len(text) > TEXT_TRANSLATE_MAX_CHARS:
            self._reject(
                req_id,
                _safe_lang_tag(from_lang, allow_auto=True),
                _safe_lang_tag(to_lang, allow_auto=False),
                len(text),
                "too_long",
                t0,
            )
            return

        if (from_lang != "auto" and from_lang not in _LANG_NAMES) or to_lang not in _LANG_NAMES:
            self._reject(
                req_id,
                _safe_lang_tag(from_lang, allow_auto=True),
                _safe_lang_tag(to_lang, allow_auto=False),
                len(text),
                "bad_lang",
                t0,
            )
            return

        if getattr(self._session, "_closed", False):
            self._reject(req_id, from_lang, to_lang, len(text), "session_closed", t0)
            return

        user_id = getattr(self._session, "user_id", None)
        if user_id and not self._session._has_consent():
            self._reject(req_id, from_lang, to_lang, len(text), "consent", t0)
            return

        key = (text, from_lang, to_lang)
        old_stream = None
        old_done_ev: dict[str, Any] | None = None
        old_log_info = None
        rebound = False
        cached_hit: str | None = None
        new_job: _Job | None = None

        with self._lock:
            cached_hit = self._cache_get_locked(key)
            if cached_hit is not None:
                if self._current is not None and not self._current.done_sent:
                    old_stream, old_done_ev, old_log_info = self._cancel_job_locked(self._current, "superseded")
            else:
                cur = self._current
                if cur is not None and not cur.done_sent and cur.key == key:
                    old_id = cur.req_id
                    if old_id != req_id:
                        cur.req_id = req_id
                        ms_old = int((time.monotonic() - cur.t0) * 1000)
                        _log.info(
                            "text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d",
                            old_id,
                            cur.from_lang,
                            cur.to_lang,
                            len(cur.text),
                            "superseded",
                            ms_old,
                        )
                        self._outbox.append({
                            "type": "translate_text_done",
                            "id": old_id,
                            "ok": False,
                            "reason": "superseded",
                        })
                        if cur.accumulated:
                            self._outbox.append({
                                "type": "translate_text_chunk",
                                "id": req_id,
                                "text": cur.accumulated,
                            })
                        rebound = True
                else:
                    if cur is not None and not cur.done_sent:
                        old_stream, old_done_ev, old_log_info = self._cancel_job_locked(cur, "superseded")
                    new_job = _Job(
                        req_id=req_id,
                        text=text,
                        from_lang=from_lang,
                        to_lang=to_lang,
                        key=key,
                        t0=t0,
                    )
                    self._current = new_job

        if old_stream is not None:
            self._close_stream(old_stream)
        if old_log_info is not None:
            _log.info("text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d", *old_log_info)
        if cached_hit is not None:
            ms = int((time.monotonic() - t0) * 1000)
            _log.info(
                "text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d",
                req_id,
                from_lang,
                to_lang,
                len(text),
                "cached",
                ms,
            )
            events: list[dict[str, Any]] = []
            if old_done_ev is not None:
                events.append(old_done_ev)
            events.append({
                "type": "translate_text_done",
                "id": req_id,
                "ok": True,
                "text": cached_hit,
                "cached": True,
            })
            self._emit(*events)
            return
        if old_done_ev is not None:
            self._emit(old_done_ev)
        if rebound:
            self._drain_outbox()

        if new_job is not None:
            threading.Thread(target=self._run_job, args=(new_job,), daemon=True).start()

    def _run_job(self, job: _Job) -> None:
        import server.app as app_mod

        try:
            delay = float(TEXT_TRANSLATE_COALESCE_S)
            if delay > 0 and job.cancel_event.wait(delay):
                return
            if job.cancel_event.is_set():
                return

            user_id = getattr(self._session, "user_id", None)
            if user_id:
                from server.meter import check_can_generate

                ok, snap = check_can_generate(user_id)
                if job.cancel_event.is_set():
                    return
                if not ok:
                    _log.warning(
                        "quota_exceeded user=%s reason=%s sessions=%s/%s daily_cost=%s global_cost=%s",
                        user_id,
                        snap.get("reason"),
                        snap.get("sessions"),
                        snap.get("session_limit"),
                        snap.get("daily_cost_usd"),
                        snap.get("global_cost_usd"),
                    )
                    self._fail_job(
                        job,
                        "quota",
                        pre_events=[
                            {"type": "quota", **snap},
                            {"type": "quota_exceeded", "reason": snap.get("reason") or "llm"},
                        ],
                    )
                    return

            if not self._allow_start(job, user_id):
                if not job.cancel_event.is_set():
                    self._fail_job(job, "rate_limited")
                return

            if job.cancel_event.is_set():
                return

            pipeline = self._session.pipeline
            cfg = getattr(self._session, "cfg", None)
            llm = (cfg.get("llm") or {}) if isinstance(cfg, dict) else {}
            model = getattr(pipeline, "_model", None) or llm.get("model") or "deepseek-v4-flash"
            provider = getattr(pipeline, "_provider", None) or llm.get("provider") or "deepseek"

            with self._lock:
                prompt_id = job.req_id
            prompt = _build_translate_prompt(prompt_id, job.text, job.from_lang, job.to_lang)
            messages = pipeline._build_messages(prompt, "translate")

            kwargs: dict[str, Any] = dict(
                model=model,
                messages=messages,
                max_tokens=1600,
                stream=True,
                stream_options={"include_usage": True},
            )
            if not str(model).startswith(("o1", "o3")):
                kwargs["temperature"] = llm.get("temperature", 0.5)
            app_mod._thinking_off(kwargs, provider)

            client = pipeline.client
            stream = None
            stream_usage: tuple[int, int] | None = None
            truncated = False
            sanitizer = PlainTextSanitizer()
            try:
                stream = app_mod.chat_completions_with_ollama_fallback(
                    kwargs=kwargs,
                    ollama_timeout=OLLAMA_STREAM_TRANSLATE_READ_S,
                    fallback=lambda: client.chat.completions.create(**kwargs),
                )
                cancelled_early = False
                with self._lock:
                    if job.cancel_event.is_set() or job.done_sent:
                        cancelled_early = True
                    else:
                        job.stream = stream
                if cancelled_early:
                    return

                for ch in stream:
                    if job.cancel_event.is_set():
                        return
                    got = app_mod.llm_usage_from_chunk(ch)
                    if got is not None:
                        stream_usage = got
                    if not getattr(ch, "choices", None):
                        if job.cancel_event.is_set():
                            return
                        continue
                    choice = ch.choices[0]
                    if getattr(choice, "finish_reason", None) == "length":
                        truncated = True
                    delta = choice.delta
                    piece = getattr(delta, "content", None) or ""
                    if piece:
                        visible = sanitizer.feed(piece)
                        if visible:
                            if not self._emit_chunk(job, visible):
                                return
                    if job.cancel_event.is_set():
                        return

                if job.cancel_event.is_set():
                    return
                tail = sanitizer.flush()
                if tail:
                    if not self._emit_chunk(job, tail):
                        return
            except Exception as exc:
                if job.cancel_event.is_set():
                    return
                _log.warning(
                    "text_translate upstream error id=%s from=%s to=%s chars=%d err=%s",
                    job.req_id,
                    job.from_lang,
                    job.to_lang,
                    len(job.text),
                    exc.__class__.__name__,
                )
                self._fail_job(job, "unavailable")
                return
            finally:
                with self._lock:
                    if job.stream is stream:
                        job.stream = None
                app_mod._close_llm_stream(stream)

            if job.cancel_event.is_set():
                return

            with self._lock:
                if job.cancel_event.is_set() or job.done_sent:
                    return
                answer = job.accumulated
                final_id = job.req_id
                job.finished = True
                job.done_sent = True
                if self._current is job:
                    self._current = None
                empty_answer = not answer.strip()
                if not empty_answer and not truncated:
                    self._cache_put_locked(job.key, answer)

            if empty_answer:
                ms = int((time.monotonic() - job.t0) * 1000)
                _log.info(
                    "text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d",
                    final_id,
                    job.from_lang,
                    job.to_lang,
                    len(job.text),
                    "failed",
                    ms,
                )
                self._emit({
                    "type": "translate_text_done",
                    "id": final_id,
                    "ok": False,
                    "reason": "failed",
                })
                return

            if user_id:
                try:
                    from server.meter import consume_llm

                    inp, out = app_mod.resolve_llm_usage(stream_usage, prompt, answer)
                    ok, snap = consume_llm(user_id, None, inp, out)
                    billing_events: list[dict[str, Any]] = [{"type": "quota", **snap}]
                    if not ok:
                        _log.warning(
                            "quota_exceeded user=%s reason=%s sessions=%s/%s daily_cost=%s global_cost=%s",
                            user_id,
                            snap.get("reason"),
                            snap.get("sessions"),
                            snap.get("session_limit"),
                            snap.get("daily_cost_usd"),
                            snap.get("global_cost_usd"),
                        )
                        billing_events.append(
                            {"type": "quota_exceeded", "reason": snap.get("reason") or "llm"}
                        )
                    self._emit(*billing_events)
                except Exception:
                    _log.exception("text_translate usage accounting failed")

            ms = int((time.monotonic() - job.t0) * 1000)
            _log.info(
                "text_translate id=%s from=%s to=%s chars=%d outcome=%s ms=%d",
                final_id,
                job.from_lang,
                job.to_lang,
                len(job.text),
                "ok",
                ms,
            )
            done_ev: dict[str, Any] = {
                "type": "translate_text_done",
                "id": final_id,
                "ok": True,
                "text": answer,
                "cached": False,
            }
            if truncated:
                done_ev["truncated"] = True
            self._emit(done_ev)
        except Exception as exc:
            if job.cancel_event.is_set():
                return
            _log.warning(
                "text_translate worker error id=%s from=%s to=%s chars=%d err=%s",
                job.req_id,
                job.from_lang,
                job.to_lang,
                len(job.text),
                exc.__class__.__name__,
            )
            self._fail_job(job, "unavailable")

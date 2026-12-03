"""Client-side transcript ingestion over the control WebSocket (SV-T2).

Stdlib-only protocol parser, per-listen-session deduplication/revision state,
and a no-audio listener shim implementing the exact interface ``Session`` calls
on ``CloudListener``.
"""

from __future__ import annotations

import collections
from dataclasses import dataclass
import itertools
import math
import os
import re
import threading
import time
from typing import Any, Literal

CLIENT_STT_UNAVAILABLE_MSG = "On-device transcription is not available."

MAX_TEXT_LEN = 2000
MAX_LINES = 5000
MAX_PARTIALS_PER_SEC = 20

VALID_KINDS = frozenset({"partial", "line", "hb"})
VALID_REASONS = frozenset({"terminator", "idle", "maxChars", "final", "flush"})

_SID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}\Z")
_LOCALE_RE = re.compile(r"^[A-Za-z0-9_-]{2,35}\Z")
_DISABLED_ENV = frozenset({"0", "false", "off", "no"})

_LISTENER_ID_SEQ = itertools.count(1)
_LISTENER_ID_LOCK = threading.Lock()


def _next_listener_id() -> int:
    with _LISTENER_ID_LOCK:
        return next(_LISTENER_ID_SEQ)


class ClientSttError(ValueError):
    """Validation or availability error carrying a short machine reason."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class StartOptions:
    sid: str
    locale: str
    lang: str


@dataclass(frozen=True)
class ClientSttMsg:
    kind: Literal["partial", "line", "hb"]
    sid: str
    seq: int
    text: str = ""
    id: int | None = None
    rev: int | None = None
    final: bool = False
    removed: bool = False
    reason: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    conf: float | None = None


@dataclass(frozen=True)
class Decision:
    action: Literal["new", "revise", "partial", "partial_clear", "hb", "removed", "ignore", "drop"]
    reason: str = "ok"


@dataclass
class _LineRecord:
    rev: int
    text: str
    removed: bool = False


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def client_stt_enabled() -> bool:
    """Read kill-switch ``NOD_CLIENT_STT`` at call time (default on)."""
    raw = os.environ.get("NOD_CLIENT_STT")
    if raw is None:
        return True
    return raw.strip().lower() not in _DISABLED_ENV


def lang_from_locale(locale: str) -> str:
    """Primary subtag of a BCP-47/POSIX locale, lower-cased (e.g. ``zh-CN`` -> ``zh``)."""
    if not isinstance(locale, str):
        return ""
    cleaned = locale.strip()
    if not cleaned:
        return ""
    return re.split(r"[-_]", cleaned, maxsplit=1)[0].lower()


def parse_start_options(stt: Any, stt_sid: Any, stt_locale: Any) -> StartOptions | None:
    """Parse ``start_listen`` client-STT options.

    Returns ``None`` when ``stt`` is not ``"client"`` (cloud path unchanged).
    Raises ``ClientSttError`` when client mode is disabled or options are invalid.
    """
    if stt != "client":
        return None
    if not client_stt_enabled():
        raise ClientSttError("disabled")
    if not isinstance(stt_sid, str) or not _SID_RE.match(stt_sid):
        raise ClientSttError("invalid_sid")
    if not isinstance(stt_locale, str) or not _LOCALE_RE.match(stt_locale):
        raise ClientSttError("invalid_locale")
    lang = lang_from_locale(stt_locale)
    if not lang:
        raise ClientSttError("invalid_locale")
    return StartOptions(sid=stt_sid, locale=stt_locale, lang=lang)


def _parse_ms(msg: dict[str, Any], key: str, *, required: bool) -> int | None:
    if key not in msg or msg[key] is None:
        if required:
            raise ClientSttError(f"missing_{key}")
        return None
    val = msg[key]
    if not _is_strict_int(val) or val < 0:
        raise ClientSttError(f"invalid_{key}")
    return int(val)


def parse_client_stt(msg: Any) -> ClientSttMsg:
    """Validate a raw ``client_stt`` JSON object, raising ``ClientSttError`` on any violation."""
    if not isinstance(msg, dict):
        raise ClientSttError("not_dict")
    if msg.get("type") != "client_stt":
        raise ClientSttError("invalid_type")

    sid = msg.get("sid")
    if not isinstance(sid, str) or not _SID_RE.match(sid):
        raise ClientSttError("invalid_sid")

    seq = msg.get("seq")
    if not _is_strict_int(seq) or seq < 1:
        raise ClientSttError("invalid_seq")

    kind = msg.get("kind")
    if not isinstance(kind, str) or kind not in VALID_KINDS:
        raise ClientSttError("invalid_kind")

    if kind == "hb":
        start_ms = _parse_ms(msg, "start_ms", required=False)
        end_ms = _parse_ms(msg, "end_ms", required=False)
        return ClientSttMsg(kind="hb", sid=sid, seq=int(seq), start_ms=start_ms, end_ms=end_ms)

    start_ms = _parse_ms(msg, "start_ms", required=True)
    end_ms = _parse_ms(msg, "end_ms", required=True)

    if kind == "partial":
        raw_text = msg.get("text")
        if not isinstance(raw_text, str):
            raise ClientSttError("invalid_text")
        text = raw_text.strip()
        if len(text) > MAX_TEXT_LEN:
            raise ClientSttError("text_too_long")
        return ClientSttMsg(
            kind="partial",
            sid=sid,
            seq=int(seq),
            text=text,
            start_ms=start_ms,
            end_ms=end_ms,
        )

    # kind == "line"
    line_id = msg.get("id")
    if not _is_strict_int(line_id) or line_id < 0:
        raise ClientSttError("invalid_id")

    rev = msg.get("rev")
    if not _is_strict_int(rev) or rev < 1:
        raise ClientSttError("invalid_rev")

    raw_removed = msg.get("removed", False)
    if not isinstance(raw_removed, bool):
        raise ClientSttError("invalid_removed")

    raw_final = msg.get("final", False)
    if not isinstance(raw_final, bool):
        raise ClientSttError("invalid_final")

    raw_reason = msg.get("reason")
    reason: str | None = None
    if raw_reason is not None:
        if not isinstance(raw_reason, str) or raw_reason not in VALID_REASONS:
            raise ClientSttError("invalid_reason")
        reason = raw_reason

    raw_conf = msg.get("conf")
    conf: float | None = None
    if raw_conf is not None:
        if not _is_strict_number(raw_conf):
            raise ClientSttError("invalid_conf")
        fconf = float(raw_conf)
        if fconf < 0.0 or fconf > 1.0:
            raise ClientSttError("invalid_conf")
        conf = fconf

    raw_text = msg.get("text")
    if raw_removed:
        if raw_text is None:
            text = ""
        elif not isinstance(raw_text, str):
            raise ClientSttError("invalid_text")
        else:
            text = raw_text.strip()
            if len(text) > MAX_TEXT_LEN:
                raise ClientSttError("text_too_long")
    else:
        if not isinstance(raw_text, str):
            raise ClientSttError("invalid_text")
        text = raw_text.strip()
        if not text:
            raise ClientSttError("empty_text")
        if len(text) > MAX_TEXT_LEN:
            raise ClientSttError("text_too_long")

    return ClientSttMsg(
        kind="line",
        sid=sid,
        seq=int(seq),
        text=text,
        id=int(line_id),
        rev=int(rev),
        final=raw_final,
        removed=raw_removed,
        reason=reason,
        start_ms=start_ms,
        end_ms=end_ms,
        conf=conf,
    )


class ClientSttState:
    """Thread-safe per-listen-session state for client transcript ingestion.

    Lives on ``Session`` (not on ``ClientSttListener``) so ``_restart_listener``
    and pause/resume keep already-seen line ids and translate row mappings.
    """

    def __init__(
        self,
        sid: str,
        locale: str,
        *,
        listener_id: int | None = None,
        max_lines: int = MAX_LINES,
        max_partials_per_sec: int = MAX_PARTIALS_PER_SEC,
    ) -> None:
        self.sid = sid
        self.locale = locale
        self.lang = lang_from_locale(locale)
        self.listener_id = listener_id if listener_id is not None else _next_listener_id()
        self._max_lines = max_lines
        self._max_partials_per_sec = max_partials_per_sec
        self._lock = threading.Lock()
        self._lines: dict[int, _LineRecord] = {}
        self._last_partial_seq = 0
        self._partial_times: collections.deque[float] = collections.deque()
        self._translate_qids: dict[int, str] = {}

    def line_count(self) -> int:
        with self._lock:
            return len(self._lines)

    def set_translate_qid(self, line_id: int, qid: str) -> None:
        if not qid:
            return
        with self._lock:
            self._translate_qids.setdefault(int(line_id), str(qid))

    def translate_qid(self, line_id: int) -> str | None:
        with self._lock:
            return self._translate_qids.get(int(line_id))

    def decide(self, msg: ClientSttMsg, *, now: float | None = None) -> Decision:
        with self._lock:
            if msg.sid != self.sid:
                return Decision("drop", "sid_mismatch")

            if msg.kind == "hb":
                return Decision("hb", "ok")

            if msg.kind == "partial":
                if msg.seq <= self._last_partial_seq:
                    return Decision("drop", "stale_partial_seq")
                t = time.monotonic() if now is None else float(now)
                cutoff = t - 1.0
                while self._partial_times and self._partial_times[0] <= cutoff:
                    self._partial_times.popleft()
                if len(self._partial_times) >= self._max_partials_per_sec:
                    return Decision("drop", "partial_rate_limit")
                self._last_partial_seq = msg.seq
                self._partial_times.append(t)
                if msg.text == "":
                    return Decision("partial_clear", "ok")
                return Decision("partial", "ok")

            # kind == "line"
            assert msg.id is not None and msg.rev is not None
            existing = self._lines.get(msg.id)
            if existing is None:
                if msg.removed:
                    return Decision("drop", "unseen_removed")
                if len(self._lines) >= self._max_lines:
                    return Decision("drop", "lines_cap")
                self._lines[msg.id] = _LineRecord(rev=msg.rev, text=msg.text, removed=False)
                return Decision("new", "ok")

            if msg.rev <= existing.rev:
                return Decision("ignore", "duplicate_or_older_rev")

            if msg.removed:
                existing.rev = msg.rev
                existing.text = ""
                existing.removed = True
                return Decision("removed", "line_removed")

            if not existing.removed and msg.text == existing.text:
                existing.rev = msg.rev
                return Decision("ignore", "unchanged_text")

            existing.rev = msg.rev
            existing.text = msg.text
            existing.removed = False
            return Decision("revise", "ok")


class ClientSttListener:
    """No-audio listener shim implementing the members ``Session`` calls on a listener."""

    def __init__(self, *, stream_id: str = "", pcm_accepted: str = "accepted") -> None:
        self._stream_id = str(stream_id or "")
        self._pcm_accepted = pcm_accepted
        self._muted = False
        self._started = False
        self._stopped = False

    def start(self) -> None:
        self._started = True

    def stop(self, *, force_endpoint: bool = False) -> None:
        self._stopped = True

    def drain(self, timeout: float = 120.0) -> bool:
        return True

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)

    def push_pcm(self, pcm: bytes) -> str:
        return self._pcm_accepted

    def uncovered_tail(self) -> None:
        return None

    def seed_unsent(self, pcm: bytes) -> None:
        return None

    def _pcm_backlog_ms(self) -> int:
        return 0

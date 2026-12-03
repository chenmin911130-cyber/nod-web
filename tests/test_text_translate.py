"""Behavioural tests for TT-1: control-socket ``translate_text`` / ``cancel_translate_text``."""
from __future__ import annotations

import inspect
import threading
import time
from types import SimpleNamespace
from unittest import mock

import httpx
import pytest

from server import ratelimit, text_translate
from server.app import Pipeline, Session
from server.db import GlobalDay, HistoryItem, UsageDay, UsageSession, User, utcnow
from server.meter import _cost_llm, consume_llm
from server.plain_text import PLAIN_TEXT_TRANSLATE_RULE, TRANSLATE_FAITHFUL_RULE


def _wait_until(pred, timeout: float = 3.0, step: float = 0.01) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        time.sleep(step)
    raise AssertionError(f"condition not met within {timeout}s")


def _chunk(
    content: str | None = None,
    *,
    usage: tuple[int, int] | None = None,
    reasoning: str | None = None,
    finish_reason: str | None = None,
):
    u = None
    if usage is not None:
        u = SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1])
    choices = []
    if content is not None or reasoning is not None or finish_reason is not None:
        choices = [
            SimpleNamespace(
                delta=SimpleNamespace(content=content, reasoning_content=reasoning),
                finish_reason=finish_reason,
            )
        ]
    return SimpleNamespace(choices=choices, usage=u)


class _FakeStream:
    """Controllable fake LLM stream with blocking gates and close() tracking."""

    def __init__(self, items, *, block_after: int | None = None, raise_on_close: bool = False):
        self._items = list(items)
        self._idx = 0
        self._block_after = block_after
        self._raise_on_close = raise_on_close
        self.closed = False
        self.close_count = 0
        self.reached_gate = threading.Event()
        self.gate = threading.Event()
        if block_after is None:
            self.gate.set()

    def __iter__(self):
        return self

    def __next__(self):
        if self._block_after is not None and self._idx == self._block_after:
            self.reached_gate.set()
            self.gate.wait(timeout=3.0)
            if self.closed:
                if self._raise_on_close:
                    raise RuntimeError("stream closed")
                raise StopIteration
        if self.closed or self._idx >= len(self._items):
            raise StopIteration
        item = self._items[self._idx]
        self._idx += 1
        if isinstance(item, BaseException):
            raise item
        return item

    def close(self):
        self.closed = True
        self.close_count += 1
        self.gate.set()


def _make_session(
    *,
    user_id: str | None = None,
    consent_ok: bool | None = True,
    create_fn=None,
):
    events: list[dict] = []
    cfg = {
        "llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "temperature": 0.5, "max_tokens": 1600},
        "stt": {},
        "ui": {},
    }
    pipe = Pipeline(cfg, {"DEEPSEEK_API_KEY": "test-key"}, events.append)
    pipe.user_id = user_id
    calls: list[dict] = []

    def _default_create(**kwargs):
        calls.append(kwargs)
        if create_fn is not None:
            return create_fn(**kwargs)
        return _FakeStream([_chunk("你好"), _chunk("世界"), _chunk(None, usage=(15, 7))])

    pipe.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=_default_create)))

    sess = Session.__new__(Session)
    sess.emit = events.append
    sess.cfg = cfg
    sess.user_id = user_id
    sess.usage_session_id = None
    sess.pipeline = pipe
    sess._consent_ok = consent_ok
    sess._busy = False
    sess._busy_lock = threading.Lock()
    sess._busy_token = None
    sess._pending_asks = []
    sess._workspace = "translate"
    sess._engine = "idle"
    sess._closed = False
    sess._carry_timer = None
    sess._carry_mu = threading.Lock()
    sess._client_emit = events.append
    sess._audio_ws = None
    sess._uplink_connected = False
    sess._listen_wanted = False
    sess._listener = None
    sess._handoff_listener = None
    sess._listen_mu = threading.RLock()
    sess._stt_restart_timer = None
    sess._archive_fp = None
    sess._archive_path = None
    sess._archive_bytes = 0
    sess._qa_mu = threading.Lock()
    sess._qa_timer = None
    sess._qa_gen = 0
    sess._qa_session_gen = 0
    sess._qa_buffer = []
    sess._qa_background = []
    sess._qa_answered = {}
    sess._qa_verdict = None
    sess._qa_candidate_id = ""
    sess._qa_judging = False
    sess._qa_judged_version = -1
    sess._qa_stale_version = -1
    sess._qa_version = 0
    sess._qa_ready = True
    sess._think = False
    return sess, events, calls


def _add_user(session, user_id: str, *, consent: bool = True, plan: str = "free"):
    with session() as db:
        db.add(
            User(
                id=user_id,
                email=f"{user_id}@test.local",
                plan=plan,
                subscription_status="trialing",
                recording_consent_at=utcnow() if consent else None,
            )
        )


@pytest.fixture(autouse=True)
def _fast_coalesce_and_clean_ratelimit(monkeypatch):
    monkeypatch.setattr(text_translate, "TEXT_TRANSLATE_COALESCE_S", 0.03)
    yield
    with ratelimit._lock:
        for k in [k for k in list(ratelimit._hits) if k.startswith("tt:")]:
            ratelimit._hits.pop(k, None)


# --- A1: streaming chunks, sanitization, prompt shape, logging --------------


def test_a1_valid_stream_chunks_sanitized_and_prompt_shape(caplog):
    def _create(**kwargs):
        return _FakeStream([
            _chunk("<think>hidden chain</think>"),
            _chunk("**你好"),
            _chunk("世界**", reasoning="secret thought"),
            _chunk(None, usage=(20, 10)),
        ])

    sess, events, calls = _make_session(user_id=None, create_fn=_create)
    secret_input = "Hello secret world 12345"

    with caplog.at_level("INFO", logger="nod"):
        sess.dispatch({"type": "translate_text", "id": "txt-a1-1", "text": secret_input, "from": "auto", "to": "zh"})
        _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a1-1" for e in events))
        _wait_until(
            lambda: any(
                "text_translate id=txt-a1-1 from=auto to=zh" in r.getMessage()
                for r in list(caplog.records)
            )
        )

    chunks = [e for e in events if e.get("type") == "translate_text_chunk" and e.get("id") == "txt-a1-1"]
    dones = [e for e in events if e.get("type") == "translate_text_done" and e.get("id") == "txt-a1-1"]
    assert len(dones) == 1
    assert dones[0] == {
        "type": "translate_text_done",
        "id": "txt-a1-1",
        "ok": True,
        "text": "你好世界",
        "cached": False,
    }
    assert "".join(c["text"] for c in chunks) == dones[0]["text"]
    forbidden_types = {"question", "chunk", "done", "status", "error"}
    assert not any(e.get("type") in forbidden_types for e in events)

    assert len(calls) == 1
    kw = calls[0]
    assert kw["model"] == "deepseek-v4-flash"
    assert kw["stream"] is True
    assert kw["stream_options"] == {"include_usage": True}
    assert kw["max_tokens"] == 1600
    assert kw["temperature"] == 0.5
    assert kw["extra_body"] == {"thinking": {"type": "disabled"}}
    sys_msg = kw["messages"][0]["content"]
    user_msg = kw["messages"][1]["content"]
    assert TRANSLATE_FAITHFUL_RULE in sys_msg
    assert "TARGET LANGUAGE (hard rule): Chinese" in sys_msg
    assert PLAIN_TEXT_TRANSLATE_RULE in sys_msg
    assert "Translate to Chinese." in user_msg
    assert "Source language:" not in user_msg
    assert f"Translate only this line:\n{secret_input}" in user_msg

    # No user text or translation text in logs.
    log_blob = "\n".join(r.getMessage() for r in list(caplog.records))
    assert "text_translate id=txt-a1-1 from=auto to=zh" in log_blob
    assert secret_input not in log_blob
    assert "你好世界" not in log_blob

    # Explicit source language + from == to allowed.
    sess.dispatch({"type": "translate_text", "id": "txt-a1-2", "text": "Bonjour", "from": "fr", "to": "en"})
    _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a1-2" for e in events))
    user_msg_2 = calls[1]["messages"][1]["content"]
    assert "Translate to English. Source language: French.\nTranslate only this line:\nBonjour" == user_msg_2

    sess.dispatch({"type": "translate_text", "id": "txt-a1-3", "text": "Same lang", "from": "en", "to": "en"})
    _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a1-3" for e in events))
    assert any(e.get("id") == "txt-a1-3" and e.get("ok") is True for e in events)


# --- A2: Ollama -> DeepSeek ladder fallback + error / empty outcomes --------


def test_a2_ollama_to_deepseek_ladder_fallback(monkeypatch):
    monkeypatch.setenv("OLLAMA_API_KEY", "test-ollama-key")
    ollama_attempted = {"count": 0}

    class _FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        def build_request(self, *args, **kwargs):
            return SimpleNamespace()

        def send(self, *args, **kwargs):
            ollama_attempted["count"] += 1
            raise httpx.ConnectTimeout("simulated ollama timeout")

        def close(self):
            pass

    monkeypatch.setattr("server.ollama_llm.httpx.Client", _FailingClient)

    sess, events, calls = _make_session(
        user_id=None,
        create_fn=lambda **kw: _FakeStream([_chunk("Fallback OK")]),
    )
    sess.dispatch({"type": "translate_text", "id": "txt-a2-1", "text": "Hello", "from": "en", "to": "zh"})
    _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a2-1" for e in events))

    assert ollama_attempted["count"] == 1
    assert len(calls) == 1
    done = next(e for e in events if e.get("type") == "translate_text_done" and e.get("id") == "txt-a2-1")
    assert done == {"type": "translate_text_done", "id": "txt-a2-1", "ok": True, "text": "Fallback OK", "cached": False}


def test_a2_upstream_failure_unavailable_and_empty_failed():
    def _boom(**kw):
        raise RuntimeError("upstream down")

    sess, events, _calls = _make_session(user_id=None, create_fn=_boom)
    sess.dispatch({"type": "translate_text", "id": "txt-err-1", "text": "Hello", "from": "auto", "to": "zh"})
    _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-err-1" for e in events))
    done = next(e for e in events if e.get("type") == "translate_text_done")
    assert done == {"type": "translate_text_done", "id": "txt-err-1", "ok": False, "reason": "unavailable"}
    assert not any(e.get("type") == "error" for e in events)

    # Empty / think-only response -> reason="failed", not cached.
    sess2, events2, calls2 = _make_session(
        user_id=None,
        create_fn=lambda **kw: _FakeStream([_chunk("<think>only thought</think>")]),
    )
    sess2.dispatch({"type": "translate_text", "id": "txt-empty-1", "text": "Hi", "from": "auto", "to": "zh"})
    _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-empty-1" for e in events2))
    done2 = next(e for e in events2 if e.get("type") == "translate_text_done")
    assert done2 == {"type": "translate_text_done", "id": "txt-empty-1", "ok": False, "reason": "failed"}
    assert len(calls2) == 1


# --- A3: No History, no UsageSession, no Pipeline side effects --------------


def test_a3_no_history_no_session_no_pipeline_mutation(meter_db):
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-a3", consent=True)
        sess, events, _calls = _make_session(user_id="u-a3", consent_ok=None)

        with (
            mock.patch("server.meter.open_usage_session") as m_open,
            mock.patch("server.meter.save_history") as m_save,
            mock.patch("server.meter.update_history_text") as m_upd,
            mock.patch("server.meter.keep_usage_session") as m_keep,
            mock.patch("server.meter.write_session_notes") as m_notes,
            mock.patch.object(sess.pipeline, "process_text") as m_proc,
            mock.patch.object(sess.pipeline, "abort_stream") as m_abort,
        ):
            sess.dispatch({"type": "translate_text", "id": "txt-a3-1", "text": "Good morning", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a3-1" for e in events))

            m_open.assert_not_called()
            m_save.assert_not_called()
            m_upd.assert_not_called()
            m_keep.assert_not_called()
            m_notes.assert_not_called()
            m_proc.assert_not_called()
            m_abort.assert_not_called()

        assert sess.usage_session_id is None
        assert sess._busy is False
        assert sess._workspace == "translate"
        assert sess._engine == "idle"
        assert sess.pipeline._gen_seq == 0
        assert sess.pipeline._cancel.is_set() is False

        with db_sess() as db:
            assert db.query(HistoryItem).count() == 0
            assert db.query(UsageSession).count() == 0


# --- A4: Billing once via consume_llm(user_id, None, ...) + quota event -----


def test_a4_billing_once_and_quota_event_and_accounting_error_safe(meter_db):
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-a4", consent=True)
        sess, events, _calls = _make_session(
            user_id="u-a4",
            consent_ok=True,
            create_fn=lambda **kw: _FakeStream([_chunk("早上好"), _chunk(None, usage=(120, 45))]),
        )
        with mock.patch("server.meter.consume_llm", wraps=consume_llm) as spy_consume:
            sess.dispatch({"type": "translate_text", "id": "txt-a4-1", "text": "Good morning", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a4-1" for e in events))

            spy_consume.assert_called_once_with("u-a4", None, 120, 45)

        with db_sess() as db:
            day = db.query(UsageDay).filter(UsageDay.user_id == "u-a4").one()
            assert day.request_count == 1
            assert day.llm_tokens == 165
            assert day.cost_usd == pytest.approx(_cost_llm(120, 45))
            glob = db.query(GlobalDay).one()
            assert glob.llm_tokens == 165
            assert db.query(UsageSession).count() == 0

        quota_events = [e for e in events if e.get("type") == "quota"]
        assert len(quota_events) == 1
        assert quota_events[0]["ok"] is True

        # Accounting errors must be logged and never swallow translate_text_done.
        events.clear()
        with mock.patch("server.meter.consume_llm", side_effect=RuntimeError("db hiccup")):
            sess.dispatch({"type": "translate_text", "id": "txt-a4-2", "text": "Good evening", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a4-2" for e in events))
        done2 = next(e for e in events if e.get("type") == "translate_text_done" and e.get("id") == "txt-a4-2")
        assert done2["ok"] is True
        assert done2["text"] == "早上好"

        # When consume_llm reports quota exhausted after billing, emit quota + quota_exceeded + done{ok:True}.
        events.clear()
        with mock.patch("server.meter.consume_llm", return_value=(False, {"ok": False, "reason": "daily"})):
            sess.dispatch({"type": "translate_text", "id": "txt-a4-3", "text": "Good night", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a4-3" for e in events))
        assert any(e.get("type") == "quota" and e.get("ok") is False for e in events)
        assert any(e.get("type") == "quota_exceeded" and e.get("reason") == "daily" for e in events)
        assert any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a4-3" and e.get("ok") is True for e in events)

        # Fallback to resolve_llm_usage estimate when stream has no usage chunk.
        sess_est, ev_est, _ = _make_session(
            user_id="u-a4",
            consent_ok=True,
            create_fn=lambda **kw: _FakeStream([_chunk("晚安世界")]),
        )
        with mock.patch("server.meter.consume_llm", wraps=consume_llm) as spy_est:
            sess_est.dispatch({"type": "translate_text", "id": "txt-a4-4", "text": "Good night world", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("type") == "translate_text_done" and e.get("id") == "txt-a4-4" for e in ev_est))
            spy_est.assert_called_once()
            _, sid_arg, inp_arg, out_arg = spy_est.call_args.args
            assert sid_arg is None
            assert inp_arg >= 1 and out_arg >= 1


# --- A5: Not billed cases ---------------------------------------------------


def test_a5_not_billed_cases(meter_db, monkeypatch):
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-a5", consent=True)
        sess, events, _calls = _make_session(user_id="u-a5", consent_ok=True)
        with mock.patch("server.meter.consume_llm", wraps=consume_llm) as spy_consume:
            # Bad input
            sess.dispatch({"type": "translate_text", "id": "bad id!", "text": "hi", "from": "en", "to": "zh"})
            sess.dispatch({"type": "translate_text", "id": "a5-empty", "text": "   ", "from": "en", "to": "zh"})
            sess.dispatch({"type": "translate_text", "id": "a5-lang", "text": "hi", "from": "en", "to": "auto"})
            # Consent refused
            sess._consent_ok = False
            with mock.patch("server.meter.has_recording_consent", return_value=False):
                sess.dispatch({"type": "translate_text", "id": "a5-consent", "text": "hi", "from": "en", "to": "zh"})
            sess._consent_ok = True
            # Quota refused
            with mock.patch("server.meter.check_can_generate", return_value=(False, {"ok": False, "reason": "daily"})):
                sess.dispatch({"type": "translate_text", "id": "a5-quota", "text": "hi", "from": "en", "to": "zh"})
                _wait_until(lambda: any(e.get("id") == "a5-quota" and e.get("type") == "translate_text_done" for e in events))
            # Rate limited
            monkeypatch.setattr(text_translate, "TEXT_TRANSLATE_MAX_PER_MIN", 0)
            sess.dispatch({"type": "translate_text", "id": "a5-rl", "text": "hi", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("id") == "a5-rl" and e.get("type") == "translate_text_done" for e in events))
            monkeypatch.setattr(text_translate, "TEXT_TRANSLATE_MAX_PER_MIN", 30)

            assert spy_consume.call_count == 0
            with db_sess() as db:
                assert db.query(UsageDay).filter(UsageDay.user_id == "u-a5").count() == 0

            # One real success -> billed once; cache hit -> still billed once.
            sess.dispatch({"type": "translate_text", "id": "a5-ok1", "text": "hello", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("id") == "a5-ok1" and e.get("type") == "translate_text_done" for e in events))
            assert spy_consume.call_count == 1

            sess.dispatch({"type": "translate_text", "id": "a5-ok2", "text": "hello", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("id") == "a5-ok2" and e.get("type") == "translate_text_done" for e in events))
            assert spy_consume.call_count == 1
            with db_sess() as db:
                assert db.query(UsageDay).filter(UsageDay.user_id == "u-a5").one().request_count == 1


# --- A6: Cancel aborts upstream, no chunk after done, unknown noop ----------


def test_a6_cancel_aborts_upstream_and_unknown_noop(meter_db):
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-a6", consent=True)
        streams: list[_FakeStream] = []

        def _create(**kw):
            if len(streams) == 0:
                s = _FakeStream(
                    [_chunk("第一"), _chunk("第二"), _chunk(None, usage=(10, 5))],
                    block_after=1,
                    raise_on_close=True,
                )
            elif len(streams) == 1:
                s = _FakeStream([_chunk("一"), _chunk("二")], block_after=1)
            else:
                s = _FakeStream([_chunk("完整"), _chunk(None, usage=(10, 5))])
            streams.append(s)
            return s

        sess, events, calls = _make_session(user_id="u-a6", consent_ok=True, create_fn=_create)

        # Cancel of unknown id before any job is a silent no-op.
        sess.dispatch({"type": "cancel_translate_text", "id": "never-existed"})
        assert events == []

        sess.dispatch({"type": "translate_text", "id": "c1", "text": "cancel me", "from": "en", "to": "zh"})
        assert streams or True
        _wait_until(lambda: len(streams) == 1 and streams[0].reached_gate.is_set())

        # Cancel of unknown id does NOT cancel c1.
        sess.dispatch({"type": "cancel_translate_text", "id": "other-id"})
        assert not streams[0].closed

        # Explicit cancel of c1 closes upstream stream and emits cancelled once.
        sess.dispatch({"type": "cancel_translate_text", "id": "c1"})
        _wait_until(lambda: any(e.get("id") == "c1" and e.get("type") == "translate_text_done" for e in events))
        assert streams[0].closed is True

        c1_events = [e for e in events if e.get("id") == "c1"]
        c1_dones = [e for e in c1_events if e.get("type") == "translate_text_done"]
        assert len(c1_dones) == 1
        assert c1_dones[0] == {"type": "translate_text_done", "id": "c1", "ok": False, "reason": "cancelled"}
        done_idx = c1_events.index(c1_dones[0])
        assert done_idx == len(c1_events) - 1  # no chunk after done

        # Not billed.
        with db_sess() as db:
            assert db.query(UsageDay).filter(UsageDay.user_id == "u-a6").count() == 0

        # Cancel without id cancels current job.
        sess.dispatch({"type": "translate_text", "id": "c2", "text": "cancel all", "from": "en", "to": "zh"})
        _wait_until(lambda: len(streams) == 2 and streams[1].reached_gate.is_set())
        sess.dispatch({"type": "cancel_translate_text"})
        _wait_until(lambda: any(e.get("id") == "c2" and e.get("type") == "translate_text_done" for e in events))
        assert streams[1].closed is True
        c2_done = next(e for e in events if e.get("id") == "c2" and e.get("type") == "translate_text_done")
        assert c2_done["reason"] == "cancelled"

        # Cancelled c1 was NOT cached: sending "cancel me" again makes a real upstream call.
        sess.dispatch({"type": "translate_text", "id": "c3", "text": "cancel me", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "c3" and e.get("type") == "translate_text_done" for e in events))
        assert len(calls) == 3
        c3_done = next(e for e in events if e.get("id") == "c3" and e.get("type") == "translate_text_done")
        assert c3_done == {"type": "translate_text_done", "id": "c3", "ok": True, "text": "完整", "cached": False}


# --- A7: Newer different request supersedes in-flight -----------------------


def test_a7_newer_different_request_supersedes_inflight(meter_db):
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-a7", consent=True)
        s1 = _FakeStream([_chunk("旧"), _chunk("内容")], block_after=1)
        s2 = _FakeStream([_chunk("新译文"), _chunk(None, usage=(10, 5))])
        seq = [s1, s2]

        sess, events, calls = _make_session(user_id="u-a7", consent_ok=True, create_fn=lambda **kw: seq.pop(0))
        sess.dispatch({"type": "translate_text", "id": "sup-1", "text": "old text", "from": "en", "to": "zh"})
        _wait_until(lambda: s1.reached_gate.is_set())

        sess.dispatch({"type": "translate_text", "id": "sup-2", "text": "new text", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "sup-2" and e.get("type") == "translate_text_done" for e in events))

        assert s1.closed is True
        sup1_events = [e for e in events if e.get("id") == "sup-1"]
        sup1_dones = [e for e in sup1_events if e.get("type") == "translate_text_done"]
        assert len(sup1_dones) == 1
        assert sup1_dones[0]["reason"] == "superseded"
        assert sup1_events[-1] == sup1_dones[0]

        sup2_done = next(e for e in events if e.get("id") == "sup-2" and e.get("type") == "translate_text_done")
        assert sup2_done == {"type": "translate_text_done", "id": "sup-2", "ok": True, "text": "新译文", "cached": False}
        assert len(calls) == 2

        with db_sess() as db:
            assert db.query(UsageDay).filter(UsageDay.user_id == "u-a7").one().request_count == 1


# --- A8: Coalesce inside hold window ----------------------------------------


def test_a8_coalesce_drops_first_without_upstream(meter_db, monkeypatch):
    monkeypatch.setattr(text_translate, "TEXT_TRANSLATE_COALESCE_S", 0.25)
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-a8", consent=True)
        sess, events, calls = _make_session(
            user_id="u-a8",
            consent_ok=True,
            create_fn=lambda **kw: _FakeStream([_chunk("你好"), _chunk(None, usage=(8, 4))]),
        )
        sess.dispatch({"type": "translate_text", "id": "co-1", "text": "Hel", "from": "en", "to": "zh"})
        time.sleep(0.03)
        sess.dispatch({"type": "translate_text", "id": "co-2", "text": "Hello", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "co-2" and e.get("type") == "translate_text_done" for e in events))

        assert len(calls) == 1
        assert "Hello" in calls[0]["messages"][1]["content"]
        co1_done = next(e for e in events if e.get("id") == "co-1" and e.get("type") == "translate_text_done")
        assert co1_done == {"type": "translate_text_done", "id": "co-1", "ok": False, "reason": "superseded"}
        co2_done = next(e for e in events if e.get("id") == "co-2" and e.get("type") == "translate_text_done")
        assert co2_done == {"type": "translate_text_done", "id": "co-2", "ok": True, "text": "你好", "cached": False}
        with db_sess() as db:
            assert db.query(UsageDay).filter(UsageDay.user_id == "u-a8").one().request_count == 1


# --- A9: Dedupe cache hit + in-flight identical key rebind ------------------


def test_a9_dedupe_sequential_cache_and_inflight_rebind(meter_db, monkeypatch):
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-a9", consent=True)
        blocking = _FakeStream([_chunk("你"), _chunk("好"), _chunk(None, usage=(10, 4))], block_after=1)
        sess, events, calls = _make_session(user_id="u-a9", consent_ok=True, create_fn=lambda **kw: blocking)

        # In-flight identical key: d1 emits first chunk then blocks; d2 rebinds without second upstream.
        sess.dispatch({"type": "translate_text", "id": "d1", "text": "Hello", "from": "en", "to": "zh"})
        _wait_until(lambda: blocking.reached_gate.is_set() and any(e.get("type") == "translate_text_chunk" and e.get("id") == "d1" for e in events))

        sess.dispatch({"type": "translate_text", "id": "d2", "text": "  Hello  ", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "d1" and e.get("type") == "translate_text_done" for e in events))
        assert not blocking.closed  # NOT aborted!

        blocking.gate.set()
        _wait_until(lambda: any(e.get("id") == "d2" and e.get("type") == "translate_text_done" for e in events))

        assert len(calls) == 1
        d1_events = [e for e in events if e.get("id") == "d1"]
        assert d1_events[-1] == {"type": "translate_text_done", "id": "d1", "ok": False, "reason": "superseded"}

        d2_chunks = [e["text"] for e in events if e.get("id") == "d2" and e.get("type") == "translate_text_chunk"]
        d2_done = next(e for e in events if e.get("id") == "d2" and e.get("type") == "translate_text_done")
        assert d2_chunks == ["你", "好"]
        assert d2_done == {"type": "translate_text_done", "id": "d2", "ok": True, "text": "你好", "cached": False}

        with db_sess() as db:
            assert db.query(UsageDay).filter(UsageDay.user_id == "u-a9").one().request_count == 1

        # Sequential identical request -> cache hit: ONLY done{cached:true}, no chunks, no quota, no upstream, no billing.
        before_len = len(events)
        sess.dispatch({"type": "translate_text", "id": "d3", "text": "Hello", "from": "en", "to": "zh"})
        new_events = events[before_len:]
        assert new_events == [{"type": "translate_text_done", "id": "d3", "ok": True, "text": "你好", "cached": True}]
        assert len(calls) == 1
        with db_sess() as db:
            assert db.query(UsageDay).filter(UsageDay.user_id == "u-a9").one().request_count == 1

        # LRU eviction check (max=2).
        monkeypatch.setattr(text_translate, "TEXT_TRANSLATE_CACHE_MAX", 2)
        sess2, ev2, calls2 = _make_session(user_id=None, create_fn=lambda **kw: _FakeStream([_chunk("ok")]))
        for idx, txt in enumerate(("one", "two", "three"), start=1):
            sess2.dispatch({"type": "translate_text", "id": f"lru-{idx}", "text": txt, "from": "en", "to": "zh"})
            _wait_until(lambda i=idx: any(e.get("id") == f"lru-{i}" and e.get("type") == "translate_text_done" for e in ev2))
        assert len(calls2) == 3
        # "one" was evicted; "three" is still cached.
        sess2.dispatch({"type": "translate_text", "id": "lru-hit", "text": "three", "from": "en", "to": "zh"})
        assert any(e.get("id") == "lru-hit" and e.get("cached") is True for e in ev2)
        assert len(calls2) == 3
        sess2.dispatch({"type": "translate_text", "id": "lru-miss", "text": "one", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "lru-miss" and e.get("type") == "translate_text_done" for e in ev2))
        assert len(calls2) == 4


# --- A10: Gates (consent, quota, anonymous) ---------------------------------


def test_a10_gates_consent_quota_and_anonymous(meter_db):
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        # 1. No consent
        _add_user(db_sess, "u-noconsent", consent=False)
        sess_nc, ev_nc, calls_nc = _make_session(user_id="u-noconsent", consent_ok=None)
        sess_nc.dispatch({"type": "translate_text", "id": "g-nc", "text": "Hello", "from": "en", "to": "zh"})
        assert ev_nc == [{"type": "translate_text_done", "id": "g-nc", "ok": False, "reason": "consent"}]
        assert len(calls_nc) == 0

        # 2. Quota refused (daily cost over free cap)
        _add_user(db_sess, "u-over", consent=True)
        with db_sess() as db:
            from server.meter import _day

            db.add(UsageDay(user_id="u-over", day=_day(), cost_usd=9.99))
        sess_q, ev_q, calls_q = _make_session(user_id="u-over", consent_ok=True)
        sess_q.dispatch({"type": "translate_text", "id": "g-q", "text": "Hello", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "g-q" and e.get("type") == "translate_text_done" for e in ev_q))
        assert len(calls_q) == 0
        types = [e.get("type") for e in ev_q]
        assert types == ["quota", "quota_exceeded", "translate_text_done"]
        assert ev_q[1] == {"type": "quota_exceeded", "reason": "daily"}
        assert ev_q[2] == {"type": "translate_text_done", "id": "g-q", "ok": False, "reason": "quota"}

    # 3. Anonymous user_id=None -> works with zero meter calls
    sess_anon, ev_anon, calls_anon = _make_session(user_id=None)
    with (
        mock.patch("server.meter.check_can_generate") as m_chk,
        mock.patch("server.meter.consume_llm") as m_con,
        mock.patch("server.meter.has_recording_consent") as m_cns,
    ):
        sess_anon.dispatch({"type": "translate_text", "id": "g-anon", "text": "Hello", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "g-anon" and e.get("type") == "translate_text_done" for e in ev_anon))
        m_chk.assert_not_called()
        m_con.assert_not_called()
        m_cns.assert_not_called()
    assert len(calls_anon) == 1
    assert any(e.get("id") == "g-anon" and e.get("ok") is True for e in ev_anon)


# --- A11: Validation table --------------------------------------------------


@pytest.mark.parametrize(
    "msg,expected_id,expected_reason",
    [
        ({"type": "translate_text", "text": "hi", "from": "en", "to": "zh"}, "", "bad_request"),
        ({"type": "translate_text", "id": "", "text": "hi", "from": "en", "to": "zh"}, "", "bad_request"),
        ({"type": "translate_text", "id": 123, "text": "hi", "from": "en", "to": "zh"}, "", "bad_request"),
        ({"type": "translate_text", "id": "a" * 65, "text": "hi", "from": "en", "to": "zh"}, "", "bad_request"),
        ({"type": "translate_text", "id": "bad id!", "text": "hi", "from": "en", "to": "zh"}, "", "bad_request"),
        ({"type": "translate_text", "id": "ok-id\n", "text": "hi", "from": "en", "to": "zh"}, "", "bad_request"),
        ({"type": "translate_text", "id": "v1", "text": 123, "from": "en", "to": "zh"}, "v1", "bad_request"),
        ({"type": "translate_text", "id": "v2", "text": None, "from": "en", "to": "zh"}, "v2", "bad_request"),
        ({"type": "translate_text", "id": "v3", "text": "hi", "from": 123, "to": "zh"}, "v3", "bad_request"),
        ({"type": "translate_text", "id": "v4", "text": "hi", "from": "en", "to": None}, "v4", "bad_request"),
        ({"type": "translate_text", "id": "v5", "text": "", "from": "en", "to": "zh"}, "v5", "empty"),
        ({"type": "translate_text", "id": "v6", "text": "  \t\n ", "from": "en", "to": "zh"}, "v6", "empty"),
        ({"type": "translate_text", "id": "v7", "text": "a" * 4001, "from": "en", "to": "zh"}, "v7", "too_long"),
        ({"type": "translate_text", "id": "v8", "text": "hi", "from": "xx", "to": "zh"}, "v8", "bad_lang"),
        ({"type": "translate_text", "id": "v9", "text": "hi", "from": "ZH", "to": "zh"}, "v9", "bad_lang"),
        ({"type": "translate_text", "id": "v10", "text": "hi", "from": "en", "to": "auto"}, "v10", "bad_lang"),
        ({"type": "translate_text", "id": "v11", "text": "hi", "from": "auto", "to": "xx"}, "v11", "bad_lang"),
        ({"type": "translate_text", "id": "v12", "text": "hi", "from": "auto", "to": ""}, "v12", "bad_lang"),
    ],
)
def test_a11_validation_table(msg, expected_id, expected_reason):
    sess, events, calls = _make_session(user_id=None)
    sess.dispatch(msg)
    assert events == [{"type": "translate_text_done", "id": expected_id, "ok": False, "reason": expected_reason}]
    assert len(calls) == 0


def test_a11_exact_max_chars_allowed():
    sess, events, calls = _make_session(user_id=None)
    sess.dispatch({"type": "translate_text", "id": "v-max", "text": "a" * 4000, "from": "en", "to": "zh"})
    _wait_until(lambda: any(e.get("id") == "v-max" and e.get("type") == "translate_text_done" for e in events))
    assert len(calls) == 1
    assert any(e.get("id") == "v-max" and e.get("ok") is True for e in events)


# --- A12: Rate limit (cancelled starts still count) -------------------------


def test_a12_rate_limit_and_cancelled_starts_count(meter_db, monkeypatch):
    monkeypatch.setattr(text_translate, "TEXT_TRANSLATE_MAX_PER_MIN", 3)
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-a12", consent=True)
        blocking = _FakeStream([_chunk("p1"), _chunk("p2")], block_after=1)
        counter = {"n": 0}

        def _create(**kw):
            counter["n"] += 1
            if counter["n"] == 3:
                return blocking
            return _FakeStream([_chunk(f"ok-{counter['n']}"), _chunk(None, usage=(5, 2))])

        sess, events, calls = _make_session(user_id="u-a12", consent_ok=True, create_fn=_create)

        # 2 completed starts
        for idx in (1, 2):
            sess.dispatch({"type": "translate_text", "id": f"rl-{idx}", "text": f"text {idx}", "from": "en", "to": "zh"})
            _wait_until(lambda i=idx: any(e.get("id") == f"rl-{i}" and e.get("type") == "translate_text_done" for e in events))

        # 3rd start is cancelled mid-stream — MUST still count toward the 3/min cap.
        sess.dispatch({"type": "translate_text", "id": "rl-3", "text": "text 3", "from": "en", "to": "zh"})
        _wait_until(lambda: blocking.reached_gate.is_set())
        sess.dispatch({"type": "cancel_translate_text", "id": "rl-3"})
        _wait_until(lambda: any(e.get("id") == "rl-3" and e.get("type") == "translate_text_done" for e in events))

        # 4th start on same user (even on a second connection) -> rate_limited, no upstream.
        sess2, events2, calls2 = _make_session(user_id="u-a12", consent_ok=True)
        sess2.dispatch({"type": "translate_text", "id": "rl-4", "text": "text 4", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "rl-4" and e.get("type") == "translate_text_done" for e in events2))
        assert events2 == [{"type": "translate_text_done", "id": "rl-4", "ok": False, "reason": "rate_limited"}]
        assert len(calls2) == 0
        assert len(calls) == 3

        # Anonymous rate limit is per-translator.
        sess_a, ev_a, calls_a = _make_session(user_id=None)
        for idx in (1, 2, 3):
            sess_a.dispatch({"type": "translate_text", "id": f"an-{idx}", "text": f"anon {idx}", "from": "en", "to": "zh"})
            _wait_until(lambda i=idx: any(e.get("id") == f"an-{i}" and e.get("type") == "translate_text_done" for e in ev_a))
        sess_a.dispatch({"type": "translate_text", "id": "an-4", "text": "anon 4", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "an-4" and e.get("type") == "translate_text_done" for e in ev_a))
        assert any(e.get("id") == "an-4" and e.get("reason") == "rate_limited" for e in ev_a)
        assert len(calls_a) == 3


# --- A13: Isolation from live pipeline + Session.close() --------------------


def test_a13_isolation_and_session_close():
    events: list[dict] = []
    cfg = {
        "llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "temperature": 0.5, "max_tokens": 1600},
        "stt": {},
        "ui": {},
    }
    blocking = _FakeStream([_chunk("part"), _chunk("rest")], block_after=1, raise_on_close=True)
    sess = Session(events.append, cfg, {"DEEPSEEK_API_KEY": "test-key"}, user_id=None)
    sess.pipeline.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: blocking))
    )

    # Simulate an active live pipeline stream.
    sess.pipeline._gen_seq = 7
    sess.pipeline._cancel.clear()
    sess._busy = True

    sess.dispatch({"type": "translate_text", "id": "iso-1", "text": "hello", "from": "en", "to": "zh"})
    _wait_until(lambda: blocking.reached_gate.is_set())

    # Text translation did not touch pipeline or Session busy state.
    assert sess.pipeline._gen_seq == 7
    assert sess.pipeline._cancel.is_set() is False
    assert sess._busy is True

    # Session.close() cancels in-flight text translation with session_closed and closes its stream.
    sess.close()
    assert blocking.closed is True
    dones = [e for e in events if e.get("id") == "iso-1" and e.get("type") == "translate_text_done"]
    assert dones == [{"type": "translate_text_done", "id": "iso-1", "ok": False, "reason": "session_closed"}]


# --- A14: Dispatch wiring + unknown command unchanged -----------------------


def test_a14_dispatch_wiring_and_unknown_unchanged():
    sess, events, _calls = _make_session(user_id=None)
    tr1 = sess._text_translator()
    tr2 = sess._text_translator()
    assert tr1 is tr2

    sess.dispatch({"type": "unknown_xyz_cmd"})
    assert events == [{"type": "error", "text": "Unknown command: unknown_xyz_cmd"}]


def test_log_written_before_terminal_done_all_paths(caplog, meter_db):
    """Every terminal path must log before emitting translate_text_done, preserving chunk->quota->done."""
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-logorder", consent=True)
        streams: list[_FakeStream] = []
        mode = {"step": "ok"}

        def _create(**kw):
            step = mode["step"]
            if step == "ok":
                return _FakeStream([_chunk("你好"), _chunk(None, usage=(10, 5))])
            if step == "block":
                s = _FakeStream([_chunk("第一"), _chunk("第二")], block_after=1)
                streams.append(s)
                return s
            if step == "boom":
                raise RuntimeError("upstream down")
            if step == "empty":
                return _FakeStream([_chunk("<think>hidden</think>")])
            raise AssertionError(f"unexpected step {step}")

        sess, events, _calls = _make_session(user_id="u-logorder", consent_ok=True, create_fn=_create)
        logs_at_done: dict[str, list[str]] = {}

        def _recording_emit(ev: dict):
            if ev.get("type") == "translate_text_done":
                logs_at_done[ev["id"]] = [r.getMessage() for r in list(caplog.records)]
            events.append(ev)

        sess.emit = _recording_emit

        def _wait_done_and_log(req_id: str) -> None:
            _wait_until(
                lambda: any(e.get("id") == req_id and e.get("type") == "translate_text_done" for e in events)
            )
            _wait_until(
                lambda: any(f"text_translate id={req_id} " in r.getMessage() for r in list(caplog.records))
            )

        with caplog.at_level("INFO", logger="nod"):
            # 1. Success path: chunk -> quota -> done, log already present at done.
            sess.dispatch({"type": "translate_text", "id": "lo-ok", "text": "Hello", "from": "en", "to": "zh"})
            _wait_done_and_log("lo-ok")
            assert [e["type"] for e in events] == ["translate_text_chunk", "quota", "translate_text_done"]
            assert any("text_translate id=lo-ok " in m and "outcome=ok " in m for m in logs_at_done["lo-ok"])

            # 2. Cache hit.
            sess.dispatch({"type": "translate_text", "id": "lo-cache", "text": "Hello", "from": "en", "to": "zh"})
            _wait_done_and_log("lo-cache")
            assert any("text_translate id=lo-cache " in m and "outcome=cached " in m for m in logs_at_done["lo-cache"])

            # 3. Reject path.
            sess.dispatch({"type": "translate_text", "id": "lo-bad", "text": "Hello", "from": "en", "to": "auto"})
            _wait_done_and_log("lo-bad")
            assert any("text_translate id=lo-bad " in m and "outcome=bad_lang " in m for m in logs_at_done["lo-bad"])

            # 4. Cancel path (_cancel_job_locked via cancel).
            mode["step"] = "block"
            sess.dispatch({"type": "translate_text", "id": "lo-cancel", "text": "Cancel me", "from": "en", "to": "zh"})
            _wait_until(lambda: len(streams) == 1 and streams[0].reached_gate.is_set())
            sess.dispatch({"type": "cancel_translate_text", "id": "lo-cancel"})
            _wait_done_and_log("lo-cancel")
            assert any("text_translate id=lo-cancel " in m and "outcome=cancelled " in m for m in logs_at_done["lo-cancel"])

            # 5. Cancel-all path (_cancel_job_locked via cancel_all).
            sess.dispatch({"type": "translate_text", "id": "lo-call", "text": "Cancel all", "from": "en", "to": "zh"})
            _wait_until(lambda: len(streams) == 2 and streams[1].reached_gate.is_set())
            sess.dispatch({"type": "cancel_translate_text"})
            _wait_done_and_log("lo-call")
            assert any("text_translate id=lo-call " in m and "outcome=cancelled " in m for m in logs_at_done["lo-call"])

            # 6. In-flight identical-key rebind path (superseded old id + ok new id).
            sess.dispatch({"type": "translate_text", "id": "lo-rb1", "text": "Rebind me", "from": "en", "to": "zh"})
            _wait_until(lambda: len(streams) == 3 and streams[2].reached_gate.is_set())
            sess.dispatch({"type": "translate_text", "id": "lo-rb2", "text": "Rebind me", "from": "en", "to": "zh"})
            _wait_done_and_log("lo-rb1")
            assert any("text_translate id=lo-rb1 " in m and "outcome=superseded " in m for m in logs_at_done["lo-rb1"])
            streams[2].gate.set()
            _wait_done_and_log("lo-rb2")
            assert any("text_translate id=lo-rb2 " in m and "outcome=ok " in m for m in logs_at_done["lo-rb2"])

            # 7. Supersede path (_cancel_job_locked via translate) + upstream failure (_fail_job).
            sess.dispatch({"type": "translate_text", "id": "lo-sup", "text": "Old text", "from": "en", "to": "zh"})
            _wait_until(lambda: len(streams) == 4 and streams[3].reached_gate.is_set())
            mode["step"] = "boom"
            sess.dispatch({"type": "translate_text", "id": "lo-unavail", "text": "New text", "from": "en", "to": "zh"})
            _wait_done_and_log("lo-sup")
            _wait_done_and_log("lo-unavail")
            assert any("text_translate id=lo-sup " in m and "outcome=superseded " in m for m in logs_at_done["lo-sup"])
            assert any("text_translate id=lo-unavail " in m and "outcome=unavailable " in m for m in logs_at_done["lo-unavail"])

            # 8. Empty answer path.
            mode["step"] = "empty"
            sess.dispatch({"type": "translate_text", "id": "lo-empty", "text": "Empty please", "from": "en", "to": "zh"})
            _wait_done_and_log("lo-empty")
            assert any("text_translate id=lo-empty " in m and "outcome=failed " in m for m in logs_at_done["lo-empty"])


# --- A15: finish_reason="length" -> truncated done, billed once, not cached -


def test_a15_deepseek_finish_reason_length_truncated_done(meter_db):
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-trunc", consent=True)
        streams: list[_FakeStream] = []

        def _create(**kw):
            if not streams:
                # finish_reason arrives on the last content-bearing choice.
                s = _FakeStream([
                    _chunk("半句"),
                    _chunk("译完", finish_reason="length", usage=(30, 40)),
                ])
            else:
                # Second identical request must start a fresh upstream stream.
                s = _FakeStream([_chunk("完整译"), _chunk(None, usage=(30, 10))])
            streams.append(s)
            return s

        sess, events, calls = _make_session(user_id="u-trunc", consent_ok=True, create_fn=_create)
        with mock.patch("server.meter.consume_llm", wraps=consume_llm) as spy_consume:
            sess.dispatch({"type": "translate_text", "id": "tr-1", "text": "Truncate me", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("id") == "tr-1" and e.get("type") == "translate_text_done" for e in events))
            spy_consume.assert_called_once_with("u-trunc", None, 30, 40)

        tr1_done = next(e for e in events if e.get("id") == "tr-1" and e.get("type") == "translate_text_done")
        assert tr1_done == {
            "type": "translate_text_done",
            "id": "tr-1",
            "ok": True,
            "text": "半句译完",
            "cached": False,
            "truncated": True,
        }
        assert "".join(e["text"] for e in events if e.get("type") == "translate_text_chunk" and e.get("id") == "tr-1") == "半句译完"
        quota_events = [e for e in events if e.get("type") == "quota"]
        assert len(quota_events) == 1
        assert quota_events[0]["ok"] is True
        with db_sess() as db:
            assert db.query(UsageDay).filter(UsageDay.user_id == "u-trunc").one().request_count == 1

        # A truncated answer is NOT cached: the identical retry goes upstream again
        # instead of serving a truncated cache hit as a clean ok:true.
        events.clear()
        sess.dispatch({"type": "translate_text", "id": "tr-2", "text": "Truncate me", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "tr-2" and e.get("type") == "translate_text_done" for e in events))
        assert len(calls) == 2
        tr2_done = next(e for e in events if e.get("id") == "tr-2" and e.get("type") == "translate_text_done")
        assert tr2_done == {"type": "translate_text_done", "id": "tr-2", "ok": True, "text": "完整译", "cached": False}

        # finish_reason may also arrive on a choice carrying no new content.
        sess2, events2, _calls2 = _make_session(
            user_id=None,
            create_fn=lambda **kw: _FakeStream([_chunk("部分"), _chunk(None, finish_reason="length")]),
        )
        sess2.dispatch({"type": "translate_text", "id": "tr-3", "text": "Partial", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "tr-3" and e.get("type") == "translate_text_done" for e in events2))
        assert next(e for e in events2 if e.get("id") == "tr-3" and e.get("type") == "translate_text_done") == {
            "type": "translate_text_done",
            "id": "tr-3",
            "ok": True,
            "text": "部分",
            "cached": False,
            "truncated": True,
        }


def test_a15_ollama_finish_reason_length_truncated_done(meter_db, monkeypatch):
    monkeypatch.setenv("OLLAMA_API_KEY", "test-ollama-key")
    sse_lines = [
        'data: {"choices":[{"delta":{"content":"半句"}}]}',
        'data: {"choices":[{"delta":{"content":""},"finish_reason":"length"}],'
        '"usage":{"prompt_tokens":30,"completion_tokens":40}}',
        "data: [DONE]",
    ]
    sent = {"count": 0}

    class _OllamaResponse:
        status_code = 200

        def __init__(self):
            self.request = SimpleNamespace()
            self.closed = False

        def iter_lines(self):
            return iter(sse_lines)

        def close(self):
            self.closed = True

    class _OllamaClient:
        def __init__(self, *args, **kwargs):
            pass

        def build_request(self, *args, **kwargs):
            return SimpleNamespace()

        def send(self, *args, **kwargs):
            sent["count"] += 1
            return _OllamaResponse()

        def close(self):
            pass

    monkeypatch.setattr("server.ollama_llm.httpx.Client", _OllamaClient)

    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-trunc-o", consent=True)
        sess, events, calls = _make_session(user_id="u-trunc-o", consent_ok=True)
        with mock.patch("server.meter.consume_llm", wraps=consume_llm) as spy_consume:
            sess.dispatch({"type": "translate_text", "id": "ort-1", "text": "Truncate me too", "from": "en", "to": "zh"})
            _wait_until(lambda: any(e.get("id") == "ort-1" and e.get("type") == "translate_text_done" for e in events))
            spy_consume.assert_called_once_with("u-trunc-o", None, 30, 40)

        assert sent["count"] == 1
        assert calls == []  # stream really came from Ollama, not the DeepSeek leg
        done = next(e for e in events if e.get("id") == "ort-1" and e.get("type") == "translate_text_done")
        assert done == {
            "type": "translate_text_done",
            "id": "ort-1",
            "ok": True,
            "text": "半句",
            "cached": False,
            "truncated": True,
        }
        quota_events = [e for e in events if e.get("type") == "quota"]
        assert len(quota_events) == 1
        assert quota_events[0]["ok"] is True
        with db_sess() as db:
            assert db.query(UsageDay).filter(UsageDay.user_id == "u-trunc-o").one().request_count == 1


def test_a15_finish_reason_stop_stays_clean_done():
    for finish_reason in ("stop", None):
        req_id = f"clean-{finish_reason}"

        def _create(fr=finish_reason, **kw):
            return _FakeStream([_chunk("好"), _chunk(None, usage=(5, 3), finish_reason=fr)])

        sess, events, _calls = _make_session(user_id=None, create_fn=_create)
        sess.dispatch({"type": "translate_text", "id": req_id, "text": f"Hello {finish_reason}", "from": "en", "to": "zh"})
        _wait_until(lambda i=req_id: any(e.get("id") == i and e.get("type") == "translate_text_done" for e in events))
        done = next(e for e in events if e.get("id") == req_id and e.get("type") == "translate_text_done")
        assert done == {"type": "translate_text_done", "id": req_id, "ok": True, "text": "好", "cached": False}
        assert "truncated" not in done


# --- A16: _emit_chunk cancel / done_sent / finished guard -------------------


def test_a16_emit_chunk_guard_blocks_cancelled_done_finished():
    sess, events, _calls = _make_session(user_id=None)
    tr = sess._text_translator()

    def _job(req_id: str, text: str) -> text_translate._Job:
        return text_translate._Job(
            req_id=req_id,
            text=text,
            from_lang="en",
            to_lang="zh",
            key=(text, "en", "zh"),
        )

    # Positive control: the guard is not simply "always False".
    live = _job("gc-live", "live")
    assert tr._emit_chunk(live, "先到") is True
    assert live.accumulated == "先到"
    assert events == [{"type": "translate_text_chunk", "id": "gc-live", "text": "先到"}]

    # 1. cancel_event set (a cancel landing in the sanitizer.feed -> emit window).
    cancelled = _job("gc-cancel", "cancelled")
    cancelled.cancel_event.set()
    assert tr._emit_chunk(cancelled, "后到") is False
    assert cancelled.accumulated == ""
    assert not any(e.get("id") == "gc-cancel" for e in events)

    # 2. done_sent after a real terminal done frame: no chunk may follow it.
    done_job = _job("gc-done", "done")
    tr._fail_job(done_job, "cancelled")
    assert done_job.done_sent is True and done_job.finished is True
    assert events[-1] == {"type": "translate_text_done", "id": "gc-done", "ok": False, "reason": "cancelled"}
    assert tr._emit_chunk(done_job, "后到") is False
    assert done_job.accumulated == ""
    assert [e for e in events if e.get("id") == "gc-done"] == [
        {"type": "translate_text_done", "id": "gc-done", "ok": False, "reason": "cancelled"}
    ]

    # 3. done_sent alone blocks too (separate disjunct from the flags above).
    done_sent_only = _job("gc-done-sent", "done-sent")
    done_sent_only.done_sent = True
    assert tr._emit_chunk(done_sent_only, "后到") is False
    assert done_sent_only.accumulated == ""
    assert not any(e.get("id") == "gc-done-sent" for e in events)

    # 4. finished alone blocks too.
    finished = _job("gc-finished", "finished")
    finished.finished = True
    assert tr._emit_chunk(finished, "后到") is False
    assert finished.accumulated == ""
    assert not any(e.get("id") == "gc-finished" for e in events)


# --- A17: Session.park() cancels in-flight translate_text, no billing --------


def test_a17_park_cancels_inflight_translate_and_does_not_bill(meter_db):
    """Parking a session must cancel the in-flight job (reason session_parked) and not bill it.

    Mutation guard: an empty ``Session.park()`` body fails every assertion below.
    """
    _engine, db_sess = meter_db
    with mock.patch("server.meter.db_session", db_sess):
        _add_user(db_sess, "u-park", consent=True)
        streams: list[_FakeStream] = []

        def _create(**kw):
            s = _FakeStream(
                [_chunk("第一"), _chunk("第二"), _chunk(None, usage=(10, 5))],
                block_after=1,
                raise_on_close=True,
            )
            streams.append(s)
            return s

        sess, events, _calls = _make_session(user_id="u-park", consent_ok=True, create_fn=_create)
        with mock.patch("server.meter.consume_llm", wraps=consume_llm) as spy_consume:
            sess.dispatch({"type": "translate_text", "id": "park-1", "text": "park me", "from": "en", "to": "zh"})
            _wait_until(lambda: streams and streams[0].reached_gate.is_set())
            assert streams[0].closed is False

            sess.park()

            _wait_until(
                lambda: any(e.get("id") == "park-1" and e.get("type") == "translate_text_done" for e in events)
            )
            assert streams[0].closed is True
            dones = [e for e in events if e.get("id") == "park-1" and e.get("type") == "translate_text_done"]
            assert dones == [
                {"type": "translate_text_done", "id": "park-1", "ok": False, "reason": "session_parked"}
            ]
            assert not any(e.get("type") == "quota" for e in events)
            assert not any(e.get("type") == "quota_exceeded" for e in events)

            # Releasing the blocked stream after park must still not reach billing.
            streams[0].gate.set()
            time.sleep(0.1)
            assert spy_consume.call_count == 0
            assert not any(e.get("type") == "quota" for e in events)

            with db_sess() as db:
                assert db.query(UsageDay).filter(UsageDay.user_id == "u-park").count() == 0
                assert db.query(HistoryItem).count() == 0


def test_a17_park_does_not_act_like_close():
    """Park keeps the session resumable; Session.close() keeps its session_closed behaviour."""
    events: list[dict] = []
    cfg = {
        "llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "temperature": 0.5, "max_tokens": 1600},
        "stt": {},
        "ui": {},
    }
    parked_stream = _FakeStream([_chunk("part"), _chunk("rest")], block_after=1, raise_on_close=True)
    sess = Session(events.append, cfg, {"DEEPSEEK_API_KEY": "test-key"}, user_id=None)
    sess.pipeline.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: parked_stream))
    )

    # Simulate an active live pipeline stream (same setup as test_a13).
    sess.pipeline._gen_seq = 7
    sess.pipeline._cancel.clear()
    sess._busy = True

    sess.dispatch({"type": "translate_text", "id": "park-2", "text": "hello", "from": "en", "to": "zh"})
    _wait_until(lambda: parked_stream.reached_gate.is_set())

    sess.park()
    _wait_until(lambda: any(e.get("id") == "park-2" and e.get("type") == "translate_text_done" for e in events))

    assert sess._closed is False
    assert sess.pipeline._gen_seq == 7
    assert sess.pipeline._cancel.is_set() is False
    assert sess._busy is True
    assert parked_stream.closed is True
    assert [e for e in events if e.get("id") == "park-2" and e.get("type") == "translate_text_done"] == [
        {"type": "translate_text_done", "id": "park-2", "ok": False, "reason": "session_parked"}
    ]

    # Session.close() is unchanged: a separate in-flight job still ends as session_closed.
    closed_stream = _FakeStream([_chunk("x"), _chunk("y")], block_after=1, raise_on_close=True)
    sess.pipeline.client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: closed_stream))
    )
    sess.dispatch({"type": "translate_text", "id": "park-2b", "text": "bye", "from": "en", "to": "zh"})
    _wait_until(lambda: closed_stream.reached_gate.is_set())
    sess.close()
    assert closed_stream.closed is True
    assert [e for e in events if e.get("id") == "park-2b" and e.get("type") == "translate_text_done"] == [
        {"type": "translate_text_done", "id": "park-2b", "ok": False, "reason": "session_closed"}
    ]


def test_a17_park_without_translator_or_job_is_noop():
    sess, events, _calls = _make_session(user_id=None)
    with mock.patch("server.meter.consume_llm", wraps=consume_llm) as spy_consume:
        # No translator object at all: no-op, no raise, no events.
        sess.park()
        assert events == []

        # Completed job: park must not emit a second terminal frame.
        sess.dispatch({"type": "translate_text", "id": "park-3", "text": "done already", "from": "en", "to": "zh"})
        _wait_until(lambda: any(e.get("id") == "park-3" and e.get("type") == "translate_text_done" for e in events))
        before = list(events)
        sess.park()
        assert events == before
        assert spy_consume.call_count == 0


def test_a17_ws_park_hook_calls_session_park_before_uplink_park():
    """Wiring mutation guard: removing session.park() from the /ws park branch fails here."""
    from server import app as app_mod

    src = inspect.getsource(app_mod.ws_endpoint)
    start = src.index("if uplink.should_park(session):")
    uplink_park_at = src.index("uplink.park(session)", start)
    branch = src[start:uplink_park_at]

    assert "session.park()" in branch, "the /ws park branch must call session.park()"
    assert branch.index("session._control_lost_at") < branch.index("session._detach_control_emit()")
    assert branch.index("session._detach_control_emit()") < branch.index("session.park()")

    # The branch still parks the uplink and returns without closing the session.
    tail = src[uplink_park_at : src.index("uplink.unregister", uplink_park_at)]
    assert "uplink.park(session)" in tail
    assert "return" in tail
    assert "session.close()" not in tail

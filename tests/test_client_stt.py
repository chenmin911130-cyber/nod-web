"""Tests for SV-T2 client transcript ingestion over the control WebSocket."""

from __future__ import annotations

import logging
import os
import threading
import time
import unittest
from unittest import mock

from server.app import PCM_ACCEPTED, STATUS_LISTEN, Session, _reset_live_stt
from server.client_stt import (
    CLIENT_STT_UNAVAILABLE_MSG,
    MAX_LINES,
    MAX_PARTIALS_PER_SEC,
    MAX_TEXT_LEN,
    ClientSttError,
    ClientSttListener,
    ClientSttState,
    client_stt_enabled,
    lang_from_locale,
    parse_client_stt,
    parse_start_options,
)
from server.settings import LISTEN_ZERO_PCM_SECONDS
from tests.test_meeting_merge import _Clock, _events, _session, _wait_for
from tests.test_meeting_revision_scope import _wait_open, _wait_pending


def _make_session(workspace: str = "meeting", **overrides) -> Session:
    sess = _session(**overrides)
    sess._workspace = workspace
    sess._listen_wanted = False
    sess._listen_starting = False
    sess._listen_gen = 0
    sess._stt_stream_gen = 0
    sess._listen_mu = threading.RLock()
    sess._pcm_in_lock = threading.Lock()
    sess._pcm_hold = bytearray()
    sess._stt_pending_pcm = b""
    sess._mic_muted = False
    sess._listen_mic = "phone"
    sess._idle_check_at = 0.0
    sess._listen_ended = False
    sess._listen_flush_done = False
    sess._listen_flush_seq = 0
    sess._listen_flush_history_ok = True
    sess._listen_flush_client_id = None
    sess._stop_flushing = False
    sess._stt_line_by_turn = {}
    sess._watch_copy_original = {}
    sess._watch_copy_order = {}
    sess._watch_copy_next_order = 0
    sess._watch_copy_ask = ""
    sess._translate_carry = ""
    sess._carry_mu = threading.Lock()
    sess._carry_timer = None
    sess._carry_seq = 0
    sess._carry_created_mono = 0.0
    sess._carry_max_ms = 0
    sess._client_stt = None
    sess._closed = False
    sess._pcm_unmetered = 0
    sess._busy = False
    sess._busy_lock = threading.Lock()
    sess._busy_token = None
    sess._ensure_consent = lambda: True
    sess._ensure_usage = lambda: True
    sess._has_consent = lambda: True
    sess._offer_save_history = mock.Mock()
    sess._flush_cloud_archive = mock.Mock()
    sess._archive_append = mock.Mock()
    sess._emit_watch_copy = mock.Mock()
    sess._start_voice_translate = mock.Mock()
    sess._qa_schedule_judge = mock.Mock()
    sess.pipeline.assemblyai_key = lambda: ""
    sess.pipeline._cancel = threading.Event()
    sess.pipeline.judge_qa = mock.Mock()
    sess.pipeline.process_text = mock.Mock()
    for k, v in overrides.items():
        setattr(sess, k, v)
    return sess


class ClientSttCrossSessionTests(unittest.TestCase):
    """Cross-session isolation: session A's state must never leak into session B."""

    def setUp(self) -> None:
        _reset_live_stt()

    def tearDown(self) -> None:
        _reset_live_stt()

    def test_cross_session_a_lines_never_leak_into_b(self) -> None:
        sess = _make_session(workspace="meeting")
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "sid-A",
                "stt_locale": "zh-CN",
            }
        )
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "sid-A",
                "seq": 1,
                "kind": "line",
                "id": 0,
                "rev": 1,
                "text": "第一场会议第一句。",
                "final": True,
                "reason": "terminator",
                "start_ms": 0,
                "end_ms": 1500,
            }
        )
        _wait_for(sess, "question", 1)
        sess.stop_listen()

        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "sid-B",
                "stt_locale": "zh-CN",
            }
        )
        before = len(sess.emit.events)
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "sid-A",
                "seq": 2,
                "kind": "line",
                "id": 0,
                "rev": 2,
                "text": "第一场过期修改。",
                "final": True,
                "reason": "final",
                "start_ms": 0,
                "end_ms": 1600,
            }
        )
        time.sleep(0.05)
        self.assertEqual(len(sess.emit.events), before)

        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "sid-B",
                "seq": 1,
                "kind": "line",
                "id": 0,
                "rev": 1,
                "text": "第二场会议第一句。",
                "final": True,
                "reason": "terminator",
                "start_ms": 0,
                "end_ms": 1400,
            }
        )
        _wait_for(sess, "question", 2)
        qs = _events(sess, "question")
        self.assertEqual(qs[0]["text"], "第一场会议第一句。")
        self.assertEqual(qs[1]["text"], "第二场会议第一句。")
        self.assertNotEqual(qs[0]["id"], qs[1]["id"])
        sess.stop_listen()


class ClientSttPureValidationTests(unittest.TestCase):
    def test_lang_from_locale(self) -> None:
        cases = [
            ("zh-CN", "zh"),
            ("ja-JP", "ja"),
            ("en-US", "en"),
            ("zh_Hant_TW", "zh"),
            ("JA", "ja"),
            ("es", "es"),
            ("pt_BR", "pt"),
            ("", ""),
        ]
        for loc, expected in cases:
            with self.subTest(loc=loc):
                self.assertEqual(lang_from_locale(loc), expected)

    def test_client_stt_enabled_env_values(self) -> None:
        for val in ("0", "false", "FALSE", "off", "Off", "no", " NO "):
            with mock.patch.dict(os.environ, {"NOD_CLIENT_STT": val}):
                self.assertFalse(client_stt_enabled(), msg=val)
        for val in ("1", "true", "on", "yes", ""):
            with mock.patch.dict(os.environ, {"NOD_CLIENT_STT": val}):
                self.assertTrue(client_stt_enabled(), msg=val)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NOD_CLIENT_STT", None)
            self.assertTrue(client_stt_enabled())

    def test_parse_start_options(self) -> None:
        self.assertIsNone(parse_start_options(None, None, None))
        self.assertIsNone(parse_start_options("cloud", "bad sid!", "bad"))
        self.assertIsNone(parse_start_options("other", None, None))
        self.assertIsNone(parse_start_options(123, None, None))

        opts = parse_start_options("client", "stt-7f3a:1.0_x", "zh-CN")
        assert opts is not None
        self.assertEqual((opts.sid, opts.locale, opts.lang), ("stt-7f3a:1.0_x", "zh-CN", "zh"))

        invalid_cases = [
            ("", "zh-CN", "invalid_sid"),
            ("a" * 65, "zh-CN", "invalid_sid"),
            ("bad sid", "zh-CN", "invalid_sid"),
            ("bad/sid", "zh-CN", "invalid_sid"),
            ("sid\n", "zh-CN", "invalid_sid"),
            (123, "zh-CN", "invalid_sid"),
            (None, "zh-CN", "invalid_sid"),
            ("stt-1", "", "invalid_locale"),
            ("stt-1", "z", "invalid_locale"),
            ("stt-1", "a" * 36, "invalid_locale"),
            ("stt-1", "zh CN", "invalid_locale"),
            ("stt-1", "zh/CN", "invalid_locale"),
            ("stt-1", "--", "invalid_locale"),
            ("stt-1", None, "invalid_locale"),
        ]
        for sid, locale, reason in invalid_cases:
            with self.subTest(sid=sid, locale=locale):
                with self.assertRaises(ClientSttError) as ctx:
                    parse_start_options("client", sid, locale)
                self.assertEqual(ctx.exception.reason, reason)

        with mock.patch.dict(os.environ, {"NOD_CLIENT_STT": "0"}):
            with self.assertRaises(ClientSttError) as ctx:
                parse_start_options("client", "stt-1", "zh-CN")
            self.assertEqual(ctx.exception.reason, "disabled")

    def test_parse_wire_samples_valid(self) -> None:
        samples = [
            {
                "type": "client_stt",
                "sid": "stt-7f3a",
                "seq": 12,
                "kind": "partial",
                "text": "今天我们讲第三",
                "start_ms": 0,
                "end_ms": 1800,
            },
            {
                "type": "client_stt",
                "sid": "stt-7f3a",
                "seq": 13,
                "kind": "line",
                "id": 0,
                "rev": 1,
                "text": "今天我们讲第三章。",
                "final": False,
                "reason": "terminator",
                "start_ms": 0,
                "end_ms": 2400,
                "conf": 0.91,
            },
            {
                "type": "client_stt",
                "sid": "stt-7f3a",
                "seq": 40,
                "kind": "line",
                "id": 0,
                "rev": 2,
                "text": "今天我们讲第三章，",
                "final": True,
                "reason": "final",
                "start_ms": 0,
                "end_ms": 2400,
                "conf": 0.95,
            },
            {
                "type": "client_stt",
                "sid": "stt-7f3a",
                "seq": 41,
                "kind": "line",
                "id": 1,
                "rev": 2,
                "text": "",
                "removed": True,
                "start_ms": 2400,
                "end_ms": 2900,
            },
            {"type": "client_stt", "sid": "stt-7f3a", "seq": 50, "kind": "hb"},
            {
                "type": "client_stt",
                "sid": "stt-7f3a",
                "seq": 51,
                "kind": "partial",
                "text": "",
                "start_ms": 2900,
                "end_ms": 2900,
            },
        ]
        parsed = [parse_client_stt(s) for s in samples]
        self.assertEqual(parsed[0].kind, "partial")
        self.assertEqual(parsed[1].conf, 0.91)
        self.assertEqual(parsed[2].final, True)
        self.assertEqual(parsed[3].removed, True)
        self.assertEqual(parsed[4].kind, "hb")
        self.assertEqual(parsed[5].text, "")

    def test_parse_client_stt_invalid_table(self) -> None:
        base_line = {
            "type": "client_stt",
            "sid": "stt-7f3a",
            "seq": 1,
            "kind": "line",
            "id": 0,
            "rev": 1,
            "text": "hello",
            "final": False,
            "reason": "terminator",
            "start_ms": 0,
            "end_ms": 1000,
            "conf": 0.8,
        }
        base_partial = {
            "type": "client_stt",
            "sid": "stt-7f3a",
            "seq": 1,
            "kind": "partial",
            "text": "hi",
            "start_ms": 0,
            "end_ms": 500,
        }
        invalid_msgs: list[tuple[str, object]] = [
            ("non_dict", "hello"),
            ("list", []),
            ("bad_type", {**base_line, "type": "other"}),
            ("missing_sid", {k: v for k, v in base_line.items() if k != "sid"}),
            ("bad_sid_chars", {**base_line, "sid": "bad sid"}),
            ("bad_sid_len", {**base_line, "sid": "x" * 65}),
            ("seq_zero", {**base_line, "seq": 0}),
            ("seq_neg", {**base_line, "seq": -1}),
            ("seq_bool", {**base_line, "seq": True}),
            ("seq_float", {**base_line, "seq": 1.5}),
            ("seq_str", {**base_line, "seq": "1"}),
            ("bad_kind", {**base_line, "kind": "final"}),
            ("missing_start_ms", {k: v for k, v in base_line.items() if k != "start_ms"}),
            ("missing_end_ms", {k: v for k, v in base_line.items() if k != "end_ms"}),
            ("neg_start_ms", {**base_line, "start_ms": -1}),
            ("bool_start_ms", {**base_line, "start_ms": False}),
            ("float_end_ms", {**base_line, "end_ms": 1.2}),
            ("hb_bad_start_ms", {"type": "client_stt", "sid": "stt-1", "seq": 1, "kind": "hb", "start_ms": -5}),
            ("partial_non_str_text", {**base_partial, "text": 123}),
            ("partial_too_long", {**base_partial, "text": "a" * (MAX_TEXT_LEN + 1)}),
            ("line_neg_id", {**base_line, "id": -1}),
            ("line_bool_id", {**base_line, "id": True}),
            ("line_zero_rev", {**base_line, "rev": 0}),
            ("line_bool_rev", {**base_line, "rev": True}),
            ("line_bad_final", {**base_line, "final": "yes"}),
            ("line_bad_removed", {**base_line, "removed": 1}),
            ("line_bad_reason", {**base_line, "reason": "unknown"}),
            ("line_conf_neg", {**base_line, "conf": -0.1}),
            ("line_conf_over", {**base_line, "conf": 1.01}),
            ("line_conf_nan", {**base_line, "conf": float("nan")}),
            ("line_conf_inf", {**base_line, "conf": float("inf")}),
            ("line_conf_bool", {**base_line, "conf": True}),
            ("line_conf_str", {**base_line, "conf": "0.5"}),
            ("line_empty_text", {**base_line, "text": "   "}),
            ("line_non_str_text", {**base_line, "text": None}),
            ("line_too_long", {**base_line, "text": "x" * (MAX_TEXT_LEN + 1)}),
            ("removed_non_str_text", {**base_line, "removed": True, "text": 42}),
        ]
        for label, payload in invalid_msgs:
            with self.subTest(case=label):
                with self.assertRaises(ClientSttError):
                    parse_client_stt(payload)


class ClientSttStateDecideTests(unittest.TestCase):
    def _line(self, id_: int, rev: int, text: str, *, seq: int = 1, sid: str = "s1", removed: bool = False):
        return parse_client_stt(
            {
                "type": "client_stt",
                "sid": sid,
                "seq": seq,
                "kind": "line",
                "id": id_,
                "rev": rev,
                "text": text,
                "removed": removed,
                "start_ms": 0,
                "end_ms": 1000,
            }
        )

    def _partial(self, seq: int, text: str, *, sid: str = "s1"):
        return parse_client_stt(
            {
                "type": "client_stt",
                "sid": sid,
                "seq": seq,
                "kind": "partial",
                "text": text,
                "start_ms": 0,
                "end_ms": 500,
            }
        )

    def test_line_decision_table(self) -> None:
        st = ClientSttState("s1", "zh-CN")
        self.assertEqual(st.lang, "zh")

        # sid mismatch -> drop
        self.assertEqual(st.decide(self._line(0, 1, "hi", sid="other")).action, "drop")
        # unseen removed -> drop
        self.assertEqual(st.decide(self._line(0, 1, "", removed=True)).action, "drop")
        self.assertEqual(st.line_count(), 0)
        # unseen rev=1 -> new
        self.assertEqual(st.decide(self._line(0, 1, "line zero")).action, "new")
        # unseen rev>1 (resend after lost rev 1) -> new
        self.assertEqual(st.decide(self._line(1, 3, "line one")).action, "new")
        # duplicate rev -> ignore
        self.assertEqual(st.decide(self._line(0, 1, "line zero")).action, "ignore")
        # older rev -> ignore
        self.assertEqual(st.decide(self._line(1, 2, "older text")).action, "ignore")
        # rev bump identical text -> ignore (bumps stored rev)
        self.assertEqual(st.decide(self._line(0, 2, "  line zero  ")).action, "ignore")
        # rev=2 again now ignored as duplicate
        self.assertEqual(st.decide(self._line(0, 2, "different text")).action, "ignore")
        # rev bump changed text -> revise
        self.assertEqual(st.decide(self._line(0, 3, "line zero revised")).action, "revise")
        # rev bump removed -> removed
        self.assertEqual(st.decide(self._line(0, 4, "", removed=True)).action, "removed")
        # older rev after removed -> ignore
        self.assertEqual(st.decide(self._line(0, 4, "resurrect")).action, "ignore")

    def test_lines_cap_enforced(self) -> None:
        self.assertEqual(MAX_LINES, 5000)
        st = ClientSttState("s1", "en-US", max_lines=3)
        for i in range(3):
            self.assertEqual(st.decide(self._line(i, 1, f"line {i}", seq=i + 1)).action, "new")
        d = st.decide(self._line(3, 1, "over cap", seq=4))
        self.assertEqual(d.action, "drop")
        self.assertEqual(d.reason, "lines_cap")
        # existing ids still revise
        self.assertEqual(st.decide(self._line(0, 2, "line 0 edit", seq=5)).action, "revise")

    def test_partial_seq_and_rate_limit(self) -> None:
        st = ClientSttState("s1", "zh-CN")
        t = 100.0
        for i in range(1, MAX_PARTIALS_PER_SEC + 1):
            d = st.decide(self._partial(i, f"p{i}"), now=t + i * 0.01)
            self.assertEqual(d.action, "partial")
        # 21st within 1 second dropped
        d21 = st.decide(self._partial(21, "p21"), now=t + 0.5)
        self.assertEqual(d21.action, "drop")
        self.assertEqual(d21.reason, "partial_rate_limit")
        # stale seq dropped
        d_stale = st.decide(self._partial(20, "old"), now=t + 2.0)
        self.assertEqual(d_stale.action, "drop")
        self.assertEqual(d_stale.reason, "stale_partial_seq")
        # after 1s window passes, accepted again; empty text -> partial_clear
        d_clear = st.decide(self._partial(22, ""), now=t + 2.0)
        self.assertEqual(d_clear.action, "partial_clear")

    def test_listener_shim_members(self) -> None:
        lst = ClientSttListener(stream_id="1-run", pcm_accepted=PCM_ACCEPTED)
        self.assertEqual(lst._stream_id, "1-run")
        lst.start()
        lst.set_muted(True)
        lst.seed_unsent(b"\x00\x01")
        self.assertEqual(lst.push_pcm(b"\x00\x01"), PCM_ACCEPTED)
        self.assertTrue(lst.drain(timeout=1.0))
        self.assertIsNone(lst.uncovered_tail())
        self.assertEqual(lst._pcm_backlog_ms(), 0)
        lst.stop(force_endpoint=True)
        lst.stop()


class ClientSttSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        _reset_live_stt()

    def tearDown(self) -> None:
        _reset_live_stt()

    def test_start_listen_client_opens_without_aai_key_and_cloud_regression(self) -> None:
        # Acceptance 1: client mode opens without AssemblyAI key, emits phase + status
        sess = _make_session(workspace="meeting")
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-7f3a",
                "stt_locale": "zh-CN",
            }
        )
        self.assertIsInstance(sess._listener, ClientSttListener)
        self.assertIsNotNone(sess._client_stt)
        self.assertTrue(sess._listen_wanted)
        phases = _events(sess, "phase")
        self.assertTrue(any(p.get("capture") == "listening" for p in phases))
        statuses = _events(sess, "status")
        self.assertTrue(any(s.get("text") == STATUS_LISTEN for s in statuses))
        self.assertEqual(_events(sess, "error"), [])

        # Repeated start_listen while listener exists keeps early return (does not change mode)
        orig_state = sess._client_stt
        sess.dispatch({"type": "start_listen", "mic": "phone"})
        self.assertIs(sess._client_stt, orig_state)
        self.assertIsInstance(sess._listener, ClientSttListener)
        sess.stop_listen()

        # Cloud-path regression: start_listen without stt still builds CloudListener and never touches ClientSttState
        cloud_sess = _make_session(workspace="meeting")
        cloud_sess.pipeline.assemblyai_key = lambda: "fake-aai-key"
        fake_cloud = mock.MagicMock()
        fake_cloud.push_pcm.return_value = PCM_ACCEPTED
        with mock.patch("server.app.CloudListener", return_value=fake_cloud) as cloud_cls:
            cloud_sess.dispatch({"type": "start_listen", "mic": "phone"})
        cloud_cls.assert_called_once()
        fake_cloud.start.assert_called_once()
        self.assertIsNone(cloud_sess._client_stt)
        self.assertIs(cloud_sess._listener, fake_cloud)
        cloud_sess.stop_listen()

    def test_meeting_new_and_revise_open_and_held(self) -> None:
        # Acceptance 2a: open line becomes question, revision becomes line_update
        sess = _make_session(workspace="meeting")
        clk = _Clock()
        with mock.patch("server.app.time.time", clk):
            sess.dispatch(
                {
                    "type": "start_listen",
                    "mic": "phone",
                    "stt": "client",
                    "stt_sid": "stt-7f3a",
                    "stt_locale": "zh-CN",
                }
            )
            sess.dispatch(
                {
                    "type": "client_stt",
                    "sid": "stt-7f3a",
                    "seq": 13,
                    "kind": "line",
                    "id": 0,
                    "rev": 1,
                    "text": "今天我们讲第三章。",
                    "final": False,
                    "reason": "terminator",
                    "start_ms": 0,
                    "end_ms": 2400,
                    "conf": 0.91,
                }
            )
            _wait_for(sess, "question", 1)
            _wait_open(sess, "今天我们讲第三章。")
            qid = _events(sess, "question")[0]["id"]

            sess.dispatch(
                {
                    "type": "client_stt",
                    "sid": "stt-7f3a",
                    "seq": 40,
                    "kind": "line",
                    "id": 0,
                    "rev": 2,
                    "text": "今天我们讲第三章，",
                    "final": True,
                    "reason": "final",
                    "start_ms": 0,
                    "end_ms": 2400,
                    "conf": 0.95,
                }
            )
            _wait_for(sess, "line_update", 1)
            upd = _events(sess, "line_update")[0]
            self.assertEqual(upd["id"], qid)
            self.assertEqual(upd["text"], "今天我们讲第三章，")
            self.assertGreaterEqual(upd["rev"], 1)
            self.assertEqual(len(_events(sess, "question")), 1)
            sess.stop_listen()

        # Acceptance 2b: revision arriving while line is still held replaces the held text
        held = _make_session(workspace="meeting")
        with mock.patch("server.app.time.time", clk):
            held.dispatch(
                {
                    "type": "start_listen",
                    "mic": "phone",
                    "stt": "client",
                    "stt_sid": "stt-hold",
                    "stt_locale": "en-US",
                }
            )
            held.dispatch(
                {
                    "type": "client_stt",
                    "sid": "stt-hold",
                    "seq": 1,
                    "kind": "line",
                    "id": 0,
                    "rev": 1,
                    "text": "but",
                    "final": False,
                    "reason": "idle",
                    "start_ms": 0,
                    "end_ms": 500,
                }
            )
            _wait_pending(held, "but")
            held.dispatch(
                {
                    "type": "client_stt",
                    "sid": "stt-hold",
                    "seq": 2,
                    "kind": "line",
                    "id": 0,
                    "rev": 2,
                    "text": "however",
                    "final": True,
                    "reason": "final",
                    "start_ms": 0,
                    "end_ms": 600,
                }
            )
            self.assertEqual(held._pending_wait[0], "however")
            self.assertTrue(
                any(e.get("type") == "partial" and e.get("text") == "however" for e in held.emit.events)
            )
            held.stop_listen()

    def test_translate_new_and_revise_no_second_translation(self) -> None:
        # Acceptance 3
        sess = _make_session(workspace="translate")
        sess.cfg = {"ui": {"translate_to": "en"}}
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-tr",
                "stt_locale": "zh-CN",
            }
        )
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-tr",
                "seq": 1,
                "kind": "line",
                "id": 0,
                "rev": 1,
                "text": "今天我们讲第三章。",
                "final": False,
                "reason": "terminator",
                "start_ms": 0,
                "end_ms": 2400,
            }
        )
        qs = _events(sess, "question")
        self.assertEqual(len(qs), 1)
        self.assertTrue(qs[0].get("server_translate"))
        qid = qs[0]["id"]
        self.assertEqual(sess._start_voice_translate.call_count, 1)
        self.assertEqual(sess._watch_copy_original[qid], "今天我们讲第三章。")

        with self.assertLogs("nod", level="INFO") as logs:
            sess.dispatch(
                {
                    "type": "client_stt",
                    "sid": "stt-tr",
                    "seq": 2,
                    "kind": "line",
                    "id": 0,
                    "rev": 2,
                    "text": "今天我们讲第三章，",
                    "final": True,
                    "reason": "final",
                    "start_ms": 0,
                    "end_ms": 2400,
                }
            )
        self.assertEqual(sess._start_voice_translate.call_count, 1)
        self.assertEqual(len(_events(sess, "question")), 1)
        self.assertEqual(sess._watch_copy_original[qid], "今天我们讲第三章，")
        self.assertTrue(any("client_stt_revise_translate_kept" in m for m in logs.output))
        sess.stop_listen()

    def test_interview_revise_replaces_fragment_in_place(self) -> None:
        # Acceptance 4
        sess = _make_session(workspace="interview")
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-qa",
                "stt_locale": "en-US",
            }
        )
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-qa",
                "seq": 1,
                "kind": "line",
                "id": 0,
                "rev": 1,
                "text": "How do we scale Postgres",
                "final": False,
                "reason": "idle",
                "start_ms": 0,
                "end_ms": 1500,
            }
        )
        self.assertEqual(len(sess._qa_buffer), 1)
        frag_id = sess._qa_buffer[0]["id"]
        self.assertEqual(sess._qa_buffer[0]["text"], "How do we scale Postgres")

        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-qa",
                "seq": 2,
                "kind": "line",
                "id": 0,
                "rev": 2,
                "text": "How do we scale PostgreSQL?",
                "final": True,
                "reason": "final",
                "start_ms": 0,
                "end_ms": 1700,
            }
        )
        self.assertEqual(len(sess._qa_buffer), 1)
        self.assertEqual(sess._qa_buffer[0]["id"], frag_id)
        self.assertEqual(sess._qa_buffer[0]["text"], "How do we scale PostgreSQL?")
        sess.stop_listen()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not sess.pipeline.process_text.called:
            time.sleep(0.01)
        sess.pipeline.process_text.assert_called_once()
        self.assertEqual(sess.pipeline.process_text.call_args.args[0], "How do we scale PostgreSQL?")

    def test_partial_and_clear_partial(self) -> None:
        sess = _make_session(workspace="meeting")
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-p",
                "stt_locale": "zh-CN",
            }
        )
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-p",
                "seq": 1,
                "kind": "partial",
                "text": "今天我们讲第三",
                "start_ms": 0,
                "end_ms": 1800,
            }
        )
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-p",
                "seq": 2,
                "kind": "partial",
                "text": "",
                "start_ms": 1800,
                "end_ms": 1800,
            }
        )
        partials = _events(sess, "partial")
        self.assertEqual([p["text"] for p in partials], ["今天我们讲第三", ""])
        sess.stop_listen()

    def test_duplicates_older_stale_after_stop_and_after_listen_taken_dropped(self) -> None:
        # Acceptance 5
        sess = _make_session(workspace="translate")
        sess.cfg = {"ui": {"translate_to": "en"}}
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-5",
                "stt_locale": "zh-CN",
            }
        )
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-5",
                "seq": 1,
                "kind": "line",
                "id": 0,
                "rev": 2,
                "text": "第一句。",
                "final": True,
                "reason": "final",
                "start_ms": 0,
                "end_ms": 1000,
            }
        )
        self.assertEqual(len(_events(sess, "question")), 1)
        before = len(sess.emit.events)

        # Duplicate rev=2, older rev=1, stale sid
        for msg in (
            {"type": "client_stt", "sid": "stt-5", "seq": 2, "kind": "line", "id": 0, "rev": 2, "text": "第一句。", "start_ms": 0, "end_ms": 1000},
            {"type": "client_stt", "sid": "stt-5", "seq": 3, "kind": "line", "id": 0, "rev": 1, "text": "旧版。", "start_ms": 0, "end_ms": 1000},
            {"type": "client_stt", "sid": "wrong-sid", "seq": 4, "kind": "line", "id": 1, "rev": 1, "text": "错会话。", "start_ms": 1000, "end_ms": 2000},
        ):
            sess.dispatch(msg)
        self.assertEqual(len(sess.emit.events), before)

        # After stop_listen -> dropped silently
        sess.stop_listen()
        after_stop = len(sess.emit.events)
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-5",
                "seq": 5,
                "kind": "line",
                "id": 2,
                "rev": 1,
                "text": "停后到达。",
                "start_ms": 2000,
                "end_ms": 3000,
            }
        )
        self.assertEqual(len(sess.emit.events), after_stop)

        # After _on_listen_taken -> dropped silently
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-5b",
                "stt_locale": "zh-CN",
            }
        )
        sess._on_listen_taken()
        after_taken = len(sess.emit.events)
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-5b",
                "seq": 1,
                "kind": "line",
                "id": 0,
                "rev": 1,
                "text": "被抢占后。",
                "start_ms": 0,
                "end_ms": 1000,
            }
        )
        self.assertEqual(len(sess.emit.events), after_taken)
        self.assertEqual(_events(sess, "error"), [])

    def test_heartbeat_keeps_session_alive_past_zero_pcm_watchdog(self) -> None:
        # Acceptance 7
        clk = _Clock()
        sess = _make_session(workspace="meeting")
        with mock.patch("server.app.time.time", clk):
            sess.dispatch(
                {
                    "type": "start_listen",
                    "mic": "phone",
                    "stt": "client",
                    "stt_sid": "stt-hb",
                    "stt_locale": "zh-CN",
                }
            )
            # Advance past LISTEN_ZERO_PCM_SECONDS in 10s steps, sending hb each time
            steps = int(LISTEN_ZERO_PCM_SECONDS // 10) + 2
            for seq in range(1, steps + 1):
                clk.advance(10.0)
                sess.dispatch({"type": "client_stt", "sid": "stt-hb", "seq": seq, "kind": "hb"})
                sess._maybe_stop_forgotten_listen()
                self.assertTrue(sess._listen_wanted)
                self.assertIsNotNone(sess._listener)

            # Stop sending heartbeats -> zero-PCM watchdog stops it
            clk.advance(LISTEN_ZERO_PCM_SECONDS + 5.0)
            sess._maybe_stop_forgotten_listen()
            self.assertFalse(sess._listen_wanted)
            self.assertIsNone(sess._listener)

    def test_pcm_in_client_mode_does_not_call_consume_stt(self) -> None:
        # Acceptance 8
        sess = _make_session(workspace="meeting", user_id="u-1", usage_session_id="us-1")
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-pcm",
                "stt_locale": "en-US",
            }
        )
        with mock.patch("server.meter.consume_stt") as consume_mock:
            # Push 32 KB (1 second of 16kHz Int16 PCM, well above the 16000-byte metering threshold)
            sess.push_pcm(b"\x01\x02" * 16000)
        consume_mock.assert_not_called()
        sess.stop_listen()

    def test_invalid_oversized_hostile_messages_never_raise_or_log_text(self) -> None:
        # Acceptance 9
        sess = _make_session(workspace="meeting")
        sess._on_final = mock.Mock()
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-hostile",
                "stt_locale": "en-US",
            }
        )
        secret_text = "TOP_SECRET_TRANSCRIPT_SHOULD_NEVER_LOG"
        before = len(sess.emit.events)
        hostile = [
            {"type": "client_stt", "sid": "stt-hostile", "seq": 1, "kind": "line", "id": 0, "rev": 1, "text": secret_text + ("x" * 2500), "start_ms": 0, "end_ms": 100},
            {"type": "client_stt", "sid": "stt-hostile", "seq": True, "kind": "line", "id": 0, "rev": 1, "text": secret_text, "start_ms": 0, "end_ms": 100},
            {"type": "client_stt", "sid": "stt-hostile", "seq": 2, "kind": "line", "id": -1, "rev": 1, "text": secret_text, "start_ms": 0, "end_ms": 100},
            {"type": "client_stt", "sid": "stt-hostile", "seq": 3, "kind": "line", "id": 0, "rev": 1, "text": "", "start_ms": 0, "end_ms": 100},
            {"type": "client_stt", "sid": "stt-hostile", "seq": 4, "kind": "bogus", "text": secret_text},
            {"type": "client_stt", "sid": "other", "seq": 5, "kind": "line", "id": 0, "rev": 1, "text": secret_text, "start_ms": 0, "end_ms": 100},
        ]
        with self.assertLogs("nod", level=logging.DEBUG) as logs:
            for msg in hostile:
                sess.dispatch(msg)
            sess.client_stt_ingest("not-a-dict")
            sess.client_stt_ingest(None)
        sess._on_final.assert_not_called()
        self.assertEqual(len(sess.emit.events), before)
        self.assertEqual(_events(sess, "error"), [])
        for rec in logs.output:
            self.assertNotIn(secret_text, rec)
        sess.stop_listen()

    def test_kill_switch_and_invalid_start_emit_error_and_do_not_listen(self) -> None:
        # Acceptance 10
        for env_val, msg in [
            ("0", {"type": "start_listen", "stt": "client", "stt_sid": "stt-1", "stt_locale": "zh-CN"}),
            ("false", {"type": "start_listen", "stt": "client", "stt_sid": "stt-1", "stt_locale": "zh-CN"}),
            ("1", {"type": "start_listen", "stt": "client", "stt_sid": "bad sid!", "stt_locale": "zh-CN"}),
            ("1", {"type": "start_listen", "stt": "client", "stt_sid": "stt-1", "stt_locale": "x"}),
        ]:
            with self.subTest(env=env_val, msg=msg):
                sess = _make_session(workspace="meeting")
                with mock.patch.dict(os.environ, {"NOD_CLIENT_STT": env_val}):
                    sess.dispatch(msg)
                self.assertFalse(sess._listen_wanted)
                self.assertIsNone(sess._listener)
                self.assertIsNone(sess._client_stt)
                errs = _events(sess, "error")
                self.assertEqual(errs, [{"type": "error", "text": CLIENT_STT_UNAVAILABLE_MSG}])

    def test_restart_listener_keeps_client_stt_state(self) -> None:
        # Acceptance 11
        sess = _make_session(workspace="translate")
        sess.cfg = {"ui": {"translate_to": "en"}}
        sess.dispatch(
            {
                "type": "start_listen",
                "mic": "phone",
                "stt": "client",
                "stt_sid": "stt-restart",
                "stt_locale": "zh-CN",
            }
        )
        orig_state = sess._client_stt
        orig_listener = sess._listener
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-restart",
                "seq": 1,
                "kind": "line",
                "id": 0,
                "rev": 1,
                "text": "重启前的一句话。",
                "final": True,
                "reason": "final",
                "start_ms": 0,
                "end_ms": 1500,
            }
        )
        self.assertEqual(len(_events(sess, "question")), 1)

        sess._restart_listener()
        self.assertIs(sess._client_stt, orig_state)
        self.assertIsInstance(sess._listener, ClientSttListener)
        self.assertIsNot(sess._listener, orig_listener)

        # Resending id=0 rev=1 after restart is deduplicated (no duplicate row)
        sess.dispatch(
            {
                "type": "client_stt",
                "sid": "stt-restart",
                "seq": 2,
                "kind": "line",
                "id": 0,
                "rev": 1,
                "text": "重启前的一句话。",
                "final": True,
                "reason": "final",
                "start_ms": 0,
                "end_ms": 1500,
            }
        )
        self.assertEqual(len(_events(sess, "question")), 1)
        self.assertEqual(sess._start_voice_translate.call_count, 1)
        sess.stop_listen()

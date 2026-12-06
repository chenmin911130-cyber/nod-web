import asyncio
import json
import logging
import time
import unittest
from collections import deque
from unittest import mock
from urllib.parse import parse_qs, urlparse

from starlette.testclient import TestClient

from server.headers import origin_allowed
from server.mailer import send_otp_email, send_reset_email
from server.ratelimit import allow
from server.app import (
    ASSEMBLYAI_FILE_MODELS,
    ASSEMBLYAI_MODEL,
    MANUAL_MAX_SEC,
    WEB_DIST,
    manual_chunk_ready,
    Pipeline,
    Session,
    _join_speech_frags,
    _meeting_should_hold,
    _same_speech_script,
    _stt_context_terms,
    _stt_keyterms,
    _stt_prompt,
    apply_caption_repair,
    assemblyai_prerecorded_body,
    assemblyai_ws_url,
    clean_transcript,
    guard_question,
    model_allowed,
    speaker_from_turn,
    split_code_switched,
)
from server.lang import _STT_AUTO_LANGS, _TRANSLATE_LANGS
from server.settings import DAILY_STT_SECONDS


def ws_language_codes(url: str) -> list[str]:
    """Decode the streaming ``language_codes`` query value (a JSON list)."""
    values = parse_qs(urlparse(url).query).get("language_codes")
    assert values, url
    assert len(values) == 1, values
    return json.loads(values[0])


def judge_reply(verdict: str = "ready", question=None):
    """Deterministic ``Pipeline.judge_qa`` reply grounded in the real prompt ids (#191)."""

    def judge(messages, timeout=None):
        import re

        frags = [
            (m.group(1), m.group(2).strip())
            for m in re.finditer(r"^\[([^\]]+)\]\s(.*)$", messages[-1]["content"], re.M)
        ]
        q = question if question is not None else (frags[-1][1] if frags else "")
        return json.dumps(
            {
                "verdict": verdict,
                "question": q or "",
                "fragments": [f[0] for f in frags],
                "reason": "stub",
            }
        )

    return judge


class OriginLockTests(unittest.TestCase):
    def test_require_cloudflare_without_secret_is_closed(self):
        scope = {
            "path": "/",
            "scheme": "http",
            "headers": [(b"cf-ray", b"forged-SFO")],
        }
        import os

        os.environ["REQUIRE_CLOUDFLARE"] = "1"
        os.environ.pop("ORIGIN_SECRET", None)
        self.addCleanup(lambda: os.environ.pop("REQUIRE_CLOUDFLARE", None))
        self.assertFalse(origin_allowed(scope))
        self.assertTrue(origin_allowed({"path": "/api/health", "headers": []}))


class TranscriptKeepTests(unittest.TestCase):
    def test_meeting_keeps_short_fillers(self):
        text, reason = clean_transcript("好的", keep_fillers=True)
        self.assertEqual(text, "好的")
        self.assertEqual(reason, "")
        dropped, why = clean_transcript("好的", keep_fillers=False)
        self.assertEqual(dropped, "")
        self.assertEqual(why, "social phrase")

    def test_meeting_does_not_hold_normal_lines(self):
        self.assertFalse(_meeting_should_hold("我们今天下午三点开会"))
        self.assertTrue(_meeting_should_hold("那个"))

    def test_does_not_glue_english_onto_chinese(self):
        self.assertFalse(_same_speech_script("所以你可以不用谈论它了。", "That's a last-minute notification."))
        self.assertEqual(
            _join_speech_frags("所以你可以不用谈论它了。", "That's a last-minute notification."),
            "所以你可以不用谈论它了。",
        )

    def test_splits_mixed_utterance_on_sentence_boundary(self):
        parts = split_code_switched(
            "It's a little surprise. 对，那刚刚好好David给我发了一个他新的PPT。"
        )
        self.assertEqual(len(parts), 2)
        self.assertTrue(parts[0].startswith("It's a little surprise"))
        self.assertTrue(parts[1].startswith("对"))

    def test_auto_sends_meeting_language_codes_list(self):
        url = assemblyai_ws_url({"stt": {}})
        self.assertEqual(ws_language_codes(url), list(_STT_AUTO_LANGS))
        self.assertIn("language_detection=true", url)
        self.assertIn("prompt=", url)
        # Never a bare string that could pin the session to one language.
        self.assertNotIn("language_codes=en&", url)
        self.assertNotIn("language_codes=en,", url)

    def test_auto_uses_cfg_auto_langs(self):
        url = assemblyai_ws_url({"stt": {"auto_langs": ["en", "zh", "ja"]}})
        self.assertEqual(ws_language_codes(url), ["en", "zh", "ja"])
        self.assertIn("language_detection=true", url)

    def test_translate_auto_uses_translate_language_codes(self):
        url = assemblyai_ws_url({"stt": {"auto_langs": list(_TRANSLATE_LANGS)}})
        self.assertEqual(ws_language_codes(url), list(_TRANSLATE_LANGS))
        for code in ("en", "zh", "ja", "es", "fr", "de", "it", "pt"):
            self.assertIn(code, ws_language_codes(url))
        self.assertIn("language_detection=true", url)

    def test_locked_language_sent_as_single_element_list(self):
        url = assemblyai_ws_url({"stt": {"language": "zh"}})
        self.assertEqual(ws_language_codes(url), ["zh"])
        self.assertNotIn("language_detection=true", url)

    def test_streaming_uses_stt_37_realtime_model_and_keyterms(self):
        self.assertEqual(ASSEMBLYAI_MODEL, "assemblyai-stt-3-7-realtime")
        url = assemblyai_ws_url({"stt": {"vocabulary": ["Lisinopril", "ECG"]}})
        self.assertIn("speech_model=assemblyai-stt-3-7-realtime", url)
        self.assertIn("speech_models=assemblyai-stt-3-7-realtime", url)
        self.assertNotIn("assemblyai-stt-3-7-realtime-agent", url)
        self.assertNotEqual(ASSEMBLYAI_MODEL, "assemblyai-stt-3-7-realtime-agent")
        self.assertIn("format_turns=true", url)
        self.assertIn("punctuate=true", url)
        self.assertIn("format_text=true", url)
        self.assertIn("keyterms_prompt=", url)
        self.assertNotIn("word_boost=", url)
        self.assertIn("Lisinopril", url)

    def test_prerecorded_uses_file_models_and_detects_language(self):
        body = assemblyai_prerecorded_body({"stt": {"vocabulary": ["Lisinopril"]}}, "https://example/a.wav")
        self.assertEqual(body["speech_models"], ASSEMBLYAI_FILE_MODELS)
        self.assertEqual(body["speech_models"], ["assemblyai-stt-3-7", "universal-2"])
        self.assertTrue(body["language_detection"])
        self.assertNotIn("language_code", body)
        self.assertNotIn("speech_model", body)
        self.assertTrue(body["punctuate"])
        self.assertIn("Lisinopril", body["keyterms_prompt"])
        self.assertTrue(body["prompt"])

    def test_prerecorded_locks_language_when_set(self):
        body = assemblyai_prerecorded_body({"stt": {"language": "zh"}}, "https://example/a.wav")
        self.assertEqual(body["language_code"], "zh")
        self.assertNotIn("language_detection", body)

    def test_accurate_stt_uploads_and_polls_completed_text(self):
        from server.app import assemblyai_transcribe_accurate

        upload = mock.Mock()
        upload.raise_for_status.return_value = None
        upload.json.return_value = {"upload_url": "https://example/up.wav"}
        created = mock.Mock()
        created.raise_for_status.return_value = None
        created.json.return_value = {"id": "tr_1"}
        done = mock.Mock()
        done.raise_for_status.return_value = None
        done.json.return_value = {"status": "completed", "text": "Hello from file STT.", "language_code": "en"}
        client = mock.Mock()
        client.post.side_effect = [upload, created]
        client.get.return_value = done
        client.__enter__ = mock.Mock(return_value=client)
        client.__exit__ = mock.Mock(return_value=False)
        with mock.patch("server.app.httpx.Client", return_value=client):
            text, lang = assemblyai_transcribe_accurate("key", b"\x00\x00" * 1600, {"stt": {}})
        self.assertEqual(text, "Hello from file STT.")
        self.assertEqual(lang, "en")
        self.assertEqual(client.post.call_count, 2)
        self.assertIn("/v2/upload", client.post.call_args_list[0].args[0])
        self.assertIn("/v2/transcript", client.post.call_args_list[1].args[0])

    def test_chinese_commerce_keyterms_and_resume_tokens(self):
        from urllib.parse import unquote

        # The old commerce/interview list is no longer the fixed core.
        default_terms = _stt_keyterms({})
        for tok in ("引流", "站外引流", "联盟营销", "承接", "成交", "红人"):
            self.assertNotIn(tok, default_terms)
        url = unquote(assemblyai_ws_url({"stt": {}}))
        self.assertNotIn("引流", url)
        self.assertNotIn("联盟营销", url)
        self.assertIn("麦克风", url)

        # Profile extras still append their own tokens after the fixed core.
        terms = _stt_keyterms({
            "profile": {"resume_summary": "负责 Kauri 平台与语音网关, 熟悉 Hikari 部署"},
        })
        for tok in ("Kauri", "Hikari", "熟悉"):
            self.assertIn(tok, terms)

    def test_default_keyterms_are_nodpilot_domain(self):
        terms = _stt_keyterms({})
        for tok in ("麦克风", "转写", "会话", "冷启动", "重连", "限额", "kill-recovery"):
            self.assertIn(tok, terms)
        self.assertTrue("Auckland" in terms or "奥克兰" in terms)
        for tok in ("引流", "站外引流", "联盟营销", "承接", "成交", "红人"):
            self.assertNotIn(tok, terms)

    def test_dictation_and_simulator_keyterms_present(self):
        terms = _stt_keyterms({})
        for tok in ("听写", "模拟器", "转写", "重连", "NodPilot"):
            self.assertIn(tok, terms)
        oversize = _stt_keyterms({
            "profile": {"resume_summary": " ".join(f"Extra{i}" for i in range(150))},
            "stt": {"vocabulary": [f"V{i}" for i in range(150)]},
        })
        self.assertLessEqual(len(oversize), 100)

    def test_keyterms_still_capped_at_100(self):
        terms = _stt_keyterms({
            "profile": {"resume_summary": " ".join(f"Extra{i}" for i in range(150))},
            "stt": {"vocabulary": [f"V{i}" for i in range(150)]},
        })
        self.assertLessEqual(len(terms), 100)

    def test_meeting_prompt_is_product_meeting(self):
        auto = _stt_prompt({"stt": {"listen_scene": "meeting"}})
        self.assertIn("product sync meeting", auto)
        self.assertIn("transcri", auto)
        self.assertIn("Mandarin", auto)
        self.assertIn("English", auto)
        self.assertIn("Japanese", auto)
        self.assertNotIn("short questions", auto)
        self.assertNotIn("host asks", auto)
        self.assertNotIn("guest gives", auto)
        # The default (no scene) path is the same product-meeting shape.
        default = _stt_prompt({"stt": {}})
        self.assertIn("product sync meeting", default)
        self.assertNotIn("short questions", default)

    def test_meeting_prompt_locked_chinese_names_chinese(self):
        prompt = _stt_prompt({"stt": {"listen_scene": "meeting", "language": "zh"}})
        self.assertIn("Chinese", prompt)
        self.assertIn("product sync meeting", prompt)
        self.assertNotIn("short questions", prompt)

    def test_interview_prompt_may_say_interview(self):
        self.assertIn("job interview", _stt_prompt({"stt": {"listen_scene": "interview"}}))
        self.assertIn(
            "job interview",
            _stt_prompt({"stt": {"listen_scene": "interview", "language": "en"}}),
        )

    def test_meeting_enables_speaker_labels(self):
        url = assemblyai_ws_url({
            "stt": {
                "speaker_labels": True,
                "speakers_expected": 2,
                "listen_scene": "meeting",
            }
        })
        self.assertIn("speaker_labels=true", url)
        self.assertIn("max_speakers=2", url)

    def test_meeting_defaults_to_two_speakers(self):
        url = assemblyai_ws_url({
            "stt": {"speaker_labels": True, "listen_scene": "meeting"},
        })
        self.assertIn("max_speakers=2", url)

    def test_pending_turn_uses_word_majority(self):
        self.assertEqual(
            speaker_from_turn({
                "speaker_label": "PENDING",
                "words": [
                    {"text": "then", "speaker": "A", "word_is_final": True},
                    {"text": "what", "speaker": "A", "word_is_final": True},
                    {"text": "about", "speaker": "B", "word_is_final": True},
                ],
            }),
            "A",
        )
        self.assertIsNone(speaker_from_turn({"speaker_label": "PENDING", "words": []}))


class QuotaSettingsTests(unittest.TestCase):
    def test_daily_stt_default_is_one_hundred_twenty_minutes(self):
        import os

        if not os.environ.get("DAILY_STT_SECONDS"):
            self.assertEqual(DAILY_STT_SECONDS, 120 * 60)

    def test_record_uses_the_same_max_as_listen(self):
        from server.settings import LISTEN_MAX_SECONDS

        self.assertEqual(MANUAL_MAX_SEC, float(LISTEN_MAX_SECONDS))
        self.assertGreaterEqual(MANUAL_MAX_SEC, 2 * 3600)

    def test_record_chunks_on_pause_or_max_length(self):
        self.assertFalse(manual_chunk_ready(1.0, 1.0))
        self.assertFalse(manual_chunk_ready(3.0, 0.1))
        self.assertTrue(manual_chunk_ready(3.0, 0.7))
        self.assertTrue(manual_chunk_ready(10.0, 0.0))
        self.assertFalse(manual_chunk_ready(0.2, 2.0, force=True))
        self.assertTrue(manual_chunk_ready(0.5, 0.0, force=True))

    def test_stt_context_keeps_names_and_prompt(self):
        terms = _stt_context_terms([
            "David sent the Nodpilot deck.",
            "David will walk through Nodpilot after lunch.",
        ])
        self.assertIn("David", terms)
        self.assertIn("Nodpilot", terms)
        prompt = _stt_prompt({
            "stt": {
                "listen_scene": "meeting",
                "context_prompt": "David sent the Nodpilot deck.",
            }
        })
        self.assertIn("Recent names and topic", prompt)
        self.assertIn("Nodpilot", prompt)

    def test_lecture_stt_prompt_has_speaker_structure(self):
        # Specified language: the lecture prompt names the one-lecturer shape.
        self.assertIn("lecturer speaks most", _stt_prompt({"stt": {"listen_scene": "lecture", "language": "zh"}}))
        # Auto language: lecture keeps the speaker structure AND the code-switch line.
        auto = _stt_prompt({"stt": {"listen_scene": "lecture"}})
        self.assertIn("lecturer speaks most", auto)
        self.assertIn("switch languages", auto)

    def test_recording_stays_record_after_translate(self):
        sess = Session.__new__(Session)
        sess._manual = True
        sess._listener = None
        self.assertEqual(sess._capture(), "recording")
        sess._manual = False
        self.assertEqual(sess._capture(), "off")
        sess._listener = object()
        self.assertEqual(sess._capture(), "listening")

    def test_caption_repair_keeps_wild_rewrites_out(self):
        src = "David will walk through Nodpilot after lunch."
        self.assertEqual(apply_caption_repair(src, "Let's summarize the whole meeting instead."), src)
        self.assertEqual(
            apply_caption_repair("David sent the PPT.", "David sent the PPT."),
            "David sent the PPT.",
        )
        self.assertEqual(
            apply_caption_repair("Daved sent the PPT.", "David sent the PPT."),
            "David sent the PPT.",
        )


class RateLimitTests(unittest.TestCase):
    def test_window_rejects_over_limit(self):
        key = f"test-{time.time()}"
        self.assertTrue(allow(key, 3, 60))
        self.assertTrue(allow(key, 3, 60))
        self.assertTrue(allow(key, 3, 60))
        self.assertFalse(allow(key, 3, 60))


class MailerTests(unittest.TestCase):
    def test_reset_failure_does_not_log_token(self):
        token = "super-secret-reset-token"
        with self.assertLogs("nod.mail", level="INFO") as cm:
            send_reset_email("nobody@example.com", token)
        joined = "\n".join(cm.output)
        self.assertNotIn(token, joined)
        self.assertNotIn("/reset?token=", joined)

    def test_otp_failure_does_not_log_code(self):
        with mock.patch("server.mailer.send_mail", return_value=False):
            with self.assertLogs("nod.mail", level="INFO") as cm:
                send_otp_email("nobody@example.com", "654321")
        joined = "\n".join(cm.output)
        self.assertNotIn("654321", joined)


class ApiGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from server.app import app

        cls.client = TestClient(app)

    def test_stripe_webhook_rejects_unsigned(self):
        res = self.client.post("/api/billing/webhook", content=b"{}", headers={"content-type": "application/json"})
        self.assertIn(res.status_code, (400, 503))

    def test_stripe_webhook_duplicate_event_is_ignored(self):
        from server.db import StripeEvent, User, db_session
        from server.security import new_id

        uid = new_id()
        with db_session() as db:
            db.add(User(id=uid, email=f"{uid}@test.local", password_hash="", plan="free"))
        payload = {
            "id": f"evt_{uid}",
            "type": "customer.subscription.updated",
            "data": {"object": {"status": "active", "metadata": {"nod_user": uid}}},
        }
        with (
            mock.patch("server.commerce.STRIPE_SECRET_KEY", "sk_test"),
            mock.patch("server.commerce.STRIPE_WEBHOOK_SECRET", "whsec_test"),
            mock.patch("stripe.Webhook.construct_event", return_value=payload),
        ):
            first = self.client.post(
                "/api/billing/webhook",
                content=b"{}",
                headers={"stripe-signature": "t", "content-type": "application/json"},
            )
            second = self.client.post(
                "/api/billing/webhook",
                content=b"{}",
                headers={"stripe-signature": "t", "content-type": "application/json"},
            )
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        with db_session() as db:
            self.assertEqual(db.get(User, uid).plan, "pro")
            self.assertEqual(db.query(StripeEvent).filter(StripeEvent.id == payload["id"]).count(), 1)

    def test_ws_rejects_anonymous_without_cookie(self):
        with self.client.websocket_connect("/ws") as ws:
            ws.send_text("{}")
            try:
                msg = ws.receive_json()
            except Exception:
                return
            self.assertEqual(msg.get("type"), "auth_required")


def _raw_get(path: str) -> tuple[int | None, bytes]:
    """Drive the ASGI app with a hand-built scope.

    HTTP clients normalise dot segments before they hit the wire, but ASGI
    servers hand the unquoted path straight to the app, so this is the only way
    to reproduce what an attacker sends with curl --path-as-is.
    """
    from server.app import app

    body = bytearray()
    status: dict[str, int] = {}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            status["code"] = msg["status"]
        elif msg["type"] == "http.response.body":
            body.extend(msg.get("body") or b"")

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.1"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"127.0.0.1")],
        "client": ("127.0.0.1", 5555),
        "server": ("127.0.0.1", 80),
    }
    asyncio.run(app(scope, receive, send))
    return status.get("code"), bytes(body)


@unittest.skipUnless(WEB_DIST.exists(), "frontend build required for the SPA catch-all route")
class StaticTraversalTests(unittest.TestCase):
    def test_dot_segments_cannot_escape_web_dist(self):
        # WEB_DIST is <repo>/web/dist, so escaping to the repo root takes two
        # levels; anything less lands on a path that never existed anyway.
        for path in (
            "/../../requirements.txt",
            "/a/../../../requirements.txt",
            "/../../data/nod.db",
            "/../../data/auth_secret.key",
        ):
            with self.subTest(path=path):
                code, body = _raw_get(path)
                self.assertEqual(code, 404)
                self.assertNotIn(b"fastapi==", body)
                self.assertNotIn(b"SQLite format", body)
                self.assertIn(b"<", body)

    def test_real_asset_still_served(self):
        code, body = _raw_get("/favicon.ico")
        self.assertEqual(code, 200)
        self.assertTrue(body)


class AdminTokenTests(unittest.TestCase):
    def test_unset_env_leaves_admin_token_empty(self):
        """No fallback in code: an unconfigured deployment gets no admin token.

        Set (not removed) to an empty value so the .env loader, which only
        fills keys that are absent, cannot put a developer's local token back.
        """
        import importlib
        import os

        from server import settings

        with mock.patch.dict(os.environ, {"ADMIN_TOKEN": ""}):
            reloaded = importlib.reload(settings)
            try:
                self.assertEqual(reloaded.ADMIN_TOKEN, "")
            finally:
                importlib.reload(settings)

    def test_login_disabled_when_token_unset(self):
        from server.app import app

        with mock.patch("server.settings.ADMIN_TOKEN", ""):
            client = TestClient(app)
            res = client.post("/api/admin/login", json={"token": "leonardo"})
            self.assertEqual(res.status_code, 503)

    def test_protected_route_closed_when_token_unset(self):
        from server.app import app

        with mock.patch("server.settings.ADMIN_TOKEN", ""):
            client = TestClient(app)
            res = client.get("/api/admin/overview", headers={"X-Admin-Token": "leonardo"})
            self.assertEqual(res.status_code, 503)

    def test_wrong_token_rejected(self):
        from server import ratelimit
        from server.app import app

        ratelimit._hits.clear()
        with mock.patch("server.settings.ADMIN_TOKEN", "configured-token"):
            client = TestClient(app)
            res = client.post("/api/admin/login", json={"token": "leonardo"})
            self.assertEqual(res.status_code, 401)
            ok = client.post("/api/admin/login", json={"token": "configured-token"})
            self.assertEqual(ok.status_code, 200)

    def test_login_is_rate_limited(self):
        from server import ratelimit
        from server.app import app

        ratelimit._hits.clear()
        with mock.patch("server.settings.ADMIN_TOKEN", "configured-token"):
            client = TestClient(app)
            codes = [client.post("/api/admin/login", json={"token": "guess"}).status_code for _ in range(8)]
        self.assertIn(429, codes, f"brute force was never throttled: {codes}")
        self.assertEqual(codes[0], 401)


class ModelWhitelistTests(unittest.TestCase):
    cfg = {
        "llm": {"provider": "deepseek", "model": "deepseek-v4-flash"},
        "models": [{"provider": "deepseek", "model": "deepseek-v4-pro"}],
    }

    def test_listed_models_allowed(self):
        self.assertTrue(model_allowed(self.cfg, "deepseek", "deepseek-v4-pro"))
        self.assertTrue(model_allowed(self.cfg, "deepseek", "deepseek-v4-flash"))

    def test_arbitrary_model_rejected(self):
        self.assertFalse(model_allowed(self.cfg, "openrouter", "openai/o3-pro"))
        self.assertFalse(model_allowed(self.cfg, "deepseek", ""))
        self.assertFalse(model_allowed(self.cfg, "made-up-provider", "deepseek-v4-pro"))


class RateLimitTableTests(unittest.TestCase):
    def test_stale_keys_are_swept(self):
        from server import ratelimit

        with mock.patch.object(ratelimit, "_STALE_AFTER", 0.0), mock.patch.object(ratelimit, "_SWEEP_EVERY", 0.0):
            ratelimit.allow(f"sweep-a-{time.time()}", 5, 60)
            before = len(ratelimit._hits)
            ratelimit.allow(f"sweep-b-{time.time()}", 5, 60)
            self.assertLessEqual(len(ratelimit._hits), before + 1)


class InterviewQuestionGuardTests(unittest.TestCase):
    def test_chinese_spoken_prompt_is_accepted(self):
        self.assertEqual(guard_question("告诉我当下经济啊。", []), "accept")
        self.assertEqual(guard_question("为什么", []), "accept")
        self.assertEqual(guard_question("介绍一下你自己", []), "accept")
        self.assertEqual(guard_question("What is OOP?", []), "accept")

    def test_short_chinese_wh_and_a_not_a_are_accepted(self):
        self.assertEqual(guard_question("你是谁", []), "accept")
        self.assertEqual(guard_question("啥意思", []), "accept")
        self.assertEqual(guard_question("谁负责", []), "accept")
        self.assertEqual(guard_question("是不是", []), "accept")
        self.assertEqual(guard_question("有没有", []), "accept")
        self.assertEqual(guard_question("多少钱", []), "accept")

    def test_traditional_chinese_question_cues_are_accepted(self):
        self.assertEqual(guard_question("為什麼", []), "accept")
        self.assertEqual(guard_question("加班嗎", []), "accept")
        self.assertEqual(guard_question("你是誰", []), "accept")
        self.assertEqual(guard_question("告訴我當下經濟啊。", []), "accept")

    def test_japanese_question_cue_is_accepted(self):
        self.assertEqual(guard_question("なぜ", []), "accept")

    def test_fillers_and_non_questions_still_rejected(self):
        self.assertEqual(guard_question("嗯", []), "reject")
        self.assertEqual(guard_question("okay", []), "reject")
        self.assertEqual(guard_question("嗯，不行。", []), "reject")

    def test_short_chinese_statement_waits_instead_of_dropping(self):
        self.assertEqual(guard_question("当下经济情况", []), "wait")

    def test_restated_chinese_question_in_answer_is_not_echo(self):
        # Answers often repeat the question. 15 Han chars is a whole prompt,
        # not the 15-letter English phrase the old gate was tuned for.
        question = "请你详细说明一下当前的经济形势"
        answer = "好的，请你详细说明一下当前的经济形势，我认为增长放缓，出口还行。"
        self.assertEqual(guard_question(question, [], answer), "accept")

    def test_english_answer_substring_is_still_echo(self):
        spoken = "what is your experience"
        answer = "Sure. what is your experience — I would start with Python and APIs."
        self.assertEqual(guard_question(spoken, [], answer), "reject")

    def test_subtitle_word_is_not_a_hallucination(self):
        text, reason = clean_transcript("这个片子没有字幕")
        self.assertEqual(text, "这个片子没有字幕")
        self.assertEqual(reason, "")
        dropped, why = clean_transcript("謝謝收看")
        self.assertEqual(dropped, "")
        self.assertEqual(why, "hallucination")


class InterviewSemanticBufferTests(unittest.TestCase):
    """Live Q&A voice input after issue #191.

    The interview path no longer judges completeness with the keyword/unit
    heuristic, and no longer glues two finals only when they arrive within 2s:
    consecutive finals accumulate by STT turn identity and the MODEL decides
    (ready / wait / background). These tests drive the Session with a
    deterministic judge stub — the heuristic is now only a junk prefilter.
    """

    def _judge(self, verdict="ready", question=None):
        return judge_reply(verdict, question)

    def _session(self, verdict="ready", question=None) -> Session:
        sess = Session.__new__(Session)
        sess.cfg = {"stt": {}, "ui": {}, "llm": {}}
        sess._workspace = "interview"
        sess._listener = object()
        sess._manual = False
        sess._busy = False
        sess._busy_lock = __import__("threading").Lock()
        sess._busy_token = None
        sess._pending_q = deque(maxlen=8)
        sess._pending_wait = (None, 0.0, None)
        sess._pending_asks = []
        sess._pending_speaker = None
        sess._recent_finals = []
        sess._follow_lang = None
        sess._follow_switch_lang = None
        sess._follow_switch_hits = 0
        sess._last_voice_at = 0.0
        sess._meeting_flush_timer = None
        sess._meeting_lock = __import__("threading").Lock()
        sess._interview_lock = __import__("threading").Lock()
        sess.user_id = None
        sess.emit = mock.Mock()
        sess.pipeline = mock.Mock()
        sess.pipeline._qa_history = []
        sess.pipeline._last_answer = ""
        sess.pipeline._cancel = __import__("threading").Event()
        sess.pipeline.process_text = mock.Mock()
        sess.pipeline.judge_qa = mock.Mock(side_effect=self._judge(verdict, question))
        # Deterministic: the settle fire is driven by the test, not a timer.
        sess._qa_schedule_judge = mock.Mock()
        return sess

    def _settle(self, sess) -> None:
        sess._qa_activity_at = time.time() - 1000
        sess._qa_timer = None
        sess._qa_last_judge_at = 0.0
        sess._qa_settle_fire()
        for _ in range(200):
            if not sess._qa_judging:
                break
            time.sleep(0.01)

    def test_chinese_question_starts_answer(self):
        sess = self._session()
        sess._on_final("告诉我当下经济啊。", "zh")
        self._settle(sess)
        for _ in range(40):
            if sess.pipeline.process_text.called:
                break
            time.sleep(0.05)
        sess.pipeline.process_text.assert_called_once()
        args, _kwargs = sess.pipeline.process_text.call_args
        self.assertEqual(args[0], "告诉我当下经济啊。")

    def test_a_short_filler_like_turn_is_buffered_not_dropped(self):
        # #191 review fix: the guard prefilter is gone, so a short turn like
        # "嗯，不行。" is no longer rejected before the buffer (the model decides
        # complete / background / not-a-question after the settle window). Only
        # genuinely empty input or a pure social phrase ("嗯") still clears.
        sess = self._session()
        sess._on_final("嗯，不行。", "zh")
        sess.emit.assert_any_call({"type": "partial", "text": "嗯，不行。"})
        sess.pipeline.process_text.assert_not_called()
        # No model call per fragment — the settle window owns that.
        sess.pipeline.judge_qa.assert_not_called()
        self.assertEqual([f["text"] for f in sess._qa_buffer], ["嗯，不行。"])

    def test_social_filler_clears_partial_before_guard(self):
        sess = self._session()
        sess._on_final("嗯", "zh")
        sess.emit.assert_any_call({"type": "partial", "text": ""})
        sess.pipeline.process_text.assert_not_called()

    def test_wait_keeps_partial_so_mic_is_visible(self):
        sess = self._session(verdict="wait")
        sess._on_final("当下经济", "zh")
        sess.emit.assert_any_call({"type": "partial", "text": "当下经济"})
        sess.pipeline.process_text.assert_not_called()

    def test_candidate_joins_chinese_without_a_space(self):
        # #191 moved the join into server/qa_semantic; the running candidate must
        # still read as one CJK run, not "如果我们把价格 从每月…".
        sess = self._session(verdict="wait")
        sess._on_final("如果我们把价格", "zh", None, {"stt_turn": 1, "listener_id": 1})
        sess._on_final("从每月十块提高到十五块", "zh", None, {"stt_turn": 2, "listener_id": 1})
        from server import qa_semantic

        self.assertEqual(
            qa_semantic.candidate_text(sess._qa_buffer), "如果我们把价格从每月十块提高到十五块"
        )

    def test_lead_in_and_question_are_joined_in_one_candidate(self):
        # #3 semantics under the #191 buffer: the model receives ONE candidate
        # holding both fragments.
        sess = self._session()
        sess._on_final("For PostgreSQL,", "en", None, {"stt_turn": 1, "listener_id": 1})
        sess.pipeline.process_text.assert_not_called()
        sess._on_final("how do I configure backups?", "en", None, {"stt_turn": 2, "listener_id": 1})
        self._settle(sess)
        for _ in range(60):
            if sess.pipeline.process_text.called:
                break
            time.sleep(0.02)
        sess.pipeline.process_text.assert_called_once()
        prompt = sess.pipeline.judge_qa.call_args.args[0][-1]["content"]
        self.assertIn("PostgreSQL", prompt)
        self.assertIn("backups", prompt)
        args, _kwargs = sess.pipeline.process_text.call_args
        self.assertEqual(args[1], "ask")

    def test_a_dropped_sentence_start_is_not_answered_alone(self):
        # The MODEL says background ("For PostgreSQL," never became a question),
        # so no token is billed on the fragment.
        sess = self._session(verdict="background")
        sess._on_final("For PostgreSQL,", "en", None, {"stt_turn": 1, "listener_id": 1})
        self._settle(sess)
        for _ in range(40):
            time.sleep(0.02)
        sess.pipeline.process_text.assert_not_called()
        self.assertEqual(sess._qa_buffer, [])
        self.assertEqual(sess._qa_background, ["For PostgreSQL,"])

    def test_only_one_answer_for_a_whole_candidate(self):
        sess = self._session()
        sess._on_final("When we deploy the new service,", "en", None, {"stt_turn": 1, "listener_id": 1})
        sess._on_final("how should we roll back?", "en", None, {"stt_turn": 2, "listener_id": 1})
        self._settle(sess)
        for _ in range(80):
            if sess.pipeline.process_text.called:
                break
            time.sleep(0.02)
        for _ in range(20):
            time.sleep(0.02)
        self.assertEqual(sess.pipeline.process_text.call_count, 1)

    def test_judgement_does_not_bill_a_model_call_per_fragment(self):
        sess = self._session()
        sess._on_final("When we deploy the new service,", "en", None, {"stt_turn": 1, "listener_id": 1})
        sess._on_final("what is Kubernetes?", "en", None, {"stt_turn": 2, "listener_id": 1})
        self.assertEqual(sess.pipeline.judge_qa.call_count, 0)
        self._settle(sess)
        for _ in range(40):
            if sess.pipeline.process_text.called:
                break
            time.sleep(0.02)
        self.assertEqual(sess.pipeline.judge_qa.call_count, 1)

    def test_answer_cleanup_releases_busy_and_emits_phase(self):
        # The finally block in work() is the only thing that unsticks the UI.
        # If it raises on its first line, busy stays held and no phase ships.
        sess = self._session()
        sess._on_final("告诉我当下经济啊。", "zh")
        self._settle(sess)
        for _ in range(60):
            if not sess._busy and sess.emit.call_args_list:
                break
            time.sleep(0.05)
        self.assertFalse(sess._busy, "busy stayed held; next question would be dropped")
        phases = [
            c.args[0]
            for c in sess.emit.call_args_list
            if c.args and c.args[0].get("type") == "phase"
        ]
        self.assertIn("listening", [p.get("capture") for p in phases], f"no terminal phase emitted, got {phases}")

    def test_answer_cleanup_runs_queued_ask(self):
        sess = self._session()
        sess._pending_asks = [("summarize me", "summary", None, False, "", "", None)]
        sess.ask = mock.Mock()
        sess._on_final("告诉我当下经济啊。", "zh")
        self._settle(sess)
        for _ in range(60):
            if sess.ask.called:
                break
            time.sleep(0.05)
        # #182: a drained ask re-submits with the Think value it was QUEUED with.
        # F3: the native `usage` rides along too (None for a web ask).
        sess.ask.assert_called_once_with(
            "summarize me", None, "summary", think=False, retry_of="", submit_id="", usage=None
        )

    def test_meeting_hold_flush_does_not_emit_after_leaving_meeting(self):
        sess = self._session()
        sess._workspace = "translate"
        sess._pending_wait = ("那个", time.time(), "zh")
        sess._emit_meeting_line = mock.Mock()
        sess._flush_meeting_hold()
        sess._emit_meeting_line.assert_not_called()
        self.assertEqual(sess._pending_wait, (None, 0.0, None))

    def test_translate_stt_prompt_is_not_interview(self):
        sess = self._session()
        sess._workspace = "translate"
        sess.cfg = {"stt": {"listen_scene": "interview"}, "ui": {}, "llm": {}}
        prompt = _stt_prompt(sess._stt_cfg())
        self.assertNotIn("job interview", prompt.lower())


class InterviewQueueTests(unittest.TestCase):
    """Voice/typed interview questions that arrive while busy are queued, not
    dropped: the queue drains after the current answer, in arrival order."""

    def _session(self) -> Session:
        sess = Session.__new__(Session)
        sess.cfg = {"stt": {}, "ui": {}, "llm": {}}
        sess._workspace = "interview"
        sess._listener = object()
        sess._manual = False
        sess._busy = False
        sess._busy_lock = __import__("threading").Lock()
        sess._busy_token = None
        sess._pending_q = deque(maxlen=8)
        sess._pending_wait = (None, 0.0, None)
        sess._pending_asks = []
        sess._pending_speaker = None
        sess._recent_finals = []
        sess._follow_lang = None
        sess._follow_switch_lang = None
        sess._follow_switch_hits = 0
        sess._last_voice_at = 0.0
        sess._interview_wait_timer = None
        sess._meeting_flush_timer = None
        sess._meeting_lock = __import__("threading").Lock()
        sess._interview_lock = __import__("threading").Lock()
        sess.user_id = None
        sess.emit = mock.Mock()
        sess.pipeline = mock.Mock()
        sess.pipeline._qa_history = []
        sess.pipeline._last_answer = ""
        sess.pipeline._cancel = __import__("threading").Event()
        sess.pipeline.process_text = mock.Mock()
        return sess

    def test_second_question_while_busy_is_answered_after_first(self):
        sess = self._session()
        calls: list[str] = []
        gate = __import__("threading").Event()

        def fake_pt(text, mode, *a, **kw):
            calls.append(text)
            if len(calls) == 1:
                gate.wait()

        sess.pipeline.process_text = fake_pt
        sess._start_interview_answer("What is a mutex?", "en")
        for _ in range(40):
            if len(calls) >= 1:
                break
            time.sleep(0.02)
        sess._start_interview_answer("How does a semaphore differ?", "en")
        gate.set()
        for _ in range(80):
            if len(calls) >= 2:
                break
            time.sleep(0.02)
        self.assertEqual(calls, ["What is a mutex?", "How does a semaphore differ?"])

    def test_third_question_does_not_overwrite_second(self):
        sess = self._session()
        calls: list[str] = []
        gate = __import__("threading").Event()

        def fake_pt(text, mode, *a, **kw):
            calls.append(text)
            if len(calls) == 1:
                gate.wait()

        sess.pipeline.process_text = fake_pt
        sess._start_interview_answer("What is a mutex?", "en")
        for _ in range(40):
            if len(calls) >= 1:
                break
            time.sleep(0.02)
        sess._start_interview_answer("How does a semaphore differ?", "en")
        sess._start_interview_answer("What about a reader-writer lock?", "en")
        gate.set()
        for _ in range(120):
            if len(calls) >= 3:
                break
            time.sleep(0.02)
        self.assertEqual(
            calls,
            ["What is a mutex?", "How does a semaphore differ?", "What about a reader-writer lock?"],
        )

    def test_typed_ask_while_busy_is_queued_not_rejected(self):
        sess = self._session()
        sess._busy = True
        sess.ask("typed?", None, "ask")
        emits = [c.args[0] for c in sess.emit.call_args_list]
        self.assertFalse(any(e.get("type") == "done" for e in emits))
        self.assertEqual(len(sess._pending_asks), 1)

    def test_cancel_then_new_ask_old_thread_does_not_release_busy(self):
        # Issue #2/#5: cancel steals the token, so the OLD work() thread's
        # finally must not release the NEW generation's busy or emit a phase.
        threading = __import__("threading")
        sess = self._session()
        calls: list[str] = []
        gate1, gate2 = threading.Event(), threading.Event()

        def fake_pt(text, mode, *a, **kw):
            calls.append(text)
            (gate1 if len(calls) == 1 else gate2).wait()

        sess.pipeline.process_text = fake_pt
        sess._start_interview_answer("What is a mutex?", "en")
        for _ in range(40):
            if len(calls) >= 1:
                break
            time.sleep(0.02)
        sess.cancel_generate()
        sess._start_interview_answer("How does a semaphore differ?", "en")
        for _ in range(40):
            if len(calls) >= 2:
                break
            time.sleep(0.02)
        before = len(sess.emit.call_args_list)
        gate1.set()  # release the OLD question's thread
        for _ in range(40):
            time.sleep(0.02)
        self.assertTrue(sess._busy, "new generation's busy was clobbered by the stale thread")
        phases_after = [
            c.args[0]
            for c in sess.emit.call_args_list[before:]
            if c.args and c.args[0].get("type") == "phase"
        ]
        self.assertFalse(
            any(p.get("engine") == "idle" for p in phases_after),
            f"stale thread emitted an idle phase over the new generation: {phases_after}",
        )
        gate2.set()

    def test_release_busy_ignores_stale_token(self):
        sess = self._session()
        tok = sess._claim_busy()
        self.assertIsNotNone(tok)
        sess.cancel_generate()
        # The old token is stale now: releasing with it must not throw and must
        # leave busy as cancel left it (False, no token).
        sess._release_busy(tok)
        self.assertFalse(sess._busy)
        self.assertIsNone(sess._busy_token)

    def test_queue_cleared_between_check_and_pop_releases_busy(self):
        # _pending_q.clear() can run on another thread between the non-empty
        # check and popleft() in work()'s finally. The IndexError must release
        # the token we just claimed, not leave busy stuck forever (every future
        # voice question would only get "Question queued").
        sess = self._session()

        class _PopBomb:
            def __bool__(self):
                return True

            def popleft(self):
                raise IndexError("queue cleared between check and pop")

        sess._pending_q = _PopBomb()
        sess._drain_pending_ask = mock.Mock()
        sess._start_interview_answer("What is a mutex?", "en")
        for _ in range(60):
            if not sess._busy:
                break
            time.sleep(0.02)
        self.assertFalse(sess._busy, "busy leaked after a mid-pop clear")
        self.assertIsNone(sess._busy_token)
        sess._drain_pending_ask.assert_called_once()


class ClearResetTests(unittest.TestCase):
    """A 'clear' is a full session reset: cancel the generation, drop turn
    state, and wipe QA history + recent finals so the same question can be
    asked again without a duplicate rejection."""

    def _session(self) -> Session:
        sess = Session.__new__(Session)
        sess.cfg = {"stt": {}, "ui": {}, "llm": {}}
        sess._workspace = "interview"
        sess._listener = object()
        sess._manual = False
        sess._busy = False
        sess._busy_lock = __import__("threading").Lock()
        sess._busy_token = None
        sess._pending_q = deque(maxlen=8)
        sess._pending_wait = (None, 0.0, None)
        sess._pending_asks = []
        sess._pending_speaker = None
        sess._recent_finals = []
        sess._follow_lang = None
        sess._follow_switch_lang = None
        sess._follow_switch_hits = 0
        sess._last_voice_at = 0.0
        sess._meeting_flush_timer = None
        sess._meeting_lock = __import__("threading").Lock()
        sess._interview_lock = __import__("threading").Lock()
        sess.user_id = None
        sess.emit = mock.Mock()
        sess.pipeline = mock.Mock()
        sess.pipeline._qa_history = []
        sess.pipeline._last_answer = ""
        sess.pipeline._cancel = __import__("threading").Event()
        sess.pipeline.process_text = mock.Mock()
        # #191: the interview path now asks the model before answering.
        sess.pipeline.judge_qa = mock.Mock(side_effect=judge_reply("ready", "What is CAP theorem?"))
        return sess

    def test_clear_resets_qa_history_and_recent_finals(self):
        sess = self._session()
        sess.pipeline._qa_history = [{"q": "What is CAP theorem?"}]
        sess.pipeline._last_answer = "CAP is consistency, availability, partition tolerance."
        sess._recent_finals = [("What is CAP theorem?", time.time())]
        sess.dispatch({"type": "clear"})
        self.assertEqual(sess.pipeline._qa_history, [])
        self.assertEqual(sess.pipeline._last_answer, "")
        self.assertEqual(sess._recent_finals, [])

    def test_clear_drops_the_pending_candidate_and_cancels_its_timer(self):
        # #191: clear must cancel the settle timer, drop the buffer, and bump the
        # QA generation so an in-flight judgement cannot answer into the new session.
        sess = self._session()
        sess._qa_buffer = [
            {
                "id": "t1:1",
                "text": "half a question",
                "lang": None,
                "at": time.time(),
                "turn": 1,
                "revision": False,
            }
        ]
        sess._qa_version = 3
        sess._qa_gen = 2
        sess._qa_schedule_judge()
        self.assertIsNotNone(sess._qa_timer)
        sess.dispatch({"type": "clear"})
        time.sleep(0.3)
        sess.pipeline.process_text.assert_not_called()
        sess.pipeline.judge_qa.assert_not_called()
        self.assertIsNone(sess._qa_timer)
        self.assertEqual(sess._qa_buffer, [])
        self.assertGreater(sess._qa_gen, 2)

    def test_same_question_after_clear_is_not_rejected_as_duplicate(self):
        sess = self._session()
        sess._remember_final("What is CAP theorem?")
        sess.dispatch({"type": "clear"})
        sess._start_interview_answer = mock.Mock()
        sess._on_final("What is CAP theorem?")
        # #191: completeness now comes from the (stubbed) model after the settle
        # window, so wait for the answer instead of assuming a synchronous start.
        for _ in range(300):
            if sess._start_interview_answer.called:
                break
            time.sleep(0.02)
        sess._start_interview_answer.assert_called_once()


class ListenAskRoutingTests(unittest.TestCase):
    def test_listen_ask_emits_question_so_cards_can_bind(self):
        events: list[dict] = []
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "max_tokens": 80}}
        pipe.emit = events.append
        pipe._provider = "deepseek"
        pipe._model = "deepseek-v4-flash"
        pipe.client = mock.Mock()
        pipe.client.chat.completions.create.return_value = []
        pipe._qa_history = []
        pipe._last_answer = ""
        pipe._cancel = __import__("threading").Event()
        pipe._gen_seq = 0
        pipe.user_id = None
        pipe.usage_session_id = None
        pipe._heard_lang = None

        pipe.process_text("[NOD_ASK:zh]\nListener question: 找到这个联盟营销的网站", "listen_ask")
        question = next(e for e in events if e.get("type") == "question")
        self.assertTrue(question["id"])
        self.assertTrue(question["text"].startswith("[NOD_ASK"))

    def test_transient_llm_error_retries_once(self):
        events: list[dict] = []
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "max_tokens": 80}}
        pipe.emit = events.append
        pipe._provider = "deepseek"
        pipe._model = "deepseek-v4-flash"
        pipe._qa_history = []
        pipe._last_answer = ""
        pipe._cancel = __import__("threading").Event()
        pipe._gen_seq = 0
        pipe.user_id = None
        pipe.usage_session_id = None
        pipe._heard_lang = None

        class _Delta:
            content = "Beijing is the capital."
            reasoning_content = None

        class _Choice:
            delta = _Delta()

        class _Chunk:
            choices = [_Choice()]

        pipe.client = mock.Mock()
        pipe.client.chat.completions.create.side_effect = [
            ConnectionError("network timeout"),
            [_Chunk()],
        ]
        pipe.process_text("Where is the capital of China?", "ask")
        self.assertEqual(pipe.client.chat.completions.create.call_count, 2)
        self.assertTrue(any(e.get("type") == "chunk" and "Beijing" in (e.get("text") or "") for e in events))
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is True for e in events))

    def test_metering_failure_still_emits_done(self):
        # The answer already streamed. If accounting blows up after it, the
        # client never releases the translate gate and sticks on Translating.
        events: list[dict] = []
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "max_tokens": 80}}
        pipe.emit = events.append
        pipe._provider = "deepseek"
        pipe._model = "deepseek-v4-flash"
        pipe._qa_history = []
        pipe._last_answer = ""
        pipe._cancel = __import__("threading").Event()
        pipe._gen_seq = 0
        pipe.user_id = "u1"
        pipe.usage_session_id = "s1"
        pipe._heard_lang = None

        class _Delta:
            content = "Beijing is the capital."
            reasoning_content = None

        class _Choice:
            delta = _Delta()

        class _Chunk:
            choices = [_Choice()]

        pipe.client = mock.Mock()
        pipe.client.chat.completions.create.return_value = [_Chunk()]

        import server.meter as meter

        with mock.patch.object(meter, "check_can_generate", return_value=(True, {"ok": True})), \
             mock.patch.object(meter, "consume_llm", side_effect=RuntimeError("db is down")):
            pipe.process_text("Where is the capital of China?", "ask")

        self.assertTrue(
            any(e.get("type") == "chunk" and "Beijing" in (e.get("text") or "") for e in events),
            "answer should still stream",
        )
        self.assertTrue(
            any(e.get("type") == "done" for e in events),
            f"no done emitted, client would hang; got {[e.get('type') for e in events]}",
        )

    def test_cancelled_generation_still_emits_done(self):
        events: list[dict] = []
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "max_tokens": 80}}
        pipe.emit = events.append
        pipe._provider = "deepseek"
        pipe._model = "deepseek-v4-flash"
        pipe._qa_history = []
        pipe._last_answer = ""
        pipe._cancel = __import__("threading").Event()
        pipe._gen_seq = 0
        pipe.user_id = None
        pipe.usage_session_id = None
        pipe._heard_lang = None

        class _Delta:
            content = "Beijing"
            reasoning_content = None

        class _Choice:
            delta = _Delta()

        class _Chunk:
            choices = [_Choice()]

        def stream():
            pipe._cancel.set()
            yield _Chunk()

        pipe.client = mock.Mock()
        pipe.client.chat.completions.create.return_value = stream()
        pipe.process_text("Where is the capital of China?", "ask")
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is False for e in events))
        self.assertFalse(any(e.get("type") == "chunk" for e in events))

    def test_translate_prompt_allows_italian(self):
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {}}
        messages = pipe._build_messages(
            "Translate to Italian.\nSource language: English.\nTranslate only this line:\nHello there",
            "translate",
        )
        sys_msg = messages[0]["content"]
        self.assertNotIn("that is not Chinese, English, or Japanese", sys_msg)
        self.assertIn("Italian", sys_msg)
        self.assertIn("requested target language", sys_msg)

    def test_ask_prompt_is_neutral_without_role(self):
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"profile": {}, "llm": {}, "stt": {}}
        pipe._qa_history = []
        pipe._heard_lang = "zh"
        messages = pipe._build_messages("新西兰今天天气怎么样", "ask")
        sys_msg = messages[0]["content"]
        user_msg = messages[1]["content"]
        self.assertNotIn("Software Engineer", sys_msg)
        self.assertNotIn("interview coach", sys_msg.lower())
        self.assertNotIn("Interviewer question:", user_msg)
        self.assertIn("neutral", sys_msg.lower())
        self.assertIn("Question:", user_msg)

    def test_notes_tag_follows_notes_language(self):
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {}}
        messages = pipe._build_messages(
            "[NOD_NOTES:it]\nOUTPUT LANGUAGE (hard rule): Write the entire notes in Italian only.\n"
            "Write structured notes for a live session\nSome bullets\n",
            "notes",
        )
        sys_msg = messages[0]["content"]
        self.assertIn("OUTPUT LANGUAGE", sys_msg)
        self.assertIn("Italian", sys_msg)

    def test_notes_auto_does_not_force_language(self):
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {}}
        messages = pipe._build_messages(
            "[NOD_NOTES:auto]\nWrite structured notes for a live session\nSome bullets\n",
            "notes",
        )
        sys_msg = messages[0]["content"]
        self.assertNotIn("OUTPUT LANGUAGE", sys_msg)

    def test_translate_prompt_keeps_truncated_lines_and_product_names(self):
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {}}
        messages = pipe._build_messages(
            "Translate to Chinese.\nSource language: English.\nTranslate only this line:\nNow it will be able to actually",
            "translate",
        )
        sys_msg = messages[0]["content"]
        self.assertIn(
            "If the line ends mid-sentence (no terminal punctuation, or ends with a preposition / article / conjunction / auxiliary), translate only what is there and end the translation without terminal punctuation. Never complete, guess, or round off the sentence.",
            sys_msg,
        )
        self.assertIn(
            "Keep product names, brand names, and capitalized proper nouns exactly as written in the source (do not translate or transliterate them); keep their original casing.",
            sys_msg,
        )

    def test_notes_and_listen_ask_omit_translate_truncation_rules(self):
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {}}
        mid = "Never complete, guess, or round off the sentence."
        names = "do not translate or transliterate them"
        notes = pipe._build_messages(
            "[NOD_NOTES:auto]\nWrite structured notes for a live session\nSome bullets\n",
            "notes",
        )[0]["content"]
        ask = pipe._build_messages(
            "[NOD_ASK:auto]\nListener question: Why?\nTranscript (use when relevant):\n(empty)",
            "listen_ask",
        )[0]["content"]
        self.assertNotIn(mid, notes)
        self.assertNotIn(names, notes)
        self.assertNotIn(mid, ask)
        self.assertNotIn(names, ask)

    def test_notes_prompt_asks_for_spoken_speaker_names(self):
        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {}}
        notes = pipe._build_messages(
            "[NOD_NOTES:auto]\nWrite structured notes for a live session\nSome bullets\n",
            "notes",
        )[0]["content"]
        ask = pipe._build_messages(
            "[NOD_ASK:auto]\nListener question: Why?\nTranscript (use when relevant):\n(empty)",
            "listen_ask",
        )[0]["content"]
        translate = pipe._build_messages(
            "Translate to Chinese.\nSource language: English.\nTranslate only this line:\nHello",
            "translate",
        )[0]["content"]
        self.assertIn("speakers is an array", notes)
        self.assertIn("Never infer a name from topic, role, or context", notes)
        self.assertNotIn("speakers is an array", ask)
        self.assertNotIn("speakers is an array", translate)


class MailerEscapeTests(unittest.TestCase):
    def test_feedback_html_is_escaped(self):
        from server import mailer

        sent: dict[str, str] = {}

        def fake_send(to, subject, html, text):
            sent["html"] = html
            return True

        with mock.patch.object(mailer, "send_mail", fake_send):
            mailer.send_feedback_copy("admin@example.com", "a@b.co", "<img src=x onerror=alert(1)>")
        self.assertNotIn("<img", sent["html"])
        self.assertIn("&lt;img", sent["html"])


if __name__ == "__main__":
    logging.basicConfig()
    unittest.main()

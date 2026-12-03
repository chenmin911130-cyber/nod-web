"""Behavioral timeout tests for Ollama streaming and the notes ladder.

Every transport here is a real socket on 127.0.0.1 with scripted delays. No
test reads or asserts request extensions: the assertions are what the consumer
received, which fallback ran, and how long the wall clock took.
"""

from __future__ import annotations

import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

import httpx
import openai

from server import ollama_llm
from server.app import Pipeline, _close_llm_stream


# --- local fake SSE servers -------------------------------------------------


class _FakeSSEServer:
    def __init__(self, script):
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_POST(self):
                length = int(self.headers.get("content-length") or 0)
                if length:
                    self.rfile.read(length)
                try:
                    script(self)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                self.close_connection = True

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}/v1"

    def shutdown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def _headers(handler) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Transfer-Encoding", "chunked")
    handler.end_headers()


def _chunk(handler, payload: str) -> None:
    raw = payload.encode()
    handler.wfile.write(f"{len(raw):X}\r\n".encode() + raw + b"\r\n")
    handler.wfile.flush()


def _ollama_text(text, *, usage=None):
    body = {"choices": [{"delta": {"content": text}}]}
    if usage is not None:
        body["usage"] = usage
    return "data: " + json.dumps(body) + "\n\n"


def _ollama_empty():
    return "data: " + json.dumps({"choices": [{"delta": {"content": None}}]}) + "\n\n"


def _ollama_usage(inp, out):
    return (
        "data: "
        + json.dumps(
            {
                "choices": [],
                "usage": {"prompt_tokens": inp, "completion_tokens": out},
            }
        )
        + "\n\n"
    )


def _done(handler) -> None:
    _chunk(handler, "data: [DONE]\n\n")


def _openai_text(text):
    return (
        "data: "
        + json.dumps(
            {
                "id": "1",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "fake",
                "choices": [
                    {"index": 0, "delta": {"content": text}, "finish_reason": None}
                ],
            }
        )
        + "\n\n"
    )


def _openai_usage(inp, out):
    return (
        "data: "
        + json.dumps(
            {
                "id": "1",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "fake",
                "choices": [],
                "usage": {"prompt_tokens": inp, "completion_tokens": out},
            }
        )
        + "\n\n"
    )


def _simple_chunk(text=None, usage=None):
    choices = []
    if text is not None:
        choices = [
            SimpleNamespace(delta=SimpleNamespace(content=text, reasoning_content=None))
        ]
    usage_obj = None
    if usage is not None:
        usage_obj = SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1])
    return SimpleNamespace(choices=choices, usage=usage_obj)


# --- pipeline / fake DeepSeek helpers --------------------------------------


class _FakeCompletions:
    def __init__(self, items):
        self.items = list(items)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if not self.items:
            raise AssertionError("unexpected DeepSeek call")
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return iter(item)


class _FakeDeepSeek:
    def __init__(self, items):
        self.completions = _FakeCompletions(items)
        self.chat = SimpleNamespace(completions=self.completions)


def _notes_pipe(events: list[dict] | None = None) -> Pipeline:
    pipe = Pipeline.__new__(Pipeline)
    pipe.cfg = {
        "llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "max_tokens": 80}
    }
    pipe.emit = events.append if events is not None else (lambda _e: None)
    pipe._provider = "deepseek"
    pipe._model = "deepseek-v4-flash"
    pipe._qa_history = []
    pipe._last_answer = ""
    pipe._cancel = threading.Event()
    pipe._gen_seq = 0
    pipe._stream = None
    pipe._stream_mu = threading.Lock()
    pipe.user_id = None
    pipe.usage_session_id = None
    pipe._heard_lang = None
    pipe.client = mock.Mock()
    return pipe


def _run_validated(pipe: Pipeline, answer_client):
    return pipe._generate_notes_validated(
        messages=[{"role": "user", "content": "Write notes"}],
        model="deepseek-v4-flash",
        max_tokens=200,
        answer_client=answer_client,
        qid="q1",
        seq=0,
        t0=time.time(),
        llm={},
    )


def _run_process_notes(pipe: Pipeline, answer_client, events: list[dict]):
    pipe.client = answer_client
    with mock.patch("server.app.ollama_configured", return_value=True):
        pipe.process_text("[NOD_NOTES:auto]\nWrite structured notes\nTalk", "notes")
    return events


def _note_chunks(raw: str, parts: int) -> list[str]:
    step = max(1, (len(raw) + parts - 1) // parts)
    return [raw[i : i + step] for i in range(0, len(raw), step)]


def _watchdog_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith("nod-watchdog")]


class _Base(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(
            "os.environ",
            {"OLLAMA_API_KEY": "dummy", "OLLAMA_BASE_URL": "http://127.0.0.1:1/v1"},
            clear=False,
        )
        self.env.start()
        self.servers: list[_FakeSSEServer] = []

    def tearDown(self):
        for server in self.servers:
            server.shutdown()
        self.env.stop()

    def _server(self, script) -> _FakeSSEServer:
        server = _FakeSSEServer(script)
        self.servers.append(server)
        return server

    def _use_ollama(self, server: _FakeSSEServer) -> None:
        os.environ["OLLAMA_BASE_URL"] = server.base

    def _ollama_stream(self, *, first_token=0.4, total=None, fallback=None):
        calls: list[int] = []
        fallback_chunks = [_simple_chunk("FALLBACK")]

        def default_fallback():
            calls.append(1)
            return iter(fallback_chunks)

        selected = default_fallback if fallback is None else fallback
        stream = ollama_llm.chat_completions_with_ollama_fallback(
            kwargs={"model": "m", "messages": [], "stream": True},
            ollama_timeout=first_token,
            fallback=selected,
            total_budget_s=total,
        )
        return stream, calls


# --- Ollama transport layer (C1-C7) ----------------------------------------


class OllamaTimeoutBehaviorTests(_Base):
    def test_c1_pause_longer_than_first_token_but_under_inter_chunk_survives(self):
        def script(handler):
            _headers(handler)
            _chunk(handler, _ollama_text("A"))
            time.sleep(0.8)
            _chunk(handler, _ollama_text("B"))
            _done(handler)

        server = self._server(script)
        self._use_ollama(server)
        with mock.patch.object(ollama_llm, "OLLAMA_STREAM_INTER_CHUNK_READ_S", 1.2):
            stream, fallback_calls = self._ollama_stream(first_token=0.4)
            started = time.monotonic()
            pieces = [c.choices[0].delta.content for c in stream]
            elapsed = time.monotonic() - started
        self.assertEqual(pieces, ["A", "B"])
        self.assertEqual(fallback_calls, [])
        self.assertGreaterEqual(elapsed, 0.8 * 0.8)
        self.assertLess(elapsed, 0.8 + 2.0)

    def test_c2_pause_over_inter_chunk_fails_at_inter_chunk_not_first_token(self):
        def script(handler):
            _headers(handler)
            _chunk(handler, _ollama_text("A"))
            time.sleep(2.5)
            _chunk(handler, _ollama_text("B"))
            _done(handler)

        server = self._server(script)
        self._use_ollama(server)
        with mock.patch.object(ollama_llm, "OLLAMA_STREAM_INTER_CHUNK_READ_S", 1.2):
            stream, fallback_calls = self._ollama_stream(first_token=0.4)
            started = time.monotonic()
            pieces: list[str] = []
            error: BaseException | None = None
            try:
                for chunk in stream:
                    pieces.append(chunk.choices[0].delta.content)
            except BaseException as exc:  # noqa: BLE001 - asserted below
                error = exc
            elapsed = time.monotonic() - started
        self.assertEqual(pieces, ["A"])
        self.assertIsInstance(error, (httpx.TimeoutException, httpx.ReadError))
        self.assertEqual(fallback_calls, [])
        self.assertGreaterEqual(elapsed, 1.2 * 0.8)
        self.assertLess(elapsed, 1.2 + 1.5)

    def test_c3_keepalive_comments_do_not_satisfy_the_first_token_budget(self):
        def script(handler):
            _headers(handler)
            for _ in range(30):
                _chunk(handler, ": ping\n\n")
                time.sleep(0.1)

        server = self._server(script)
        self._use_ollama(server)
        with mock.patch.object(ollama_llm, "OLLAMA_STREAM_INTER_CHUNK_READ_S", 1.2):
            stream, fallback_calls = self._ollama_stream(first_token=0.4)
            started = time.monotonic()
            pieces = [getattr(c.choices[0].delta, "content", None) for c in stream]
            elapsed = time.monotonic() - started
        self.assertEqual(pieces, ["FALLBACK"])
        self.assertEqual(fallback_calls, [1])
        self.assertGreaterEqual(elapsed, 0.4 * 0.8)
        self.assertLess(elapsed, 0.4 + 1.5)

    def test_c3_empty_and_role_only_deltas_do_not_satisfy_the_budget(self):
        def script(handler):
            _headers(handler)
            for _ in range(30):
                _chunk(handler, _ollama_empty())
                _chunk(handler, _ollama_usage(1, 0))
                time.sleep(0.1)

        server = self._server(script)
        self._use_ollama(server)
        with mock.patch.object(ollama_llm, "OLLAMA_STREAM_INTER_CHUNK_READ_S", 1.2):
            stream, fallback_calls = self._ollama_stream(first_token=0.4)
            started = time.monotonic()
            pieces = [
                getattr(c.choices[0].delta, "content", None) if c.choices else None
                for c in stream
            ]
            elapsed = time.monotonic() - started
        self.assertEqual(pieces[-1], "FALLBACK")
        self.assertEqual(fallback_calls, [1])
        self.assertGreaterEqual(elapsed, 0.4 * 0.8)
        self.assertLess(elapsed, 0.4 + 1.5)

    def test_c4_blackhole_before_headers_falls_back_on_the_first_token_budget(self):
        def script(handler):
            time.sleep(3.0)

        server = self._server(script)
        self._use_ollama(server)
        stream, fallback_calls = self._ollama_stream(first_token=0.4)
        started = time.monotonic()
        pieces = [c.choices[0].delta.content for c in stream]
        elapsed = time.monotonic() - started
        self.assertEqual(pieces, ["FALLBACK"])
        self.assertEqual(fallback_calls, [1])
        self.assertGreaterEqual(elapsed, 0.4 * 0.8)
        self.assertLess(elapsed, 0.4 + 1.5)

    def test_c5_web_tools_final_stream_uses_inter_chunk_not_default(self):
        def slow_but_ok(handler):
            _headers(handler)
            _chunk(handler, _ollama_text("A"))
            time.sleep(0.8)
            _chunk(handler, _ollama_text("B"))
            _done(handler)

        server = self._server(slow_but_ok)
        self._use_ollama(server)
        with mock.patch.object(ollama_llm, "OLLAMA_STREAM_INTER_CHUNK_READ_S", 1.2):
            client, response, inner = ollama_llm._ollama_open_sse_stream(
                {"model": "m", "messages": []}, 0.4
            )
            try:
                pieces = [c.choices[0].delta.content for c in inner]
            finally:
                inner.close()
                response.close()
                client.close()
        self.assertEqual(pieces, ["A", "B"])

        def too_slow(handler):
            _headers(handler)
            _chunk(handler, _ollama_text("A"))
            time.sleep(2.5)
            _chunk(handler, _ollama_text("B"))
            _done(handler)

        server2 = self._server(too_slow)
        self._use_ollama(server2)
        with mock.patch.object(ollama_llm, "OLLAMA_STREAM_INTER_CHUNK_READ_S", 1.2):
            client, response, inner = ollama_llm._ollama_open_sse_stream(
                {"model": "m", "messages": []}, 0.4
            )
            started = time.monotonic()
            pieces = []
            error: BaseException | None = None
            try:
                for chunk in inner:
                    pieces.append(chunk.choices[0].delta.content)
            except BaseException as exc:  # noqa: BLE001 - asserted below
                error = exc
            finally:
                inner.close()
                response.close()
                client.close()
            elapsed = time.monotonic() - started
        self.assertEqual(pieces, ["A"])
        self.assertIsInstance(error, (httpx.TimeoutException, httpx.ReadError))
        self.assertGreaterEqual(elapsed, 1.2 * 0.8)
        self.assertLess(elapsed, 1.2 + 1.5)

    def test_c6_total_budget_stops_a_trickling_stream(self):
        def script(handler):
            _headers(handler)
            i = 0
            for _ in range(100):
                _chunk(handler, _ollama_text(str(i)))
                i += 1
                time.sleep(0.2)

        server = self._server(script)
        self._use_ollama(server)
        stream, fallback_calls = self._ollama_stream(first_token=0.4, total=1.0)
        started = time.monotonic()
        pieces: list[str] = []
        error: BaseException | None = None
        try:
            for chunk in stream:
                pieces.append(chunk.choices[0].delta.content)
        except BaseException as exc:  # noqa: BLE001 - asserted below
            error = exc
        elapsed = time.monotonic() - started
        self.assertTrue(pieces)
        self.assertIsInstance(error, httpx.ReadTimeout)
        self.assertIn("total budget", str(error))
        self.assertEqual(fallback_calls, [])
        self.assertGreaterEqual(elapsed, 1.0 * 0.8)
        self.assertLess(elapsed, 1.0 + 1.5)

        stream, _calls = self._ollama_stream(
            first_token=0.4, total=1.0, fallback=None
        )
        with self.assertRaises(httpx.ReadTimeout):
            for _chunk_obj in stream:
                pass

    def test_c7_no_watchdog_threads_leak_after_completion_or_close(self):
        def script(handler):
            _headers(handler)
            _chunk(handler, _ollama_text("A"))
            _done(handler)

        server = self._server(script)
        self._use_ollama(server)
        baseline = len(_watchdog_threads())
        stream, _calls = self._ollama_stream(first_token=0.4)
        self.assertEqual([c.choices[0].delta.content for c in stream], ["A"])
        stream.close()
        self.assertEqual(len(_watchdog_threads()), baseline)

        def slow(handler):
            _headers(handler)
            _chunk(handler, _ollama_text("A"))
            time.sleep(2.0)

        server2 = self._server(slow)
        self._use_ollama(server2)
        stream2, _calls = self._ollama_stream(first_token=0.4)
        it = iter(stream2)
        self.assertEqual(next(it).choices[0].delta.content, "A")
        stream2.close()
        self.assertEqual(len(_watchdog_threads()), baseline)


# --- Notes ladder (C8-C15) --------------------------------------------------


class NotesTimeoutBehaviorTests(_Base):
    def test_c8_valid_ollama_result_late_in_the_window_is_kept(self):
        raw = json.dumps({"summary": "late", "takeaways": ["a"]})
        chunks = _note_chunks(raw, 8)

        def script(handler):
            _headers(handler)
            for piece in chunks:
                _chunk(handler, _ollama_text(piece))
                time.sleep(0.3)
            _done(handler)

        server = self._server(script)
        self._use_ollama(server)
        client = _FakeDeepSeek([AssertionError("DeepSeek must not be called")])
        pipe = _notes_pipe()
        with mock.patch.multiple(
            "server.app",
            OLLAMA_NOTES_DEADLINE_S=3.0,
            OLLAMA_NOTES_FIRST_TOKEN_S=0.5,
            OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
            OLLAMA_NOTES_DEEPSEEK_BUDGET_S=2.0,
        ):
            started = time.monotonic()
            result = _run_validated(pipe, client)
            elapsed = time.monotonic() - started
        self.assertIsNotNone(result)
        answer, _usage = result
        self.assertEqual(json.loads(answer)["summary"], "late")
        self.assertEqual(client.completions.calls, [])
        self.assertGreaterEqual(elapsed, 2.4 * 0.8)
        self.assertLess(elapsed, 3.0 + 1.5)

    def test_c9_silent_ollama_falls_to_deepseek_at_the_first_token_budget(self):
        def script(handler):
            time.sleep(3.0)

        server = self._server(script)
        self._use_ollama(server)
        client = _FakeDeepSeek([[_simple_chunk('{"summary":"ds","takeaways":[]}')]])
        pipe = _notes_pipe()
        with mock.patch.multiple(
            "server.app",
            OLLAMA_NOTES_DEADLINE_S=3.0,
            OLLAMA_NOTES_FIRST_TOKEN_S=0.5,
            OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
            OLLAMA_NOTES_DEEPSEEK_BUDGET_S=2.0,
        ):
            started = time.monotonic()
            result = _run_validated(pipe, client)
            elapsed = time.monotonic() - started
        self.assertIsNotNone(result)
        self.assertEqual(json.loads(result[0])["summary"], "ds")
        self.assertEqual(len(client.completions.calls), 1)
        self.assertEqual(client.completions.calls[0]["timeout"], 2.0)
        self.assertGreaterEqual(elapsed, 0.5 * 0.8)
        self.assertLess(elapsed, 0.5 + 2.5)

    def test_c10_hung_deepseek_is_bounded_and_emits_no_partial(self):
        def blackhole(handler):
            time.sleep(5.0)

        ollama_server = self._server(blackhole)
        ds_server = self._server(blackhole)
        self._use_ollama(ollama_server)
        client = openai.OpenAI(
            api_key="x", base_url=ds_server.base, max_retries=0
        )
        events: list[dict] = []
        pipe = _notes_pipe(events)
        try:
            with mock.patch.multiple(
                "server.app",
                OLLAMA_NOTES_DEADLINE_S=2.0,
                OLLAMA_NOTES_FIRST_TOKEN_S=0.4,
                OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
                OLLAMA_NOTES_DEEPSEEK_BUDGET_S=0.6,
            ):
                started = time.monotonic()
                result = _run_validated(pipe, client)
                elapsed = time.monotonic() - started
        finally:
            client.close()
        self.assertIsNone(result)
        self.assertEqual([e for e in events if e.get("type") == "chunk"], [])
        self.assertEqual(len([e for e in events if e.get("type") == "error"]), 1)
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is False for e in events))
        self.assertLess(elapsed, 0.4 + 0.6 + 2.0)

    def test_c10_deepseek_headers_then_stall_is_bounded_and_emits_no_partial(self):
        def stall_mid_body(handler):
            _headers(handler)
            _chunk(handler, _openai_text('{"summary":'))
            time.sleep(5.0)

        def blackhole(handler):
            time.sleep(5.0)

        ollama_server = self._server(blackhole)
        ds_server = self._server(stall_mid_body)
        self._use_ollama(ollama_server)
        client = openai.OpenAI(
            api_key="x", base_url=ds_server.base, max_retries=0
        )
        events: list[dict] = []
        pipe = _notes_pipe(events)
        try:
            with mock.patch.multiple(
                "server.app",
                OLLAMA_NOTES_DEADLINE_S=2.0,
                OLLAMA_NOTES_FIRST_TOKEN_S=0.4,
                OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
                OLLAMA_NOTES_DEEPSEEK_BUDGET_S=0.6,
            ):
                started = time.monotonic()
                result = _run_validated(pipe, client)
                elapsed = time.monotonic() - started
        finally:
            client.close()
        self.assertIsNone(result)
        self.assertEqual([e for e in events if e.get("type") == "chunk"], [])
        self.assertEqual(len([e for e in events if e.get("type") == "error"]), 1)
        self.assertFalse(
            any("summary" in str(e.get("text", "")) for e in events if e.get("type") == "chunk")
        )
        self.assertLess(elapsed, 0.4 + 0.6 + 2.0)

    def test_c11_valid_deepseek_stream_across_ollama_deadline_is_kept_with_usage(self):
        raw = json.dumps({"summary": "deepseek-long", "takeaways": ["a"]})
        chunks = _note_chunks(raw, 6)

        def ds_script(handler):
            _headers(handler)
            for piece in chunks:
                _chunk(handler, _openai_text(piece))
                time.sleep(0.25)
            _chunk(handler, _openai_usage(11, 22))
            _done(handler)

        def blackhole(handler):
            time.sleep(3.0)

        ollama_server = self._server(blackhole)
        ds_server = self._server(ds_script)
        self._use_ollama(ollama_server)
        client = openai.OpenAI(api_key="x", base_url=ds_server.base, max_retries=0)
        events: list[dict] = []
        pipe = _notes_pipe(events)
        pipe.user_id = "u"
        try:
            with mock.patch("server.meter.check_can_generate", return_value=(True, {})), mock.patch.multiple(
                "server.app",
                OLLAMA_NOTES_DEADLINE_S=1.0,
                OLLAMA_NOTES_FIRST_TOKEN_S=0.4,
                OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
                OLLAMA_NOTES_DEEPSEEK_BUDGET_S=3.0,
            ), mock.patch.object(pipe, "_record_usage") as record:
                started = time.monotonic()
                _run_process_notes(pipe, client, events)
                elapsed = time.monotonic() - started
        finally:
            client.close()
        emitted = [e for e in events if e.get("type") == "chunk"]
        self.assertEqual(len(emitted), 1)
        self.assertEqual(json.loads(emitted[0]["text"])["summary"], "deepseek-long")
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is True for e in events))
        self.assertTrue(record.called)
        self.assertEqual(record.call_args.args[5], (11, 22))
        self.assertGreaterEqual(elapsed, 1.2 * 0.8)
        self.assertLess(elapsed, 1.2 + 2.5)

    def test_c12_deepseek_stream_over_its_budget_emits_no_partial_json(self):
        raw = json.dumps({"summary": "too-slow-stream", "takeaways": ["a", "b", "c"]})
        chunks = _note_chunks(raw, 12)

        def ds_script(handler):
            _headers(handler)
            for piece in chunks:
                _chunk(handler, _openai_text(piece))
                time.sleep(0.2)
            _chunk(handler, _openai_usage(1, 2))
            _done(handler)

        def blackhole(handler):
            time.sleep(3.0)

        ollama_server = self._server(blackhole)
        ds_server = self._server(ds_script)
        self._use_ollama(ollama_server)
        client = openai.OpenAI(api_key="x", base_url=ds_server.base, max_retries=0)
        events: list[dict] = []
        pipe = _notes_pipe(events)
        try:
            with mock.patch.multiple(
                "server.app",
                OLLAMA_NOTES_DEADLINE_S=1.0,
                OLLAMA_NOTES_FIRST_TOKEN_S=0.4,
                OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
                OLLAMA_NOTES_DEEPSEEK_BUDGET_S=0.6,
            ):
                started = time.monotonic()
                result = _run_validated(pipe, client)
                elapsed = time.monotonic() - started
        finally:
            client.close()
        self.assertIsNone(result)
        self.assertEqual([e for e in events if e.get("type") == "chunk"], [])
        self.assertEqual(len([e for e in events if e.get("type") == "error"]), 1)
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is False for e in events))
        self.assertLess(elapsed, 0.4 + 0.6 + 2.0)

    def test_c13_late_single_chunk_deepseek_reply_keeps_real_usage(self):
        def ds_script(handler):
            _headers(handler)
            time.sleep(0.96)
            _chunk(handler, _openai_text('{"summary":"late-ds","takeaways":[]}'))
            _chunk(handler, _openai_usage(13, 17))
            _done(handler)

        def blackhole(handler):
            time.sleep(3.0)

        ollama_server = self._server(blackhole)
        ds_server = self._server(ds_script)
        self._use_ollama(ollama_server)
        client = openai.OpenAI(api_key="x", base_url=ds_server.base, max_retries=0)
        events: list[dict] = []
        pipe = _notes_pipe(events)
        pipe.user_id = "u"
        try:
            with mock.patch("server.meter.check_can_generate", return_value=(True, {})), mock.patch.multiple(
                "server.app",
                OLLAMA_NOTES_DEADLINE_S=0.8,
                OLLAMA_NOTES_FIRST_TOKEN_S=0.4,
                OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
                OLLAMA_NOTES_DEEPSEEK_BUDGET_S=1.2,
            ), mock.patch.object(pipe, "_record_usage") as record:
                started = time.monotonic()
                _run_process_notes(pipe, client, events)
                elapsed = time.monotonic() - started
        finally:
            client.close()
        emitted = [e for e in events if e.get("type") == "chunk"]
        self.assertEqual(len(emitted), 1)
        self.assertEqual(json.loads(emitted[0]["text"])["summary"], "late-ds")
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is True for e in events))
        self.assertEqual(record.call_args.args[5], (13, 17))
        self.assertGreaterEqual(elapsed, 0.96 * 0.8)
        self.assertLess(elapsed, 0.96 + 2.5)

    def test_c14_repair_retry_only_when_the_min_attempt_budget_remains(self):
        events: list[dict] = []
        pipe = _notes_pipe(events)
        calls: list[dict] = []

        def fake_ollama(*, kwargs, ollama_timeout, fallback, total_budget_s=None):
            calls.append(
                {
                    "ollama_timeout": ollama_timeout,
                    "total_budget_s": total_budget_s,
                    "fallback": fallback,
                }
            )
            if len(calls) == 1:
                return iter([_simple_chunk("not json")])
            return iter([_simple_chunk('{"summary":"repair","takeaways":[]}')])

        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback", side_effect=fake_ollama
        ), mock.patch("server.app.ollama_configured", return_value=True), mock.patch.multiple(
            "server.app",
            OLLAMA_NOTES_DEADLINE_S=5.0,
            OLLAMA_NOTES_FIRST_TOKEN_S=1.0,
            OLLAMA_NOTES_MIN_ATTEMPT_S=0.4,
            OLLAMA_NOTES_DEEPSEEK_BUDGET_S=1.0,
        ):
            result = _run_validated(pipe, _FakeDeepSeek([]))
        self.assertEqual(len(calls), 2)
        self.assertGreater(calls[1]["ollama_timeout"], 0.5)
        self.assertIsNotNone(calls[1]["total_budget_s"])
        self.assertGreater(calls[1]["total_budget_s"], 1.0)
        self.assertIsNone(calls[0]["fallback"])
        self.assertIsNotNone(result)
        self.assertEqual(json.loads(result[0])["summary"], "repair")

    def test_c14_invalid_json_without_min_budget_goes_straight_to_deepseek(self):
        events: list[dict] = []
        pipe = _notes_pipe(events)
        calls: list[dict] = []
        ds = _FakeDeepSeek([[_simple_chunk('{"summary":"ds","takeaways":[]}')]])

        def fake_ollama(*, kwargs, ollama_timeout, fallback, total_budget_s=None):
            calls.append({"ollama_timeout": ollama_timeout})

            def slow_invalid():
                yield _simple_chunk("not json")
                time.sleep(0.7)

            return slow_invalid()

        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback", side_effect=fake_ollama
        ), mock.patch("server.app.ollama_configured", return_value=True), mock.patch.multiple(
            "server.app",
            OLLAMA_NOTES_DEADLINE_S=1.0,
            OLLAMA_NOTES_FIRST_TOKEN_S=0.4,
            OLLAMA_NOTES_MIN_ATTEMPT_S=0.5,
            OLLAMA_NOTES_DEEPSEEK_BUDGET_S=1.0,
        ):
            result = _run_validated(pipe, ds)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(ds.completions.calls), 1)
        self.assertIsNotNone(result)
        self.assertEqual(json.loads(result[0])["summary"], "ds")

    def test_c15_valid_json_buffered_before_total_budget_fires_is_kept(self):
        raw = json.dumps({"summary": "stalled-but-complete", "takeaways": ["a"]})

        def script(handler):
            _headers(handler)
            _chunk(handler, _ollama_text(raw))
            time.sleep(3.0)

        server = self._server(script)
        self._use_ollama(server)
        client = _FakeDeepSeek([AssertionError("DeepSeek must not be called")])
        pipe = _notes_pipe()
        with mock.patch.multiple(
            "server.app",
            OLLAMA_NOTES_DEADLINE_S=0.8,
            OLLAMA_NOTES_FIRST_TOKEN_S=0.4,
            OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
            OLLAMA_NOTES_DEEPSEEK_BUDGET_S=1.0,
        ):
            started = time.monotonic()
            result = _run_validated(pipe, client)
            elapsed = time.monotonic() - started
        self.assertIsNotNone(result)
        self.assertEqual(json.loads(result[0])["summary"], "stalled-but-complete")
        self.assertEqual(client.completions.calls, [])
        self.assertGreaterEqual(elapsed, 0.8 * 0.8)
        self.assertLess(elapsed, 0.8 + 1.5)


# --- Watchdog abort reliability (repeated + all phases) ---------------------


class WatchdogAbortReliabilityTests(_Base):
    def test_ollama_total_budget_abort_repeated_five_times(self):
        def trickle(handler):
            _headers(handler)
            for i in range(100):
                _chunk(handler, _ollama_text(str(i)))
                time.sleep(0.08)

        server = self._server(trickle)
        self._use_ollama(server)
        baseline = len(_watchdog_threads())
        for iteration in range(5):
            with self.subTest(iteration=iteration):
                stream, fallback_calls = self._ollama_stream(first_token=0.4, total=0.4)
                started = time.monotonic()
                pieces: list[str] = []
                error: BaseException | None = None
                try:
                    for chunk in stream:
                        pieces.append(chunk.choices[0].delta.content)
                except BaseException as exc:  # noqa: BLE001 - asserted below
                    error = exc
                elapsed = time.monotonic() - started
                self.assertTrue(pieces)
                self.assertIsInstance(error, httpx.ReadTimeout)
                self.assertIn("total budget", str(error))
                self.assertEqual(fallback_calls, [])
                self.assertLess(elapsed, 0.4 + 1.5)
        self.assertEqual(len(_watchdog_threads()), baseline)

    def test_ollama_abort_before_headers_mid_body_and_trickling(self):
        baseline = len(_watchdog_threads())

        def blackhole(handler):
            time.sleep(5.0)

        def mid_body_stall(handler):
            _headers(handler)
            _chunk(handler, _ollama_text("A"))
            time.sleep(5.0)

        def trickle(handler):
            _headers(handler)
            for i in range(100):
                _chunk(handler, _ollama_text(str(i)))
                time.sleep(0.08)

        # (a) Before response headers: _OllamaOrFallbackStream (fallback=None)
        bh_server = self._server(blackhole)
        self._use_ollama(bh_server)
        stream = ollama_llm.chat_completions_with_ollama_fallback(
            kwargs={"model": "m", "messages": [], "stream": True},
            ollama_timeout=0.35,
            fallback=None,
        )
        started = time.monotonic()
        with self.assertRaises(httpx.ReadTimeout) as ctx:
            next(stream)
        elapsed = time.monotonic() - started
        self.assertIn("first-token budget", str(ctx.exception))
        self.assertLess(elapsed, 0.35 + 1.5)

        # (a2) Before response headers: _ollama_open_sse_stream (web-tools path)
        started = time.monotonic()
        with self.assertRaises(httpx.ReadTimeout) as ctx:
            ollama_llm._ollama_open_sse_stream({"model": "m", "messages": []}, 0.35)
        elapsed = time.monotonic() - started
        self.assertIn("first-token budget", str(ctx.exception))
        self.assertLess(elapsed, 0.35 + 1.5)

        # (b) Mid-body stall under full 15 s inter-chunk read timeout
        mid_server = self._server(mid_body_stall)
        self._use_ollama(mid_server)
        stream, fallback_calls = self._ollama_stream(first_token=0.35, total=0.5)
        started = time.monotonic()
        pieces: list[str] = []
        error: BaseException | None = None
        try:
            for chunk in stream:
                pieces.append(chunk.choices[0].delta.content)
        except BaseException as exc:  # noqa: BLE001 - asserted below
            error = exc
        elapsed = time.monotonic() - started
        self.assertEqual(pieces, ["A"])
        self.assertIsInstance(error, httpx.ReadTimeout)
        self.assertIn("total budget", str(error))
        self.assertEqual(fallback_calls, [])
        self.assertLess(elapsed, 0.5 + 1.5)

        # (c) Trickling stream on _ollama_open_sse_stream
        tr_server = self._server(trickle)
        self._use_ollama(tr_server)
        client, response, inner = ollama_llm._ollama_open_sse_stream(
            {"model": "m", "messages": []}, 0.35, total_budget_s=0.5
        )
        started = time.monotonic()
        pieces = []
        error = None
        try:
            for chunk in inner:
                pieces.append(chunk.choices[0].delta.content)
        except BaseException as exc:  # noqa: BLE001 - asserted below
            error = exc
        finally:
            inner.close()
            response.close()
            client.close()
        elapsed = time.monotonic() - started
        self.assertTrue(pieces)
        self.assertIsInstance(error, httpx.ReadTimeout)
        self.assertIn("total budget", str(error))
        self.assertLess(elapsed, 0.5 + 1.5)
        self.assertEqual(len(_watchdog_threads()), baseline)

    def test_deepseek_hung_abort_repeated_five_times(self):
        def blackhole(handler):
            time.sleep(5.0)

        ollama_server = self._server(blackhole)
        ds_server = self._server(blackhole)
        self._use_ollama(ollama_server)
        baseline = len(_watchdog_threads())
        for iteration in range(5):
            with self.subTest(iteration=iteration):
                client = openai.OpenAI(
                    api_key="x", base_url=ds_server.base, max_retries=0
                )
                events: list[dict] = []
                pipe = _notes_pipe(events)
                try:
                    with mock.patch.multiple(
                        "server.app",
                        OLLAMA_NOTES_DEADLINE_S=1.5,
                        OLLAMA_NOTES_FIRST_TOKEN_S=0.3,
                        OLLAMA_NOTES_MIN_ATTEMPT_S=0.2,
                        OLLAMA_NOTES_DEEPSEEK_BUDGET_S=0.4,
                    ):
                        started = time.monotonic()
                        result = _run_validated(pipe, client)
                        elapsed = time.monotonic() - started
                finally:
                    client.close()
                self.assertIsNone(result)
                self.assertEqual([e for e in events if e.get("type") == "chunk"], [])
                self.assertEqual(len([e for e in events if e.get("type") == "error"]), 1)
                self.assertLess(elapsed, 0.3 + 0.4 + 1.5)
        self.assertEqual(len(_watchdog_threads()), baseline)

    def test_deepseek_abort_before_headers_mid_body_and_trickling(self):
        baseline = len(_watchdog_threads())

        def blackhole(handler):
            time.sleep(5.0)

        def mid_body_stall(handler):
            _headers(handler)
            _chunk(handler, _openai_text('{"summary":'))
            time.sleep(0.3)
            _chunk(handler, _openai_text('"partial'))
            time.sleep(5.0)

        def trickle(handler):
            _headers(handler)
            for _ in range(50):
                _chunk(handler, _openai_text("x"))
                time.sleep(0.08)

        cases = [
            ("before_headers_no_retry", blackhole, 0),
            ("before_headers_with_retries", blackhole, 2),
            ("mid_body_stall", mid_body_stall, 0),
            ("trickling", trickle, 0),
        ]
        for name, script, retries in cases:
            with self.subTest(case=name):
                ds_server = self._server(script)
                client = openai.OpenAI(
                    api_key="x", base_url=ds_server.base, max_retries=retries
                )
                events: list[dict] = []
                pipe = _notes_pipe(events)
                try:
                    with mock.patch("server.app.ollama_configured", return_value=False), mock.patch.multiple(
                        "server.app",
                        OLLAMA_NOTES_DEEPSEEK_BUDGET_S=0.5,
                    ):
                        started = time.monotonic()
                        result = _run_validated(pipe, client)
                        elapsed = time.monotonic() - started
                finally:
                    client.close()
                self.assertIsNone(result)
                self.assertEqual([e for e in events if e.get("type") == "chunk"], [])
                self.assertEqual(len([e for e in events if e.get("type") == "error"]), 1)
                self.assertTrue(
                    any(e.get("type") == "done" and e.get("ok") is False for e in events)
                )
                self.assertLess(elapsed, 0.5 + 1.5)
        self.assertEqual(len(_watchdog_threads()), baseline)

    def test_deepseek_abort_on_reused_keepalive_connection(self):
        baseline = len(_watchdog_threads())
        calls = {"n": 0}

        class KeepAliveHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_POST(self):
                length = int(self.headers.get("content-length") or 0)
                if length:
                    self.rfile.read(length)
                calls["n"] += 1
                if calls["n"] == 1:
                    payload = (
                        _openai_text('{"summary":"first","takeaways":[]}')
                        + "data: [DONE]\n\n"
                    ).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(payload)))
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    self.wfile.write(payload)
                    self.wfile.flush()
                    return
                try:
                    _headers(self)
                    _chunk(self, _openai_text('{"summary":'))
                    time.sleep(5.0)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                self.close_connection = True

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), KeepAliveHandler)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}/v1"
        client = openai.OpenAI(api_key="x", base_url=base, max_retries=0)
        try:
            with mock.patch("server.app.ollama_configured", return_value=False), mock.patch.multiple(
                "server.app",
                OLLAMA_NOTES_DEEPSEEK_BUDGET_S=0.5,
            ):
                ok_res = _run_validated(_notes_pipe([]), client)
                self.assertIsNotNone(ok_res)
                self.assertEqual(json.loads(ok_res[0])["summary"], "first")

                events: list[dict] = []
                started = time.monotonic()
                stalled_res = _run_validated(_notes_pipe(events), client)
                elapsed = time.monotonic() - started
            self.assertIsNone(stalled_res)
            self.assertEqual([e for e in events if e.get("type") == "chunk"], [])
            self.assertEqual(len([e for e in events if e.get("type") == "error"]), 1)
            self.assertLess(elapsed, 0.5 + 1.5)
        finally:
            client.close()
            httpd.shutdown()
            httpd.server_close()
        self.assertEqual(len(_watchdog_threads()), baseline)

    # --- connection-pool keep-alive reuse branch (ollama_llm.py:216-241) -----

    @staticmethod
    def _pool_stream(sock):
        return SimpleNamespace(
            get_extra_info=lambda key, _sock=sock: _sock if key == "socket" else None
        )

    def _pool_connection(self, sock):
        return SimpleNamespace(
            _connection=SimpleNamespace(_network_stream=self._pool_stream(sock))
        )

    def test_sockets_from_pool_match_request_branch_uses_only_matching_request(self):
        """The ``match_request`` branch must be the only source of the socket.

        The sentinel socket lives only under ``_requests`` for the matching
        request, so the ``_connections`` loop cannot satisfy the assertion: if
        the ``if match_request is not None:`` block is deleted (or the call is
        short-circuited to the ``_connections`` loop) this test fails.
        """
        sentinel = object()
        other_sentinel = object()
        request = object()
        other_request = object()
        pool = SimpleNamespace(
            _requests=[SimpleNamespace(request=request, connection=self._pool_connection(sentinel))],
            _connections=[self._pool_connection(other_sentinel)],
        )

        self.assertEqual(ollama_llm._sockets_from_pool(pool, match_request=request), [sentinel])
        self.assertEqual(
            ollama_llm._sockets_from_pool(pool, match_request=other_request), []
        )

        without_match = ollama_llm._sockets_from_pool(pool)
        self.assertIn(other_sentinel, without_match)
        self.assertNotIn(sentinel, without_match)

    def test_trace_registers_socket_from_pool_match_request_branch(self):
        """``send_request_headers.started`` registers the pool-matched socket.

        Only the ``send_request_headers.started`` trace event is fired: the
        ``connection.connect_tcp.complete`` / ``connection.start_tls.complete``
        path would register sockets on its own and hide a missing pool loop.
        """
        sentinel = object()
        other_sentinel = object()
        request = object()
        other_request = object()
        pool = SimpleNamespace(
            _requests=[SimpleNamespace(request=request, connection=self._pool_connection(sentinel))],
            _connections=[self._pool_connection(other_sentinel)],
        )

        controller = ollama_llm.HttpAbortController(pool=pool, label="pool-match")
        controller.trace("http11.send_request_headers.started", {"request": request})
        self.assertEqual(controller._sockets, {sentinel})

        other = ollama_llm.HttpAbortController(pool=pool, label="pool-no-match")
        other.trace("http11.send_request_headers.started", {"request": other_request})
        self.assertEqual(other._sockets, set())

    def test_deepseek_pool_match_registers_socket_on_genuinely_reused_connection(self):
        """Request 2 must reuse request 1's TCP connection and hit the pool match.

        ``test_deepseek_abort_on_reused_keepalive_connection`` cannot prove this:
        its first response ends with the ``data: [DONE]`` sentinel, so the OpenAI
        SDK stops iterating before h11 reaches DONE and httpcore drops the
        connection instead of pooling it. The valid payloads below therefore omit
        ``[DONE]`` (the stream still ends at ``Content-Length``), which is what
        keeps the socket idle in the pool. The assertions are then: the server
        sees one client port for every POST, the spy on ``_sockets_from_pool``
        sees the ``match_request=`` branch return that very socket object, and
        the watchdog still aborts a stalled request on the reused socket.
        """
        baseline = len(_watchdog_threads())
        ports: list[int] = []
        calls = {"n": 0}

        class ReuseHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_POST(self):
                length = int(self.headers.get("content-length") or 0)
                if length:
                    self.rfile.read(length)
                calls["n"] += 1
                ports.append(self.client_address[1])
                if calls["n"] <= 2:
                    payload = _openai_text('{"summary":"reused","takeaways":[]}').encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(payload)))
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    self.wfile.write(payload)
                    self.wfile.flush()
                    return
                try:
                    _headers(self)
                    _chunk(self, _openai_text('{"summary":'))
                    time.sleep(2.0)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                self.close_connection = True

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), ReuseHandler)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}/v1"
        client = openai.OpenAI(api_key="x", base_url=base, max_retries=0)
        real_sockets_from_pool = ollama_llm._sockets_from_pool
        matched: list[list] = []

        def _spy(pool, *, match_request=None):
            found = real_sockets_from_pool(pool, match_request=match_request)
            if match_request is not None:
                matched.append(list(found))
            return found

        try:
            with mock.patch("server.app.ollama_configured", return_value=False):
                with mock.patch.object(ollama_llm, "_sockets_from_pool", _spy), mock.patch.multiple(
                    "server.app",
                    OLLAMA_NOTES_DEEPSEEK_BUDGET_S=1.5,
                ):
                    first = _run_validated(_notes_pipe([]), client)
                    first_sockets = [sock for group in matched for sock in group]
                    matched.clear()
                    second = _run_validated(_notes_pipe([]), client)
                    second_sockets = [sock for group in matched for sock in group]
                with mock.patch.object(ollama_llm, "_sockets_from_pool", _spy), mock.patch.multiple(
                    "server.app",
                    OLLAMA_NOTES_DEEPSEEK_BUDGET_S=0.5,
                ):
                    events: list[dict] = []
                    started = time.monotonic()
                    stalled = _run_validated(_notes_pipe(events), client)
                    elapsed = time.monotonic() - started
            self.assertIsNotNone(first)
            self.assertEqual(json.loads(first[0])["summary"], "reused")
            self.assertIsNotNone(second)
            self.assertEqual(json.loads(second[0])["summary"], "reused")

            # Reuse is a property of the socket, not of the notes ladder: the
            # server must have seen both successful POSTs on one client port.
            self.assertEqual(len(ports), 3)
            self.assertEqual(ports[1], ports[0])
            self.assertEqual(ports[2], ports[0])

            # The match_request branch ran for request 2 and returned the socket
            # of the connection request 1 already used.
            self.assertTrue(second_sockets, "pool match_request branch returned no socket")
            self.assertIn(first_sockets[0], second_sockets)

            self.assertIsNone(stalled)
            self.assertEqual([e for e in events if e.get("type") == "chunk"], [])
            self.assertEqual(len([e for e in events if e.get("type") == "error"]), 1)
            self.assertLess(elapsed, 0.5 + 1.5)
        finally:
            client.close()
            httpd.shutdown()
            httpd.server_close()
        self.assertEqual(len(_watchdog_threads()), baseline)


if __name__ == "__main__":
    unittest.main()

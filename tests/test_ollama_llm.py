"""Ollama Cloud primary text LLM (server/ollama_llm.py) and how the app routes to it.

All transport is mocked: no test here opens a socket.
"""

import inspect
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import httpx

from server import meter, ollama_llm

BASE_URL = "https://ollama.com/v1/chat/completions"
_NEEDLE = "gem" + "ini"  # no literal provider name in this file (guard test)


class _FakeResponse:
    def __init__(self, status_code=200, body=None, lines=None, json_raises=False, extensions=None):
        self.status_code = status_code
        self._body = body
        self._lines = list(lines or [])
        self._json_raises = json_raises
        self.request = (
            SimpleNamespace(extensions=extensions) if extensions is not None else mock.Mock()
        )
        self.text = json.dumps(body) if body is not None else ""
        self.closed = False

    def json(self):
        if self._json_raises:
            raise json.JSONDecodeError("bad", "", 0)
        return self._body

    def iter_lines(self):
        return iter(self._lines)

    def close(self):
        self.closed = True


class _FakeClient:
    def __init__(self, *, post=None, send=None):
        self._post = post
        self._send = send
        self.posts: list[dict] = []
        self.requests: list[dict] = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, *, headers=None, json=None):
        self.posts.append({"url": url, "headers": headers or {}, "json": json or {}})
        if self._post is None:
            raise AssertionError("unexpected post")
        return self._post(url, headers or {}, json or {})

    def build_request(self, method, url, *, headers=None, json=None):
        req = {"method": method, "url": url, "headers": headers or {}, "json": json or {}}
        self.requests.append(req)
        return req

    def send(self, request, *, stream=False):
        if self._send is None:
            raise AssertionError("unexpected send")
        return self._send(request)

    def close(self):
        self.closed = True


def _chunk_body(text, usage=None):
    body = {"choices": [{"delta": {"content": text, "reasoning_content": None}}]}
    if usage is not None:
        body["usage"] = usage
    return body


def _lines(*bodies, done=True):
    out = [f"data: {json.dumps(b)}" for b in bodies]
    if done:
        out.append("data: [DONE]")
    return out


BASE_KW = {
    "model": "ignored-by-ollama",
    "messages": [{"role": "user", "content": "hello"}],
    "max_tokens": 32,
    "temperature": 0.0,
    "stream": False,
}


class PayloadTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(
            "os.environ",
            {
                "OLLAMA_API_KEY": "unit-test-ollama-key",
                "OLLAMA_MODEL": "deepseek-v4.1-flash",
            },
            clear=False,
        )
        self.env.start()
        os.environ.pop("OLLAMA_BASE_URL", None)

    def tearDown(self):
        self.env.stop()

    def test_payload_turns_thinking_off_and_drops_provider_specific_keys(self):
        body = {"choices": [{"message": {"content": "hi"}}]}
        client = _FakeClient(post=lambda *a: _FakeResponse(200, body))
        kwargs = {
            **BASE_KW,
            "extra_body": {"thinking": {"type": "disabled"}},
            "reasoning_effort": "high",
            "ollama_web_tools": True,
        }
        with mock.patch("server.ollama_llm.httpx.Client", return_value=client), mock.patch(
            "server.ollama_llm._ollama_post", wraps=ollama_llm._ollama_post
        ):
            out = ollama_llm.chat_completions_with_ollama_fallback(
                kwargs=kwargs, ollama_timeout=6.0, fallback=lambda: "FALLBACK"
            )
        self.assertEqual(ollama_llm._completion_text(out), "hi")
        sent = client.posts[0]["json"]
        self.assertEqual(sent["reasoning_effort"], "none")
        self.assertEqual(sent["model"], "deepseek-v4.1-flash")
        for key in ("extra_body", "ollama_web_tools", "thinking"):
            self.assertNotIn(key, sent)
        self.assertEqual(client.posts[0]["url"], BASE_URL)
        self.assertEqual(
            client.posts[0]["headers"]["Authorization"], "Bearer unit-test-ollama-key"
        )

    def test_api_key_never_appears_in_logs(self):
        body = {"choices": [{"message": {"content": "hi"}}]}
        client = _FakeClient(post=lambda *a: _FakeResponse(200, body))
        with mock.patch("server.ollama_llm.httpx.Client", return_value=client), self.assertLogs(
            "nod.ollama", level="INFO"
        ) as captured:
            ollama_llm.chat_completions_with_ollama_fallback(
                kwargs=dict(BASE_KW), ollama_timeout=6.0, fallback=lambda: "FALLBACK"
            )
        output = "\n".join(captured.output)
        self.assertNotIn("unit-test-ollama-key", output)
        self.assertIn("ollama ok stream=0", output)

    def test_base_url_override_changes_the_chat_url(self):
        body = {"choices": [{"message": {"content": "hi"}}]}
        client = _FakeClient(post=lambda *a: _FakeResponse(200, body))
        with mock.patch.dict("os.environ", {"OLLAMA_BASE_URL": "https://ollama.example/v1"}), mock.patch(
            "server.ollama_llm.httpx.Client", return_value=client
        ):
            ollama_llm.chat_completions_with_ollama_fallback(
                kwargs=dict(BASE_KW), ollama_timeout=6.0, fallback=lambda: "FALLBACK"
            )
        self.assertEqual(client.posts[0]["url"], "https://ollama.example/v1/chat/completions")

    def test_default_base_url_is_ollama_cloud(self):
        self.assertEqual(ollama_llm.ollama_chat_url(), BASE_URL)


class NoKeyTests(unittest.TestCase):
    def test_no_key_stream_and_non_stream_call_fallback_without_http(self):
        for stream in (False, True):
            with mock.patch.dict("os.environ", {"OLLAMA_API_KEY": ""}), mock.patch(
                "server.ollama_llm.httpx.Client"
            ) as Client:
                fallback = mock.Mock(return_value="FALLBACK")
                out = ollama_llm.chat_completions_with_ollama_fallback(
                    kwargs={**BASE_KW, "stream": stream},
                    ollama_timeout=6.0,
                    fallback=fallback,
                )
            self.assertEqual(out, "FALLBACK")
            fallback.assert_called_once()
            Client.assert_not_called()


class NonStreamFailureTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(
            "os.environ",
            {"OLLAMA_API_KEY": "unit-test-ollama-key", "OLLAMA_MODEL": "deepseek-v4.1-flash"},
            clear=False,
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def _run(self, client):
        fallback = mock.Mock(return_value="FALLBACK")
        with mock.patch("server.ollama_llm.httpx.Client", return_value=client):
            out = ollama_llm.chat_completions_with_ollama_fallback(
                kwargs=dict(BASE_KW), ollama_timeout=6.0, fallback=fallback
            )
        return out, fallback

    def test_failures_fall_back_exactly_once(self):
        cases = {
            "429": lambda: (_ for _ in ()).throw(
                httpx.HTTPStatusError("rate limited", request=mock.Mock(), response=mock.Mock())
            ),
            "500": lambda: (_ for _ in ()).throw(
                httpx.HTTPStatusError("server error", request=mock.Mock(), response=mock.Mock())
            ),
            "timeout": lambda: (_ for _ in ()).throw(httpx.TimeoutException("timed out")),
        }
        for name, post in cases.items():
            with self.subTest(name):
                out, fallback = self._run(_FakeClient(post=lambda *a, _p=post: _p()))
                self.assertEqual(out, "FALLBACK")
                fallback.assert_called_once()

        invalid_json = _FakeClient(
            post=lambda *a: _FakeResponse(200, {"choices": []}, json_raises=True)
        )
        out, fallback = self._run(invalid_json)
        self.assertEqual(out, "FALLBACK")
        fallback.assert_called_once()

        for name, body in {
            "empty_choices": {"choices": []},
            "empty_content": {"choices": [{"message": {"content": ""}}]},
        }.items():
            with self.subTest(name):
                out, fallback = self._run(_FakeClient(post=lambda *a, _b=body: _FakeResponse(200, _b)))
                self.assertEqual(out, "FALLBACK")
                fallback.assert_called_once()

    def test_non_stream_success_parses_usage(self):
        body = {
            "choices": [{"message": {"content": "answer"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4},
        }
        client = _FakeClient(post=lambda *a: _FakeResponse(200, body))
        out, fallback = self._run(client)
        self.assertEqual(ollama_llm._completion_text(out), "answer")
        self.assertEqual(out.usage.prompt_tokens, 3)
        self.assertEqual(out.usage.completion_tokens, 4)
        fallback.assert_not_called()


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(
            "os.environ",
            {"OLLAMA_API_KEY": "unit-test-ollama-key", "OLLAMA_MODEL": "deepseek-v4.1-flash"},
            clear=False,
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def _stream(self, response, fallback=None):
        client = _FakeClient(send=lambda request: response)
        fallback = fallback or mock.Mock(return_value=iter(["fallback"]))
        patcher = mock.patch("server.ollama_llm.httpx.Client", return_value=client)
        patcher.start()
        self.addCleanup(patcher.stop)
        stream = ollama_llm.chat_completions_with_ollama_fallback(
            kwargs={**BASE_KW, "stream": True}, ollama_timeout=6.0, fallback=fallback
        )
        return stream, fallback, client

    def test_happy_path_yields_content_and_usage(self):
        usage = {"prompt_tokens": 5, "completion_tokens": 6}
        response = _FakeResponse(
            200,
            lines=_lines(_chunk_body("Hel"), _chunk_body("lo", usage=usage)),
        )
        stream, fallback, client = self._stream(response)
        with self.assertLogs("nod.ollama", level="INFO") as captured:
            pieces = []
            for chunk in stream:
                pieces.append(chunk.choices[0].delta.content)
        self.assertEqual(pieces, ["Hel", "lo"])
        self.assertEqual(stream._fallback_stream, None)
        fallback.assert_not_called()
        output = "\n".join(captured.output)
        self.assertIn("ttft_ms=", output)
        self.assertIn("ollama ok stream=1", output)
        self.assertIn("ollama done stream=1", output)
        self.assertNotIn("unit-test-ollama-key", output)
        self.assertIn("stream", client.requests[0]["json"])

    def test_fallback_content_is_not_logged_as_ollama_ttft(self):
        from types import SimpleNamespace

        fb_chunk = SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="hi", reasoning_content=None))],
            usage=None,
        )
        stream, fallback, _client = self._stream(_FakeResponse(429, {"error": "rate"}))
        fallback.return_value = iter([fb_chunk])
        with self.assertLogs("nod.ollama", level="INFO") as captured:
            self.assertEqual(list(stream), [fb_chunk])
        output = "\n".join(captured.output)
        self.assertIn("ollama stream fallback", output)
        self.assertNotIn("ollama ok", output)
        self.assertNotIn("ollama done", output)

    def test_http_429_at_open_falls_back(self):
        stream, fallback, _client = self._stream(_FakeResponse(429, {"error": "rate"}))
        self.assertEqual(list(stream), ["fallback"])
        fallback.assert_called_once()

    def test_malformed_sse_before_first_token_falls_back(self):
        stream, fallback, _client = self._stream(_FakeResponse(200, lines=["data: not-json"]))
        self.assertEqual(list(stream), ["fallback"])
        fallback.assert_called_once()

    def test_empty_stream_falls_back(self):
        stream, fallback, _client = self._stream(_FakeResponse(200, lines=[]))
        self.assertEqual(list(stream), ["fallback"])
        fallback.assert_called_once()

    def test_error_after_first_content_token_propagates_without_fallback(self):
        def lines():
            yield "data: " + json.dumps(_chunk_body("first"))
            raise httpx.ReadError("connection dropped")

        response = _FakeResponse(200)
        response.iter_lines = lines
        stream, fallback, _client = self._stream(response)
        got = next(stream)
        self.assertEqual(got.choices[0].delta.content, "first")
        with self.assertRaises(httpx.ReadError):
            next(stream)
        fallback.assert_not_called()

    def test_stream_ending_without_done_or_finish_reason_is_truncated(self):
        response = _FakeResponse(
            200, lines=_lines(_chunk_body("partial"), done=False)
        )
        stream, fallback, _client = self._stream(response)
        self.assertEqual(next(stream).choices[0].delta.content, "partial")
        with self.assertLogs("nod.ollama", level="WARNING") as captured:
            with self.assertRaisesRegex(ValueError, "ollama stream truncated"):
                next(stream)
        self.assertIn("ollama stream ended without [DONE]", "\n".join(captured.output))
        fallback.assert_not_called()

    def test_stream_with_finish_reason_is_complete_without_done_marker(self):
        body = {
            "choices": [
                {
                    "delta": {"content": "done"},
                    "finish_reason": "stop",
                }
            ]
        }
        response = _FakeResponse(200, lines=[f"data: {json.dumps(body)}"])
        stream, fallback, _client = self._stream(response)
        self.assertEqual(
            [c.choices[0].delta.content for c in stream], ["done"]
        )
        fallback.assert_not_called()

    def test_translate_first_token_budget_is_five_seconds(self):
        self.assertEqual(ollama_llm.OLLAMA_STREAM_TRANSLATE_READ_S, 5.0)

    def test_inter_chunk_read_budget_is_fifteen_seconds(self):
        self.assertEqual(ollama_llm.OLLAMA_STREAM_INTER_CHUNK_READ_S, 15.0)

    def test_fallback_none_reraises_instead_of_starting_second_provider(self):
        response = _FakeResponse(429, {"error": "rate"})
        client = _FakeClient(send=lambda request: response)
        with mock.patch("server.ollama_llm.httpx.Client", return_value=client):
            stream = ollama_llm.chat_completions_with_ollama_fallback(
                kwargs={**BASE_KW, "stream": True},
                ollama_timeout=6.0,
                fallback=None,
            )
            with self.assertRaises(httpx.HTTPStatusError):
                next(stream)


class AppRoutingTests(unittest.TestCase):
    def _pipeline(self, events):
        from server.app import Pipeline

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
        pipe.client = mock.Mock()
        pipe.client.chat.completions.create.return_value = iter(
            [
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content="Answer.", reasoning_content=None)
                        )
                    ],
                    usage=None,
                )
            ]
        )
        return pipe

    def _chunks(self, parts):
        class _Delta:
            def __init__(self, text):
                self.content = text
                self.reasoning_content = None

        class _Choice:
            def __init__(self, text):
                self.delta = _Delta(text)

        class _Chunk:
            def __init__(self, text):
                self.choices = [_Choice(text)]

        return [_Chunk(p) for p in parts]

    def test_translate_uses_translate_timeout_and_no_web_tools(self):
        events = []
        pipe = self._pipeline(events)
        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback",
            return_value=self._chunks(["hola"]),
        ) as ollama:
            pipe.process_text("Translate to Spanish.\nTranslate only this line:\nHello", "translate")
        self.assertNotIn("ollama_web_tools", ollama.call_args.kwargs["kwargs"])
        self.assertEqual(
            ollama.call_args.kwargs["ollama_timeout"],
            ollama_llm.OLLAMA_STREAM_TRANSLATE_READ_S,
        )

    def test_ask_enables_web_tools(self):
        events = []
        pipe = self._pipeline(events)
        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback",
            return_value=self._chunks(["answer"]),
        ) as ollama:
            pipe.process_text("What happened today?", "ask")
        self.assertTrue(ollama.call_args.kwargs["kwargs"]["ollama_web_tools"])
        self.assertEqual(
            ollama.call_args.kwargs["ollama_timeout"],
            ollama_llm.OLLAMA_STREAM_DEFAULT_READ_S,
        )

    def test_ask_respects_explicit_web_search_false(self):
        events = []
        pipe = self._pipeline(events)
        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback",
            return_value=self._chunks(["fast answer"]),
        ) as ollama:
            pipe.process_text("Explain eventual consistency", "ask", web_search=False)
        self.assertNotIn("ollama_web_tools", ollama.call_args.kwargs["kwargs"])

    def test_listen_ask_defaults_offline_and_allows_opt_in_web_search(self):
        events = []
        pipe = self._pipeline(events)
        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback",
            return_value=self._chunks(["fast"]),
        ) as ollama:
            pipe.process_text("Explain the last point", "listen_ask")
        self.assertNotIn("ollama_web_tools", ollama.call_args.kwargs["kwargs"])

        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback",
            return_value=self._chunks(["live"]),
        ) as ollama:
            pipe.process_text("Latest Fed rate?", "listen_ask", web_search=True)
        self.assertTrue(ollama.call_args.kwargs["kwargs"]["ollama_web_tools"])

    def test_translate_never_enables_web_tools_even_when_requested(self):
        events = []
        pipe = self._pipeline(events)
        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback",
            return_value=self._chunks(["hola"]),
        ) as ollama:
            pipe.process_text("Translate to Spanish.\nHello", "translate", web_search=True)
        self.assertNotIn("ollama_web_tools", ollama.call_args.kwargs["kwargs"])

    def test_image_question_skips_ollama_and_uses_session_client(self):
        events = []
        pipe = self._pipeline(events)
        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback"
        ) as ollama:
            pipe.process_text(
                "What is in this picture?",
                "ask",
                images=[{"mime": "image/png", "data": "YWJj"}],
            )
        ollama.assert_not_called()
        pipe.client.chat.completions.create.assert_called_once()


class MeteringTests(unittest.TestCase):
    def test_consume_llm_has_no_search_queries_parameter(self):
        self.assertNotIn("search_queries", inspect.signature(meter.consume_llm).parameters)

    def test_cost_llm_uses_only_token_rates(self):
        with mock.patch.object(meter, "LLM_USD_PER_1K_IN", 0.00014), mock.patch.object(
            meter, "LLM_USD_PER_1K_OUT", 0.00028
        ):
            self.assertAlmostEqual(meter._cost_llm(1000, 1000), 0.00042)


class NoRetiredProviderLeftTests(unittest.TestCase):
    """Guard: the retired provider must be gone from code, tests and env sample."""

    def test_no_tracked_source_mentions_the_retired_provider(self):
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        targets = [root / ".env.example"]
        for folder in ("server", "tests"):
            targets.extend(
                p
                for p in (root / folder).rglob("*")
                if p.is_file()
                and p.suffix in (".py", ".sh", ".md")
                and "__pycache__" not in p.parts
                and p != Path(__file__).resolve()
            )
        hits = []
        for path in targets:
            text = path.read_text(encoding="utf-8", errors="replace").lower()
            if _NEEDLE in text:
                hits.append(str(path.relative_to(root)))
        self.assertEqual(hits, [], f"retired provider still mentioned in: {hits}")


if __name__ == "__main__":
    unittest.main()

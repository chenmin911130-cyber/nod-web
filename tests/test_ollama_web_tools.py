"""Ollama cloud web_search / web_fetch tool loop (server-side)."""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

import httpx

from server import ollama_llm


def _chunk(text=None, usage=None):
    choices = []
    if text is not None:
        choices = [
            SimpleNamespace(
                delta=SimpleNamespace(content=text, reasoning_content=None)
            )
        ]
    usage_obj = None
    if usage is not None:
        usage_obj = SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1])
    return SimpleNamespace(choices=choices, usage=usage_obj)


class _FakeResponse:
    def __init__(self, status_code: int, body: dict):
        self.status_code = status_code
        self.text = json.dumps(body)
        self.request = mock.Mock()

    def json(self):
        return json.loads(self.text)


class _FakeClient:
    def __init__(self, posts: list[tuple[str, dict, _FakeResponse]]):
        self._posts = list(posts)
        self.calls: list[tuple[str, dict]] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url: str, *, headers=None, json=None):
        self.calls.append((url, json or {}))
        if not self._posts:
            raise AssertionError(f"unexpected post {url}")
        expected_url, expected_json, response = self._posts.pop(0)
        if expected_url:
            assert url == expected_url, (url, expected_url)
        if expected_json:
            for key, val in expected_json.items():
                assert (json or {}).get(key) == val
        return response


class OllamaWebToolsTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(
            "os.environ",
            {"OLLAMA_API_KEY": "unit-test-key", "OLLAMA_MODEL": "deepseek-v4.1-flash"},
            clear=False,
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_execute_web_search_failure_returns_error_json_not_raise(self):
        with mock.patch("server.ollama_llm.httpx.Client") as Client:
            client = _FakeClient(
                [
                    (
                        ollama_llm.OLLAMA_WEB_SEARCH_URL,
                        {"query": "news"},
                        _FakeResponse(503, {"error": "busy"}),
                    )
                ]
            )
            Client.return_value = client
            out = ollama_llm._execute_web_tool("web_search", json.dumps({"query": "news"}))
        data = json.loads(out)
        self.assertEqual(data.get("error"), "http_503")

    def test_tool_loop_runs_search_then_returns_answer(self):
        chat_tool = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "web_search",
                                    "arguments": json.dumps({"query": "recent news"}),
                                },
                            }
                        ],
                    }
                }
            ]
        }
        chat_final = {
            "choices": [{"message": {"role": "assistant", "content": "Here is the news."}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 2},
        }

        def fake_post(payload, _timeout):
            if payload.get("tools"):
                return chat_tool
            return chat_final

        with mock.patch("server.ollama_llm._ollama_post") as post, mock.patch(
            "server.ollama_llm._execute_web_tool", return_value='{"results":[]}'
        ) as run_tool:
            post.side_effect = lambda payload, timeout: _FakeResponse(200, fake_post(payload, timeout))
            parsed = ollama_llm._ollama_chat_with_web_tools(
                {"messages": [{"role": "user", "content": "What happened today?"}]},
                ollama_timeout=5.0,
            )
        self.assertEqual(ollama_llm._completion_text(parsed), "Here is the news.")
        run_tool.assert_called_once()

    def test_tool_result_truncation(self):
        long_text = "x" * (ollama_llm.OLLAMA_WEB_TOOL_RESULT_MAX_CHARS + 50)
        with mock.patch(
            "server.ollama_llm._ollama_web_api_post", return_value={"content": long_text}
        ):
            out = ollama_llm._execute_web_tool("web_search", json.dumps({"query": "news"}))
        self.assertLessEqual(len(out), ollama_llm.OLLAMA_WEB_TOOL_RESULT_MAX_CHARS + 20)
        self.assertTrue(out.endswith("…[truncated]"))

    def test_web_fetch_is_not_offered(self):
        out = ollama_llm._execute_web_tool("web_fetch", json.dumps({"url": "https://example.com"}))
        data = json.loads(out)
        self.assertEqual(data.get("error"), "tool_not_available")

    def test_completion_message_text_never_uses_reasoning(self):
        msg = SimpleNamespace(
            content="", reasoning_content='{"verdict":"ready"}', reasoning="thinking"
        )
        self.assertEqual(ollama_llm.completion_message_text(msg), "")
        self.assertEqual(
            ollama_llm.completion_message_text(
                SimpleNamespace(content="  answer  ", reasoning_content="secret")
            ),
            "answer",
        )

    def test_web_search_defaults_to_three_results(self):
        with mock.patch("server.ollama_llm._ollama_web_api_post", return_value={"results": []}) as post:
            ollama_llm._execute_web_tool("web_search", json.dumps({"query": "news"}))
        post.assert_called_once()
        self.assertEqual(post.call_args[0][1].get("max_results"), 3)

    def test_chat_fallback_kwargs_omit_ollama_web_tools(self):
        """Think-off chat enables tools on the Ollama path only; DeepSeek fallback stays unchanged."""
        events: list[dict] = []
        from server.app import Pipeline

        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {"provider": "deepseek", "model": "deepseek-flash", "max_tokens": 80}}
        pipe.emit = events.append
        pipe._provider = "deepseek"
        pipe._model = "deepseek-flash"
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
        pipe._keys = {"DEEPSEEK_API_KEY": "unit-test-key"}
        pipe._think_llm = (pipe.client, "deepseek-v4-flash")
        pipe._qa_history = []
        pipe._last_answer = ""
        pipe._cancel = __import__("threading").Event()
        pipe._gen_seq = 0
        pipe.user_id = None
        pipe.usage_session_id = "sess-test"
        pipe._heard_lang = None
        pipe.think_client = None

        captured: dict = {}

        def fake_ollama(**kw):
            captured.update(kw)
            kw["fallback"]()
            return pipe.client.chat.completions.create.return_value

        with mock.patch("server.app.chat_completions_with_ollama_fallback", side_effect=fake_ollama):
            pipe.process_text("What major news broke this week?", "ask", think=False)

        self.assertTrue(captured.get("kwargs", {}).get("ollama_web_tools"))
        captured.clear()
        with mock.patch("server.app.chat_completions_with_ollama_fallback", side_effect=fake_ollama):
            pipe.process_text("Translate this line", "translate", think=False)
        self.assertFalse(captured.get("kwargs", {}).get("ollama_web_tools"))
        # Fallback path uses the original kwargs without the Ollama-only flag.
        self.assertIsNotNone(pipe.client.chat.completions.create.call_args)
        self.assertNotIn("ollama_web_tools", pipe.client.chat.completions.create.call_args.kwargs)

    def _web_stream(self, inner, *, tool_usage=None, fallback_chunks=None):
        fallback = mock.Mock(return_value=iter(fallback_chunks or []))
        client = mock.Mock()
        res = mock.Mock()
        with mock.patch(
            "server.ollama_llm._ollama_web_tool_phase",
            return_value=([], None, tool_usage),
        ), mock.patch(
            "server.ollama_llm._ollama_open_sse_stream",
            return_value=(client, res, iter(inner)),
        ):
            stream = ollama_llm._OllamaWebToolsStream({}, 5.0, fallback)
            stream._start()
            return stream, fallback

    def test_web_tool_stream_falls_back_when_final_stream_empty(self):
        stream, fallback = self._web_stream(
            [], fallback_chunks=[_chunk("from fallback")]
        )
        out = list(stream)
        self.assertEqual([c.choices[0].delta.content for c in out], ["from fallback"])
        fallback.assert_called_once()

    def test_web_tool_stream_falls_back_on_read_timeout_before_first_token(self):
        def inner():
            raise httpx.ReadTimeout("slow")
            yield

        stream, fallback = self._web_stream(inner(), fallback_chunks=[_chunk("fallback")])
        out = list(stream)
        self.assertEqual([c.choices[0].delta.content for c in out], ["fallback"])
        fallback.assert_called_once()

    def test_web_tool_stream_error_after_first_token_propagates_without_fallback(self):
        def inner():
            yield _chunk("first")
            raise httpx.ReadError("dropped")

        stream, fallback = self._web_stream(inner(), fallback_chunks=[_chunk("fallback")])
        self.assertEqual(next(stream).choices[0].delta.content, "first")
        with self.assertRaises(httpx.ReadError):
            next(stream)
        fallback.assert_not_called()

    def test_web_tool_stream_fallback_is_called_at_most_once(self):
        def fallback_inner():
            raise ValueError("fallback failed")
            yield

        stream, fallback = self._web_stream([])
        fallback.return_value = iter(fallback_inner())
        with self.assertRaises(ValueError):
            list(stream)
        fallback.assert_called_once()

    def test_tool_round_usage_is_added_to_final_usage_chunk(self):
        stream, _fallback = self._web_stream(
            [_chunk("answer"), _chunk(usage=(5, 6))], tool_usage=(2, 3)
        )
        out = list(stream)
        usage = out[-1].usage
        self.assertEqual((usage.prompt_tokens, usage.completion_tokens), (7, 9))
        self.assertEqual(len(out), 2)

    def test_tool_round_usage_gets_a_synthetic_chunk_when_final_has_none(self):
        stream, _fallback = self._web_stream([_chunk("answer")], tool_usage=(2, 3))
        out = list(stream)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[-1].choices, [])
        usage = out[-1].usage
        self.assertEqual((usage.prompt_tokens, usage.completion_tokens), (2, 3))

    def test_no_tool_round_leaves_final_usage_unchanged(self):
        stream, _fallback = self._web_stream([_chunk(usage=(5, 6))], tool_usage=None)
        out = list(stream)
        self.assertEqual(len(out), 1)
        usage = out[0].usage
        self.assertEqual((usage.prompt_tokens, usage.completion_tokens), (5, 6))

    def test_forced_web_search_executes_live_search_even_when_model_skips_tool_call(self):
        no_tool_reply = {
            "choices": [{"message": {"role": "assistant", "content": "I cannot check live weather."}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 6},
        }
        payload = {
            "messages": [
                {"role": "system", "content": "You are a helpful assistant."},
                {
                    "role": "user",
                    "content": "Recent meeting transcript:\nHello\n\nQuestion: Auckland weather today",
                },
            ]
        }
        with mock.patch("server.ollama_llm._ollama_chat_once", return_value=no_tool_reply) as chat_once, \
             mock.patch("server.ollama_llm._execute_web_tool", return_value='{"results":[{"title":"MetService","url":"https://metservice.com","content":"Auckland 21C sunny"}]}') as exec_tool, \
             mock.patch("server.ollama_llm._today_utc_str", return_value="2026-12-09"):
            messages, early, usage = ollama_llm._ollama_web_tool_phase(payload, 5.0, force=True)

        self.assertIsNone(early)
        self.assertEqual(usage, (10, 6))
        chat_once.assert_called_once()
        # System prompt includes today's UTC date and forced hint
        sys_prompt = chat_once.call_args.args[0]["messages"][0]["content"]
        self.assertIn("2026-12-09", sys_prompt)
        self.assertIn("MUST call web_search", sys_prompt)
        # Guaranteed server-side fallback web_search executed with extracted clean query + date
        exec_tool.assert_called_once()
        tool_name, raw_args = exec_tool.call_args.args
        self.assertEqual(tool_name, "web_search")
        parsed_args = json.loads(raw_args)
        self.assertIn("Auckland weather today", parsed_args["query"])
        self.assertIn("2026-12-09", parsed_args["query"])
        self.assertEqual(parsed_args["max_results"], 5)
        self.assertTrue(any("MetService" in str(m.get("content", "")) for m in messages))

    def test_listen_ask_with_web_search_true_removes_refusal_rule_and_sets_force_flag(self):
        events: list[dict] = []
        from server.app import Pipeline

        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {"provider": "deepseek", "model": "deepseek-flash", "max_tokens": 80}}
        pipe.emit = events.append
        pipe._provider = "deepseek"
        pipe._model = "deepseek-flash"
        pipe.client = mock.Mock()
        pipe._keys = {"DEEPSEEK_API_KEY": "unit-test-key"}
        pipe._think_llm = (pipe.client, "deepseek-v4-flash")
        pipe._qa_history = []
        pipe._last_answer = ""
        pipe._cancel = __import__("threading").Event()
        pipe._gen_seq = 0
        pipe.user_id = None
        pipe.usage_session_id = "sess-test"
        pipe._heard_lang = None
        pipe.think_client = None

        captured: dict = {}

        def fake_ollama(**kw):
            captured.update(kw)
            return iter([_chunk("Sunny 21C (metservice.com)")])

        with mock.patch("server.app.chat_completions_with_ollama_fallback", side_effect=fake_ollama):
            pipe.process_text(
                "Recent meeting transcript:\nHi\n\nQuestion: Auckland weather today",
                "listen_ask",
                web_search=True,
            )

        kw = captured["kwargs"]
        self.assertTrue(kw.get("ollama_web_tools"))
        self.assertTrue(kw.get("ollama_web_tools_force"))
        sys_msg = kw["messages"][0]["content"]
        self.assertNotIn("say you cannot check live sources", sys_msg)
        self.assertIn("Live web search is enabled", sys_msg)

    def test_native_ios_no_server_history_fails_closed_to_ollama_only(self):
        events: list[dict] = []
        from server.app import Pipeline

        pipe = Pipeline.__new__(Pipeline)
        pipe.cfg = {"llm": {"provider": "deepseek", "model": "deepseek-flash", "max_tokens": 80}}
        pipe.emit = events.append
        pipe._provider = "deepseek"
        pipe._model = "deepseek-flash"
        pipe.client = mock.Mock()
        pipe._keys = {"DEEPSEEK_API_KEY": "unit-test-key"}
        pipe._think_llm = (pipe.client, "deepseek-v4-flash")
        pipe._qa_history = []
        pipe._last_answer = ""
        pipe._cancel = __import__("threading").Event()
        pipe._gen_seq = 0
        pipe.user_id = None
        pipe.usage_session_id = "sess-ios"
        pipe._heard_lang = None
        pipe.think_client = None
        pipe._no_server_history = True

        captured: dict = {}

        def fake_ollama(**kw):
            captured.update(kw)
            return iter([_chunk("Ollama only answer")])

        with mock.patch("server.app.chat_completions_with_ollama_fallback", side_effect=fake_ollama):
            pipe.process_text("Explain last point", "listen_ask", web_search=False)

        self.assertIsNone(captured.get("fallback"))
        pipe.client.chat.completions.create.assert_not_called()


if __name__ == "__main__":
    unittest.main()

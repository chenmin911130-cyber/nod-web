"""LATENCY-141: one pooled ``httpx.Client`` for Ollama, with per-request abort safety.

All transport is mocked with ``httpx.MockTransport``: no test here opens a socket.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import unittest
from unittest import mock

import httpx

from server import ollama_llm

BASE_KW = {
    "model": "ignored-by-ollama",
    "messages": [{"role": "user", "content": "hello"}],
    "stream": True,
}


def _sse(*pieces: str) -> bytes:
    lines = [
        f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n\n"
        for piece in pieces
    ]
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(handler),
        limits=httpx.Limits(
            max_connections=32, max_keepalive_connections=16, keepalive_expiry=30.0
        ),
    )


class _ByteStream(httpx.SyncByteStream):
    def __init__(self, chunks):
        self._chunks = chunks

    def __iter__(self):
        yield from self._chunks


class OllamaPoolTests(unittest.TestCase):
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
        self.addCleanup(self.env.stop)
        ollama_llm._reset_shared_ollama_client_for_tests()
        self.addCleanup(ollama_llm._reset_shared_ollama_client_for_tests)

    def _stream(self, prompt: str):
        return ollama_llm.chat_completions_with_ollama_fallback(
            kwargs={
                **BASE_KW,
                "messages": [{"role": "user", "content": prompt}],
            },
            ollama_timeout=6.0,
            fallback=None,
        )

    def _inject(self, client: httpx.Client):
        patcher = mock.patch.object(ollama_llm, "_SHARED_OLLAMA_CLIENT", client)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sequential_streams_reuse_one_shared_client(self):
        requests: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, content=_sse("ok"))

        client = _mock_client(handler)
        self._inject(client)

        first = list(self._stream("first"))
        self.assertEqual(first[0].choices[0].delta.content, "ok")
        self.assertIs(ollama_llm._shared_ollama_client(), client)
        self.assertFalse(client.is_closed)

        second = list(self._stream("second"))
        self.assertEqual(second[0].choices[0].delta.content, "ok")
        self.assertIs(ollama_llm._shared_ollama_client(), client)
        self.assertFalse(client.is_closed)
        self.assertEqual(len(requests), 2)

    def test_abort_of_one_stream_does_not_touch_a_concurrent_stream(self):
        b_first = threading.Event()
        release_a = threading.Event()

        def gen_a():
            yield _sse("A1")[:-len(b"data: [DONE]\n\n")]
            release_a.wait(5.0)
            yield b"data: [DONE]\n\n"

        def gen_b():
            yield "data: ".encode() + json.dumps(
                {"choices": [{"delta": {"content": "B1"}}]}
            ).encode() + b"\n\n"
            b_first.set()
            for _ in range(5):
                time.sleep(0.02)
                yield "data: ".encode() + json.dumps(
                    {"choices": [{"delta": {"content": "B2"}}]}
                ).encode() + b"\n\n"
            yield b"data: [DONE]\n\n"

        def handler(request: httpx.Request) -> httpx.Response:
            prompt = json.loads(request.content)["messages"][-1]["content"]
            chunks = gen_a() if prompt == "A" else gen_b()
            return httpx.Response(200, stream=_ByteStream(chunks))

        client = _mock_client(handler)
        self._inject(client)

        stream_a = self._stream("A")
        self.assertEqual(next(stream_a).choices[0].delta.content, "A1")
        controller = stream_a._abort_controller
        self.assertIsNotNone(controller)
        self.assertIsNone(controller._fallback_client)

        result: dict = {}

        def run_b():
            try:
                result["pieces"] = [
                    chunk.choices[0].delta.content for chunk in self._stream("B")
                ]
            except BaseException as exc:  # noqa: BLE001 - asserted below
                result["error"] = exc

        thread = threading.Thread(target=run_b, daemon=True)
        thread.start()
        self.assertTrue(b_first.wait(5.0))

        controller.abort()
        release_a.set()
        thread.join(5.0)
        self.assertFalse(thread.is_alive())

        self.assertNotIn("error", result)
        self.assertEqual(result["pieces"][0], "B1")
        self.assertIn("B2", result["pieces"])
        self.assertFalse(client.is_closed)
        self.assertIs(ollama_llm._shared_ollama_client(), client)

        stream_a.close()

    def test_connect_ms_is_logged_as_int_without_prompt_text(self):
        secret = "SECRET_PROMPT_TEXT_NS46"

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=_sse("hi"))

        client = _mock_client(handler)
        self._inject(client)

        with self.assertLogs("nod.ollama", level="INFO") as captured:
            pieces = [chunk.choices[0].delta.content for chunk in self._stream(secret)]

        self.assertEqual(pieces, ["hi"])
        output = "\n".join(captured.output)
        match = re.search(r"ollama_connect_ms=(-?\d+)", output)
        self.assertIsNotNone(match, output)
        self.assertGreaterEqual(int(match.group(1)), 0)
        self.assertNotIn(secret, output)
        self.assertNotIn("unit-test-ollama-key", output)


if __name__ == "__main__":
    unittest.main()

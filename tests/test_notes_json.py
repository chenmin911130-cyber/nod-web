"""Notes JSON repair/normalization and the validated notes pipeline."""

from __future__ import annotations

import json
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import httpx

from server.app import Pipeline
from server.notes_json import NOTES_LIST_KEYS, normalize_notes, repair_json_text

TRAILING_COMMA_SAMPLE = (
    '{"summary":"s","takeaways":["a"],"keyPoints":[],"decisions":[],"actionItems":[],'
    '"importantDetails":[],"followUps":[],"revisionNotes":[],'
    '"speakers":[{"label":"老师","name":"","evidence":"",},'
    '{"label":"学生","name":"","evidence":""}]}'
)


def _chunk(text: str | None = None, usage: tuple[int, int] | None = None):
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


class NotesJsonRepairTests(unittest.TestCase):
    def test_exact_trailing_comma_sample_is_repaired_and_empty_speakers_dropped(self):
        out = normalize_notes(TRAILING_COMMA_SAMPLE)
        self.assertIsNotNone(out)
        data = json.loads(out)
        self.assertEqual(data["summary"], "s")
        self.assertEqual(data["takeaways"], ["a"])
        for key in NOTES_LIST_KEYS:
            if key != "takeaways":
                self.assertEqual(data[key], [])
        self.assertEqual(data["speakers"], [])
        self.assertEqual(data["actionItems"], [])

    def test_stray_empty_string_element_is_removed(self):
        raw = (
            '{"summary":"s","speakers":['
            '{"label":"老师","name":"老师","evidence":"",""},'
            '{"label":"学生","name":"Amy","evidence":""}]}'
        )
        out = normalize_notes(raw)
        data = json.loads(out)
        self.assertEqual(
            data["speakers"],
            [
                {"label": "老师", "name": "老师", "evidence": ""},
                {"label": "学生", "name": "Amy", "evidence": ""},
            ],
        )

    def test_fenced_output_is_accepted(self):
        raw = '```json\n{"summary":"fenced","takeaways":["x"]}\n```'
        data = json.loads(normalize_notes(raw))
        self.assertEqual(data["summary"], "fenced")
        self.assertEqual(data["takeaways"], ["x"])

    def test_trailing_comma_inside_a_string_is_preserved(self):
        raw = '{"summary":"a, }","takeaways":[]}'
        data = json.loads(normalize_notes(raw))
        self.assertEqual(data["summary"], "a, }")

    def test_empty_summary_is_invalid(self):
        self.assertIsNone(normalize_notes('{"summary":"   ","takeaways":["a"]}'))
        self.assertIsNone(normalize_notes('{"takeaways":["a"]}'))

    def test_garbage_and_non_dict_are_invalid(self):
        self.assertIsNone(normalize_notes("not json at all"))
        self.assertIsNone(normalize_notes("[]"))
        self.assertIsNone(repair_json_text("not json at all"))

    def test_action_items_accept_plain_strings_and_omit_empty_owner(self):
        raw = '{"summary":"s","actionItems":["do it",{"text":"send","owner":""},{"text":"","owner":"x"},{"text":"call","owner":"Amy"}]}'
        data = json.loads(normalize_notes(raw))
        self.assertEqual(
            data["actionItems"],
            [{"text": "do it"}, {"text": "send"}, {"text": "call", "owner": "Amy"}],
        )

    def test_list_string_and_non_string_items_are_normalized(self):
        raw = '{"summary":"s","takeaways":"only","keyPoints":["a",3,"  b  ",""],"speakers":"nope"}'
        data = json.loads(normalize_notes(raw))
        self.assertEqual(data["takeaways"], ["only"])
        self.assertEqual(data["keyPoints"], ["a", "b"])
        self.assertEqual(data["speakers"], [])

    def test_idempotent(self):
        once = normalize_notes(TRAILING_COMMA_SAMPLE)
        twice = normalize_notes(once)
        self.assertEqual(once, twice)


def _pipeline(events: list[dict]) -> Pipeline:
    pipe = Pipeline.__new__(Pipeline)
    pipe.cfg = {"llm": {"provider": "deepseek", "model": "deepseek-v4-flash", "max_tokens": 80}}
    pipe.emit = events.append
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


def _run_notes(pipe: Pipeline, chunks_per_attempt: list[list], deepseek_chunks: list | None = None):
    calls = []

    def fake_ollama(*, kwargs, ollama_timeout, fallback):
        calls.append({**kwargs, "_ollama_timeout": ollama_timeout, "_fallback": fallback})
        index = len(calls) - 1
        item = chunks_per_attempt[index]
        if isinstance(item, BaseException):
            raise item
        return iter(item)

    pipe.client.chat.completions.create.return_value = iter(deepseek_chunks or [])
    with mock.patch(
        "server.app.chat_completions_with_ollama_fallback", side_effect=fake_ollama
    ), mock.patch("server.app.ollama_configured", return_value=True):
        pipe.process_text("[NOD_NOTES:auto]\nWrite structured notes\nTalk", "notes")
    return calls


class NotesPipelineTests(unittest.TestCase):
    def test_attempt_1_valid_emits_one_chunk(self):
        events: list[dict] = []
        pipe = _pipeline(events)
        calls = _run_notes(pipe, [[_chunk('{"summary":"ok","takeaways":["a"]}')]])
        chunks = [e for e in events if e.get("type") == "chunk"]
        self.assertEqual(len(chunks), 1)
        self.assertEqual(json.loads(chunks[0]["text"])["summary"], "ok")
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is True for e in events))
        self.assertEqual(len(calls), 1)
        pipe.client.chat.completions.create.assert_not_called()

    def test_attempt_2_valid_after_invalid_first(self):
        events: list[dict] = []
        pipe = _pipeline(events)
        calls = _run_notes(
            pipe,
            [[_chunk("not json")], [_chunk('{"summary":"retry","takeaways":[]}')]],
        )
        chunks = [e for e in events if e.get("type") == "chunk"]
        self.assertEqual(len(chunks), 1)
        self.assertEqual(json.loads(chunks[0]["text"])["summary"], "retry")
        self.assertEqual(len(calls), 2)
        pipe.client.chat.completions.create.assert_not_called()

    def test_deepseek_after_both_ollama_attempts_invalid(self):
        events: list[dict] = []
        pipe = _pipeline(events)
        calls = _run_notes(
            pipe,
            [[_chunk("bad")], [_chunk("still bad")]],
            deepseek_chunks=[_chunk('{"summary":"deepseek","takeaways":[]}')],
        )
        chunks = [e for e in events if e.get("type") == "chunk"]
        self.assertEqual(len(chunks), 1)
        self.assertEqual(json.loads(chunks[0]["text"])["summary"], "deepseek")
        self.assertEqual(len(calls), 2)
        pipe.client.chat.completions.create.assert_called_once()
        direct = pipe.client.chat.completions.create.call_args.kwargs
        self.assertEqual(direct["response_format"], {"type": "json_object"})
        self.assertIn("Your previous reply was not valid JSON", direct["messages"][0]["content"])

    def test_all_invalid_emits_error_and_no_chunk(self):
        events: list[dict] = []
        pipe = _pipeline(events)
        _run_notes(pipe, [[_chunk("bad")], [_chunk("still bad")]], deepseek_chunks=[_chunk("nope")])
        self.assertEqual([e for e in events if e.get("type") == "chunk"], [])
        errors = [e for e in events if e.get("type") == "error"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["text"], "Generation failed. Please try again.")
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is False for e in events))

    def test_trailing_comma_sample_is_repaired_without_retry(self):
        events: list[dict] = []
        pipe = _pipeline(events)
        calls = _run_notes(pipe, [[_chunk(TRAILING_COMMA_SAMPLE)]])
        chunks = [e for e in events if e.get("type") == "chunk"]
        self.assertEqual(len(chunks), 1)
        self.assertEqual(json.loads(chunks[0]["text"])["summary"], "s")
        self.assertEqual(len(calls), 1)

    def test_usage_is_summed_across_attempts_for_record_usage(self):
        events: list[dict] = []
        pipe = _pipeline(events)
        pipe.user_id = "u"
        with mock.patch("server.meter.check_can_generate", return_value=(True, {})), mock.patch.object(
            pipe, "_record_usage"
        ) as record:
            _run_notes(
                pipe,
                [
                    [_chunk('{"summary":""}', usage=(1, 2))],
                    [_chunk('{"summary":"ok","takeaways":[]}', usage=(3, 4))],
                ],
            )
        self.assertTrue(record.called)
        self.assertEqual(record.call_args.args[5], (4, 6))

    def test_transport_failure_on_first_ollama_attempt_goes_straight_to_deepseek(self):
        for exc in (httpx.ReadTimeout("timed out"), httpx.ConnectError("refused")):
            with self.subTest(type(exc).__name__):
                events: list[dict] = []
                pipe = _pipeline(events)
                calls = _run_notes(
                    pipe,
                    [exc],
                    deepseek_chunks=[_chunk('{"summary":"deepseek","takeaways":[]}')],
                )
                self.assertEqual(len(calls), 1)
                pipe.client.chat.completions.create.assert_called_once()
                chunks = [e for e in events if e.get("type") == "chunk"]
                self.assertEqual(len(chunks), 1)
                self.assertEqual(json.loads(chunks[0]["text"])["summary"], "deepseek")
                self.assertTrue(any(e.get("type") == "done" and e.get("ok") is True for e in events))

    def test_notes_deadline_skips_second_ollama_retry(self):
        self.assertEqual(__import__("server.ollama_llm", fromlist=["x"]).OLLAMA_NOTES_DEADLINE_S, 10.0)
        events: list[dict] = []
        pipe = _pipeline(events)
        calls: list[dict] = []
        # Attempt 1 runs under the deadline; only after it returns does the clock
        # jump past t_start + 10 so the remaining budget is below 0.2 s.
        phase = {"attempt_1_done": False}

        def ollama_stream():
            yield _chunk("not json")
            phase["attempt_1_done"] = True

        def fake_ollama(*, kwargs, ollama_timeout, fallback):
            calls.append({**kwargs, "_ollama_timeout": ollama_timeout, "_fallback": fallback})
            return ollama_stream()

        def fake_monotonic():
            return 11.0 if phase["attempt_1_done"] else 0.0

        pipe.client.chat.completions.create.return_value = iter(
            [_chunk('{"summary":"deepseek","takeaways":[]}')]
        )
        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback", side_effect=fake_ollama
        ), mock.patch("server.app.ollama_configured", return_value=True), mock.patch(
            "server.app.time.monotonic", side_effect=fake_monotonic
        ):
            pipe.process_text("[NOD_NOTES:auto]\nWrite structured notes\nTalk", "notes")
        self.assertEqual(len(calls), 1)
        pipe.client.chat.completions.create.assert_called_once()
        chunks = [e for e in events if e.get("type") == "chunk"]
        self.assertEqual(len(chunks), 1)
        self.assertEqual(json.loads(chunks[0]["text"])["summary"], "deepseek")
        self.assertTrue(any(e.get("type") == "done" and e.get("ok") is True for e in events))

    def test_notes_ollama_timeout_leaves_deepseek_reserve(self):
        events: list[dict] = []
        pipe = _pipeline(events)
        calls = _run_notes(pipe, [[_chunk('{"summary":"ok"}')]])
        self.assertEqual(len(calls), 1)
        self.assertLessEqual(calls[0]["_ollama_timeout"], 7.0)
        self.assertLess(calls[0]["_ollama_timeout"], 10.0)
        self.assertNotEqual(calls[0]["_ollama_timeout"], 25.0)
        self.assertIsNone(calls[0]["_fallback"])

    def test_notes_calls_use_json_object_and_other_modes_do_not(self):
        events: list[dict] = []
        pipe = _pipeline(events)
        calls = _run_notes(pipe, [[_chunk('{"summary":"ok"}')]])
        self.assertEqual(calls[0]["response_format"], {"type": "json_object"})

        events = []
        pipe = _pipeline(events)
        with mock.patch(
            "server.app.chat_completions_with_ollama_fallback",
            return_value=iter([_chunk("Answer.")]),
        ) as ollama:
            pipe.process_text("What is TCP?", "ask")
        self.assertNotIn("response_format", ollama.call_args.kwargs["kwargs"])


if __name__ == "__main__":
    unittest.main()

import ast
import json
from pathlib import Path

import httpx
import pytest

from server.transcription import registry
from server.transcription.assemblyai import AssemblyAI
from server.transcription.base import ProviderStatus, Utterance


class FakeProvider:
    name = "fake"

    def __init__(self):
        self.calls = []
        self.result = ProviderStatus("completed", [Utterance(100, 500, "示例", "zh", "A"),
                                                   Utterance(600, 900, "Sample", "en")])
        self.deleted = []

    def upload(self, body):
        self.audio = b"".join(body)
        return "https://audio.invalid/synthetic"

    def submit(self, url, *, lang_hint, diarize):
        self.calls.append((url, lang_hint, diarize))
        return "synthetic-ref"

    def fetch(self, ref):
        return self.result

    def handle_webhook(self, payload):
        return payload["transcript_id"]

    def delete(self, ref):
        self.deleted.append(ref)


@pytest.mark.parametrize("kind", ["assemblyai", "fake"])
def test_provider_contract(kind):
    deleted = []
    callback = "https://nod.invalid/api/meeting/reports/job/webhook"

    def transport(req):
        if req.url.path == "/upload":
            assert req.content == b"synthetic"
            return httpx.Response(200, json={"upload_url": "https://audio.invalid/synthetic"})
        if req.method == "POST":
            data = json.loads(req.content)
            assert data["speaker_labels"] is True and data["language_detection"] is True
            assert data["language_detection_options"]["expected_languages"] == ["zh", "en"]
            assert data["webhook_url"] == callback
            assert data["webhook_auth_header_name"] == "X-Meeting-Token"
            assert data["webhook_auth_header_value"] == "synthetic-test"
            assert data["audio_url"] == "https://audio.invalid/synthetic"
            return httpx.Response(200, json={"id": "synthetic-ref"})
        assert req.url.path == "/transcript/synthetic-ref"
        if req.method == "DELETE":
            deleted.append("synthetic-ref")
            return httpx.Response(200)
        return httpx.Response(200, json={"status": "completed", "language_code": "zh",
                                        "utterances": [{"text": "示例", "start": 100, "end": 500, "speaker": "7"},
                                                       {"text": "Sample", "start": 600, "end": 900, "language_code": "en"}]})

    with httpx.Client(transport=httpx.MockTransport(transport), base_url="https://mock.invalid") as client:
        provider = AssemblyAI(callback, "synthetic-test", client=client) if kind == "assemblyai" else FakeProvider()
        url = provider.upload(iter([b"synthetic"]))
        ref = provider.submit(url, lang_hint="zh", diarize=True)
        assert provider.handle_webhook({"transcript_id": ref}) == ref == "synthetic-ref"
        assert provider.fetch(ref) == ProviderStatus("completed", [Utterance(100, 500, "示例", "zh", "A"),
                                                                   Utterance(600, 900, "Sample", "en")])
        provider.delete(ref)
        if kind == "fake":
            assert provider.calls == [(url, "zh", True)]
            deleted = provider.deleted
        assert deleted == [ref]


def test_provider_selection_and_import_boundary(monkeypatch):
    monkeypatch.delenv("MEETING_STT_PROVIDER", raising=False)
    assert registry.configured_name() == "assemblyai"
    with pytest.raises(ValueError):
        registry.provider("grok", "", "")
    path = Path(__file__).resolve().parents[1] / "server/meeting_report.py"
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [item.name for item in node.names] + [getattr(node, "module", "") or ""]
            assert not any("assemblyai" in name.lower() or "grok" in name.lower() for name in names)

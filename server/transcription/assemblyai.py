from functools import lru_cache
from typing import Iterable
from urllib.parse import quote

import httpx

from server.transcription.base import ProviderStatus, Utterance


@lru_cache(maxsize=1)
def _client():
    return httpx.Client(base_url="https://api.assemblyai.com/v2/", timeout=60)


def _speaker_label(index: int) -> str:
    label = ""
    while index >= 0:
        index, remainder = divmod(index, 26)
        label = chr(65 + remainder) + label
        index -= 1
    return label


class AssemblyAI:
    name = "assemblyai"

    def __init__(self, webhook_url, token, *, client=None):
        from server.app import KEYS

        self.client = client or _client()
        self.headers = {"authorization": KEYS.get("ASSEMBLYAI_API_KEY", "")}
        self.webhook_url = webhook_url
        self.token = token

    def upload(self, body: Iterable[bytes]) -> str:
        response = self.client.post("upload", content=body, headers={
            **self.headers, "content-type": "application/octet-stream",
        })
        response.raise_for_status()
        return response.json()["upload_url"]

    def submit(self, audio_url, *, lang_hint, diarize):
        from server.app import assemblyai_prerecorded_body

        body = assemblyai_prerecorded_body({}, audio_url)
        body.update(speaker_labels=diarize, language_detection=True,
                    language_detection_options={"expected_languages": ["zh", "en"]},
                    webhook_url=self.webhook_url, webhook_auth_header_name="X-Meeting-Token",
                    webhook_auth_header_value=self.token)
        response = self.client.post("transcript", headers=self.headers, json=body)
        response.raise_for_status()
        return response.json()["id"]

    def fetch(self, ref):
        response = self.client.get("transcript/" + quote(ref, safe=""), headers=self.headers)
        response.raise_for_status()
        data = response.json()
        if data["status"] == "error":
            return ProviderStatus("failed")
        if data["status"] != "completed":
            return ProviderStatus("pending")
        labels = {}
        transcript = []
        for row in data.get("utterances") or [data]:
            text = (row.get("text") or "").strip()
            if not text:
                continue
            speaker = row.get("speaker")
            if speaker is not None and speaker != "":
                speaker = labels.setdefault(speaker, _speaker_label(len(labels)))
            lang = row.get("language_code") or data.get("language_code") or "en"
            transcript.append(Utterance(int(row.get("start") or 0), int(row.get("end") or 0),
                                        text, "zh" if lang.startswith("zh") else "en", speaker or None))
        return ProviderStatus("completed", transcript)

    def handle_webhook(self, payload):
        return payload["transcript_id"]

    def delete(self, ref):
        response = self.client.delete("transcript/" + quote(ref, safe=""), headers=self.headers)
        if response.status_code != 404:
            response.raise_for_status()

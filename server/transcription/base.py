from dataclasses import dataclass
from typing import Iterable, Literal, Protocol

ProviderRef = str


@dataclass(frozen=True)
class Utterance:
    start_ms: int
    end_ms: int
    text: str
    lang: str
    speaker: str | None = None


Transcript = list[Utterance]


@dataclass(frozen=True)
class ProviderStatus:
    state: Literal["pending", "completed", "failed"]
    transcript: Transcript | None = None


class TranscriptionProvider(Protocol):
    name: str

    def upload(self, body: Iterable[bytes]) -> str: ...
    def submit(self, audio_url: str, *, lang_hint: str | None, diarize: bool) -> ProviderRef: ...
    def fetch(self, ref: ProviderRef) -> ProviderStatus: ...
    def handle_webhook(self, payload: dict) -> ProviderRef: ...
    def delete(self, ref: ProviderRef) -> None: ...

import os

from server.transcription.assemblyai import AssemblyAI
from server.transcription.base import TranscriptionProvider


def configured_name() -> str:
    return os.environ.get("MEETING_STT_PROVIDER", "assemblyai")


def provider(name: str, webhook_url: str, token: str) -> TranscriptionProvider:
    if name == "assemblyai":
        return AssemblyAI(webhook_url, token)
    raise ValueError("Unknown meeting transcription provider")
